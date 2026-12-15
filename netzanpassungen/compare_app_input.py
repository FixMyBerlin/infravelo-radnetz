#!/usr/bin/env python3
"""
compare_app_input.py
--------------------------------------------------------------------
Release gate for the input file of the Netzanpassungen app. A new input file
(netzanpassungen/output/nicht_freigegeben/netzanpassungen_<gebiet>.json) goes to the app only after this check; then it
becomes the released state everybody works with, in the shared S3 bucket (shared_release.py), with its local copy in
netzanpassungen/output/released/. The apps import only from there.

The check fetches the released state, reads the entries of the area from the KV database (read-only, kv_entries.py) or
from an export, and runs the queue logic of the app itself (infravelo-apps/netzanpassungen/scripts/queue-report.ts,
needs `bun`) on the new and on the released file, with the same entries. So every difference comes from the file, not
from the entries.

Reported per queue of the Aufgaben tab (Lücken, Knotenvorschläge Netz, Parallele Kanten,
Sackgassen, Automatische Änderungen, Prüfliste, Korrekturen mit Problemen): what is new and what is gone, with ids.
Also the REN+ edges (element_nr) that appeared or vanished, and the edges with a correction whose number of points
changed.

Decisions about the network are made in the app, not here. So what is open does not stop a release, but the gate lists
it and asks „Trotzdem freigeben?“ (open_points): open items of the queues, new conflicts of step 3
(ren-network/output/korrekturen_konflikte.csv) and a checkout without the commit of the last release. Without a
terminal to ask in, --trotz-offener-punkte is the yes. Which point is dealt with where: docs/network-pipeline.md,
"Open points before a release".

Errors nobody can decide in the app always stop the release:
- no entries read, clearly fewer than at the last release (MIN_ENTRY_SHARE), or entries the app cannot read;
- uncommitted code in either checkout (BUILD_PATHS, APP_PATHS), a file built before the last commit of that code or
  before the released one, or an incomplete build: the manifest has to name exactly what built the files;
- somebody else released while the gate ran.

    .venv/bin/python netzanpassungen/compare_app_input.py                 # compare, write the report, no release
    .venv/bin/python netzanpassungen/compare_app_input.py --freigeben     # release, asks when something is open
    .venv/bin/python netzanpassungen/compare_app_input.py --vorab         # before a build: could it be released?

Output: netzanpassungen/output/vergleich_eingabedatei.md (the report) and, on release, the new state in S3, its copy in
netzanpassungen/output/released/ and knotenpunkte/knotenpunkte_bewerten_stand.json (checked in).
--vorab checks only what has to hold before a build (both checkouts clean, queue-report.ts and bun there, S3 access):
1_build_ren_netz.sh runs it first, so it stops at once instead of after the whole build.
Exit code 0: compared, or released with --freigeben; 1: --freigeben or --vorab and not possible, or not confirmed.
"""

import argparse
import csv
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parent.parent / "netzstaende"))
import kanten_historie  # noqa: E402
import kv_entries  # noqa: E402
import shared_release  # noqa: E402
from shared_release import RELEASED_DIR, s3_store  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
# The input file as built, before this check (write_app_input.py)
UNRELEASED_DIR = OUTPUT_DIR / "nicht_freigegeben"
REPORT_PATH = OUTPUT_DIR / "vergleich_eingabedatei.md"
CONFLICTS_PATH = ROOT / "ren-network" / "output" / "korrekturen_konflikte.csv"
RELEASED_CONFLICTS_NAME = "korrekturen_konflikte.csv"
# Rows of these kinds in the conflict list of step 3 are hand work that did not apply: a new one is an open point
HAND_WORK_CONFLICT_KINDS = ("section_assignment", "virtual_node", "knoten", "edge_correction")
# Fewer entries than this share of the last release stop the release (a wrong area, an empty KV read or export)
MIN_ENTRY_SHARE = 0.9
# So many items per queue are listed before the question; the report has all
MAX_LISTED = 10
APPS_DIR = Path(os.environ.get("INFRAVELO_APPS_DIR", ROOT.parent / "infravelo-apps"))
QUEUE_SCRIPT = Path("netzanpassungen") / "scripts" / "queue-report.ts"

# Node file of the Knotenpunkt app and its state, which that app reads from GitHub (knotenpunkte/build_knotenpunkte.py).
# The node list is built from the whole network, so it belongs to the release of this area only.
NODES_PATH = ROOT / "knotenpunkte" / "output" / "knotenpunkte_bewerten.geojson"
NODES_STATE_PATH = ROOT / "knotenpunkte" / "knotenpunkte_bewerten_stand.json"
NODES_GEBIET = "berlin"
APP_URL = "https://radnetz-apps.netlify.app/netzanpassungen/"
DOCS = "docs/network-pipeline.md, „Open points before a release“"

# The queues of the Aufgaben tab that are compared; others in the report of the app are ignored
QUEUES = {
    "luecken": "Lücken",
    "netz": "Knotenvorschläge Netz",
    "parallel": "Parallele Kanten",
    "sackgassen": "Sackgassen",
    "automatik": "Automatische Änderungen",
    "pruefliste": "Prüfliste (Fehler)",
    "korrekturen": "Korrekturen mit Problemen",
}


def input_path(gebiet):
    return UNRELEASED_DIR / f"netzanpassungen_{gebiet}.json"


def app_problems(apps_dir=APPS_DIR):
    """What the gate lacks to run the queue logic of the app: queue-report.ts of infravelo-apps, bun. [] when all
    is there."""
    script = Path(apps_dir) / QUEUE_SCRIPT
    if not script.exists():
        return [f"{script} fehlt: das Gate braucht infravelo-apps neben diesem Repo (oder INFRAVELO_APPS_DIR)"]
    return [] if shutil.which("bun") else ["bun nicht gefunden: das Gate braucht bun für queue-report.ts"]


def run_queue_report(input_file, entries_file, apps_dir=APPS_DIR):
    """The queues of the app for one input file and the entries (queue-report.ts of infravelo-apps)."""
    problems = app_problems(apps_dir)
    if problems:
        raise SystemExit(problems[0])
    result = subprocess.run(["bun", str(QUEUE_SCRIPT), str(Path(input_file).resolve()), str(Path(entries_file).resolve())],
                            cwd=apps_dir, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"queue-report.ts failed for {input_file}:\n{result.stderr[-2000:]}")
    return json.loads(result.stdout)


def ren_edges(input_data):
    """element_nr → number of points of every REN+ edge of an input file."""
    return {feature["properties"]["element_nr"]: len(feature["geometry"]["coordinates"])
            for feature in input_data["ren_netz"]["features"]}


def active_corrections(entries):
    """The edge corrections (not deleted, not retired in the app): ref → (id in the app, data). The id is the last part
    of the KV id, as in the queue „Korrekturen mit Problemen“."""
    found = {}
    for entry in entries:
        data = entry.get("data") or {}
        if data.get("kind") == "edge_correction" and not data.get("geloescht") and not kv_entries.is_retired(data):
            found[data["kante"]["ref"]] = (str(entry.get("id", "")).rsplit(":", 1)[-1], data)
    return found


def entry_problems(count, previous_count, unreadable):
    """Errors of the entry read: none at all, clearly fewer than at the last release, or entries the app cannot
    read."""
    problems = []
    if count == 0:
        problems.append("Keine Einträge gelesen (Gebiet falsch, KV-Lesen leer oder Export leer)")
    elif previous_count and count < MIN_ENTRY_SHARE * previous_count:
        problems.append(f"Nur {count} Einträge gelesen, bei der letzten Freigabe {previous_count}: Die App löscht keine "
                        "Einträge, also war das Lesen unvollständig. Noch einmal laufen lassen")
    return problems + [f"Eintrag {kv_id} kann die App nicht lesen" for kv_id in unreadable]


def conflict_key(row):
    """A row of korrekturen_konflikte.csv by what it is about, without the measured distances of the text."""
    return "|".join(str(row.get(column) or "") for column in ("art", "eintrag_id", "ref"))


def read_conflicts(path):
    if not Path(path).exists():
        return None
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def new_conflicts(new_rows, old_rows):
    """New rows of hand work in the conflict list of step 3 (hand work that did not apply), compared with the list of
    the last release. Without that list nothing counts as new."""
    if old_rows is None or new_rows is None:
        return []
    old = {conflict_key(row) for row in old_rows}
    return [f"{row.get('art')} {row.get('ref') or row.get('eintrag_id') or ''}: {row.get('grund')}" for row in new_rows
            if row.get("art") in HAND_WORK_CONFLICT_KINDS and conflict_key(row) not in old]


def queue_ids(report, queue):
    return {item["id"]: item for item in report["queues"].get(queue, [])}


def compare(new_report, old_report, new_edges, old_edges, corrections, merged_away=()):
    """Differences between the released and the new file. Returns a dict with per-queue `neu`/`weg`/`schon_offen`,
    edges and corrections. `old_report`/`old_edges` None: nothing released yet.
    `merged_away`: element_nr a person merged away in the app (kv_entries.merged_away_refs); a correction whose edge
    is one of them and missing is obsolete by that decision, listed in `zusammengelegt`."""
    result = {"queues": {}, "zusammengelegt": []}
    for queue in QUEUES:
        new = queue_ids(new_report, queue)
        old = queue_ids(old_report, queue) if old_report else {}
        result["queues"][queue] = {"offen": len(new), "vorher": len(old) if old_report else None,
                                   "neu": [new[key] for key in sorted(set(new) - set(old))],
                                   "schon_offen": [new[key] for key in sorted(set(new) & set(old))],
                                   "weg": [old[key] for key in sorted(set(old) - set(new))]}

    if old_edges is not None:
        result["kanten_neu"] = sorted(set(new_edges) - set(old_edges))
        result["kanten_weg"] = sorted(set(old_edges) - set(new_edges))
    else:
        result["kanten_neu"], result["kanten_weg"] = [], []
    # What netzstaende/kanten.csv says about a vanished edge: renamed (same line), split, removed, ...
    history = kanten_historie.read_history()
    result["kanten_weg_historie"] = {}
    for ref in result["kanten_weg"]:
        relation, successors = kanten_historie.successors(history, ref)
        result["kanten_weg_historie"][ref] = (f"{relation} → {', '.join(successors)}" if successors
                                             else relation or "nicht in netzstaende/kanten.csv")

    changed = []
    for ref, (entry_id, data) in sorted(corrections.items()):
        count = len(data["original_coordinates"])
        now = new_edges.get(ref)
        before = old_edges.get(ref) if old_edges is not None else None
        if now is None and ref.split("#")[0] in merged_away:
            result["zusammengelegt"].append({"ref": ref, "id": entry_id})
            continue
        if now is None:
            continue  # the app lists it in the queue „Korrekturen mit Problemen“
        if now != count or (before is not None and before != now):
            changed.append({"ref": ref, "korrektur": count, "vorher": before, "jetzt": now})
    result["korrektur_stuetzpunkte"] = changed
    return result


def describe(queue, item):
    if queue == "sackgassen":
        return (f"Sackgasse {item['id']}: {item['edge']} endet {item['distance_m']} m neben {item['other']} "
                f"({item['lngLat'][1]:.5f}/{item['lngLat'][0]:.5f})")
    if queue == "korrekturen":
        return f"Korrektur {item['ref']} (Eintrag {item['id']}): {item['reason']}"
    if queue == "pruefliste":
        return f"{item['id']}: {item['message']}"
    return json.dumps(item, ensure_ascii=False)


def open_points(result, conflicts=(), code_hint=None):
    """What a person should know before a release, as lines of text: [] when nothing is open. Every block says where
    its points are dealt with."""
    def block(title, key):
        queues = [(label, result["queues"][queue][key], queue) for queue, label in QUEUES.items()]
        if not any(items for _, items, _ in queues):
            return []
        lines = [title]
        for label, items, queue in queues:
            if items:
                lines.append(f"  {label}: {len(items)}")
                lines += [f"    - {describe(queue, item)}" for item in items[:MAX_LISTED]]
                if len(items) > MAX_LISTED:
                    lines.append(f"    - … und {len(items) - MAX_LISTED} weitere (siehe Bericht)")
        return lines

    lines = block(f"In der App schon offen. Dort abarbeiten: {APP_URL}, linke Spalte, Tab „Aufgaben“, jede Liste bis "
                  "„0 offen“, dann neu bauen (./1_build_ren_netz.sh):", "schon_offen")
    lines += block("Neu durch diesen Build. In der App erst zu sehen, wenn die Datei freigegeben und importiert ist. "
                   "Entweder freigeben, importieren und dort im Tab „Aufgaben“ abarbeiten, oder die Ursache in der "
                   "Pipeline beheben und neu bauen:", "neu")
    if conflicts:
        lines.append("Neu in der Konfliktliste von Schritt 3 (Handarbeit aus der App, die nicht auf das neue Netz passt). "
                     "Nicht alles davon zeigt die App als Aufgabe, also hier prüfen "
                     "(ren-network/output/korrekturen_konflikte.csv):")
        lines += [f"    - {text}" for text in conflicts]
    if code_hint:
        lines.append(code_hint)
    return lines


def confirmed(points, yes=False, ask=input, interactive=None):
    """Whether to release although `points` are open: no points, --trotz-offener-punkte (`yes`) or a yes in the
    terminal."""
    if not points:
        return True
    logging.warning("Vor der Freigabe ist noch etwas offen. Was wohin gehört: " + DOCS + "\n" + "\n".join(points))
    if yes:
        logging.warning("Wird trotzdem freigegeben (--trotz-offener-punkte)")
        return True
    if not (sys.stdin.isatty() if interactive is None else interactive):
        logging.error("Kein Terminal für die Rückfrage. Trotzdem freigeben, ohne neu zu bauen: .venv/bin/python "
                      "netzanpassungen/compare_app_input.py --freigeben --trotz-offener-punkte")
        return False
    try:
        return ask("Trotzdem freigeben? [j/N] ").strip().lower() in ("j", "ja", "y", "yes")
    except EOFError:
        return False


def report_markdown(result, new_meta, old_meta, errors=(), conflicts=()):
    lines = ["# Vergleich der Eingabedatei", "",
             f"- neu: `{new_meta['path']}` (erzeugt {new_meta.get('erzeugt_am')}, sha256 {new_meta['sha256'][:12]})",
             f"- freigegeben: " + (f"`{old_meta['path']}` (erzeugt {old_meta.get('erzeugt_am')}, sha256 "
                                   f"{old_meta['sha256'][:12]})" if old_meta else "noch keine"), "",
             "| Aufgabe | vorher | jetzt | neu | weg |", "|---|---|---|---|---|"]
    for queue, label in QUEUES.items():
        q = result["queues"][queue]
        lines.append(f"| {label} | {'' if q['vorher'] is None else q['vorher']} | {q['offen']} | {len(q['neu'])} | "
                     f"{len(q['weg'])} |")
    for queue, label in QUEUES.items():
        q = result["queues"][queue]
        if q["neu"] or q["weg"] or q["schon_offen"]:
            lines += ["", f"## {label}"]
            lines += [f"- schon offen: {describe(queue, item)}" for item in q["schon_offen"]]
            lines += [f"- neu: {describe(queue, item)}" for item in q["neu"]]
            lines += [f"- weg: {describe(queue, item)}" for item in q["weg"]]
    lines += ["", f"## REN+-Kanten: {len(result['kanten_neu'])} neu, {len(result['kanten_weg'])} weg"]
    lines += [f"- neu: {ref}" for ref in result["kanten_neu"]]
    lines += [f"- weg: {ref} ({result.get('kanten_weg_historie', {}).get(ref, '')})" for ref in result["kanten_weg"]]
    lines += ["", f"## Kanten mit Korrektur, deren Stützpunkte sich geändert haben: {len(result['korrektur_stuetzpunkte'])}"]
    lines += [f"- {item['ref']}: Korrektur {item['korrektur']}, freigegeben {item['vorher']}, neu {item['jetzt']}"
              for item in result["korrektur_stuetzpunkte"]]
    if result.get("zusammengelegt"):
        lines += ["", f"## Korrekturen auf zusammengelegten Kanten (erledigt, kein Fehler): {len(result['zusammengelegt'])}"]
        lines += [f"- {item['ref']} (Eintrag {item['id']})" for item in result["zusammengelegt"]]
    lines += ["", f"## Neue Konflikte aus Schritt 3: {len(conflicts)}"] + [f"- {text}" for text in conflicts]
    lines += ["", f"## Fehler, die eine Freigabe verhindern: {len(errors)}"] + [f"- {text}" for text in errors]
    return "\n".join(lines) + "\n"


# The code that builds the input file (infravelo-radnetz) and computes the queues (infravelo-apps). A release
# needs both clean there, and a file built after their last commit, so the manifest names exactly what built it.
BUILD_PATHS = ["1_build_ren_netz.sh", "ren-network", "netzanpassungen", "data", "processing/helpers",
               "knotenpunkte/build_knotenpunkte.py"]
APP_PATHS = ["netzanpassungen/src/network", "netzanpassungen/scripts", "shared"]
CHECKOUTS = [("infravelo-radnetz", ROOT, BUILD_PATHS), ("infravelo-apps", APPS_DIR, APP_PATHS)]


def git_head(path):
    """Short commit of the checkout at `path`."""
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=path, capture_output=True, text=True)
    return head.stdout.strip() or None


def git_user(path=ROOT):
    """Name of the person in git, for the manifest."""
    name = subprocess.run(["git", "config", "user.name"], cwd=path, capture_output=True, text=True)
    return name.stdout.strip() or "unbekannt"


def dirty_files(path, paths):
    """Changed or new (not ignored) files below `paths` of the checkout at `path`."""
    result = subprocess.run(["git", "status", "--porcelain", "--", *paths], cwd=path, capture_output=True, text=True)
    return [line[3:] for line in result.stdout.splitlines() if line.strip()]


def last_commit_time(path, paths):
    """Time of the last commit touching `paths` (aware datetime), or None."""
    result = subprocess.run(["git", "log", "-1", "--format=%cI", "--", *paths], cwd=path, capture_output=True,
                            text=True)
    text = result.stdout.strip()
    return datetime.fromisoformat(text) if text else None


def uncommitted(checkouts):
    """One line per checkout with changed or new code. `checkouts`: [(name, path, paths)]."""
    problems = []
    for name, path, paths in checkouts:
        # A missing infravelo-apps is reported by app_problems
        dirty = dirty_files(path, paths) if Path(path).exists() else []
        if dirty:
            problems.append(f"{name}: nicht committet: {', '.join(dirty)}")
    return problems


def precheck_problems(checkouts=CHECKOUTS, apps_dir=APPS_DIR):
    """Before a build: what would stop the release whatever the file holds (the app script or bun missing,
    uncommitted code). [] when a release is possible."""
    return app_problems(apps_dir) + uncommitted(checkouts)


def release_blockers(erzeugt_am, checkouts=CHECKOUTS, released=None, outputs=()):
    """Why the files must not be released for traceability: uncommitted code, or files older than the last commit of
    the code that builds them or than the released ones (`released`: its manifest). `outputs`: the files of later
    steps that are released with the input file. [] when all is clean."""
    problems = uncommitted(checkouts)
    built = datetime.fromisoformat(erzeugt_am) if erzeugt_am else None
    for name, path, paths in checkouts:
        committed = last_commit_time(path, paths) if name == "infravelo-radnetz" else None
        if committed and (built is None or built < committed):
            problems.append(f"{name}: die Datei (erzeugt {erzeugt_am}) ist älter als der letzte Commit des Codes "
                            f"({committed.isoformat()}): neu bauen")
    if released and built and built < datetime.fromisoformat(released["erzeugt_am"]):
        problems.append(f"Die Datei (erzeugt {erzeugt_am}) ist älter als die freigegebene ({released['erzeugt_am']}, "
                        f"{released['freigegeben_von']}): neu bauen")
    for path in outputs:
        if not path.exists():
            problems.append(f"{path} fehlt: ganz bauen (./1_build_ren_netz.sh)")
        elif built and path.stat().st_mtime < built.timestamp():
            problems.append(f"{path.name} ist älter als die Eingabedatei: ganz bauen (./1_build_ren_netz.sh)")
    return problems


def missing_commit_hint(released, path=ROOT):
    """A line when the checkout does not hold the commit the released state was built with, else None."""
    commit = (released or {}).get("infravelo_radnetz")
    if not commit:
        return None
    result = subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=path, capture_output=True)
    if result.returncode == 0:
        return None
    return (f"Dieser Checkout enthält den Commit {commit} nicht, mit dem {released['freigegeben_von']} zuletzt freigegeben "
            "hat. Mit älterem Code würde die Freigabe dessen Änderungen zurücknehmen: erst git pull, dann neu bauen. (Nach "
            "einem Squash oder Rebase gibt es den Commit nicht mehr, dann ist das in Ordnung.)")


def built_with(gebiet):
    """The files of later build steps that are released with the input file."""
    return [CONFLICTS_PATH, NODES_PATH] if gebiet == NODES_GEBIET else [CONFLICTS_PATH]


def release(new_path, gebiet, new_report, points, entries_meta, previous, etag, store):
    """Make the built files the released state. Returns the path of the local copy of the input file."""
    files = {path.name: path for path in (new_path, *built_with(gebiet))}
    details = {
        "erzeugt_am": json.loads(new_path.read_text(encoding="utf-8")).get("erzeugt_am"),
        "freigegeben_am": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "freigegeben_von": git_user(),
        "infravelo_radnetz": git_head(ROOT),
        "infravelo_apps": git_head(APPS_DIR),
        "eintraege": entries_meta,
        "offen": {queue: len(items) for queue, items in new_report["queues"].items()},
        "trotz_offener_punkte": points,
    }
    shared_release.publish(gebiet, files, details, previous, etag, store)
    if gebiet == NODES_GEBIET and write_nodes_state():
        logging.info(f"Neuer Stand der Knoten: {NODES_STATE_PATH.relative_to(ROOT)} committen und pushen, die "
                     "Knotenpunkt-App liest ihn von GitHub")
    try:
        shared_release.fetch(gebiet, store)
    except SystemExit as error:
        logging.warning(f"Die Freigabe gilt, nur die lokale Kopie fehlt noch (netzanpassungen/shared_release.py "
                        f"--gebiet {gebiet}): {error}")
    return RELEASED_DIR / new_path.name


def write_nodes_state(nodes_path=NODES_PATH, state_path=NODES_STATE_PATH):
    """Write the state of the released node file to the checked-in file. Returns whether it changed."""
    collection = json.loads(nodes_path.read_text(encoding="utf-8"))
    metadata = collection["metadata"]
    state = {"stand": metadata["stand"], "generated_at": metadata["generated_at"],
             "knoten": len(collection["features"]), "datei": nodes_path.name}
    text = json.dumps(state, ensure_ascii=False, indent=1) + "\n"
    if state_path.exists() and state_path.read_text(encoding="utf-8") == text:
        return False
    state_path.write_text(text, encoding="utf-8")
    return True


def log_problems(problems, conclusion):
    """Log each problem and the conclusion as errors; the exit code (1 with problems, else 0)."""
    for item in problems:
        logging.error(item)
    if problems:
        logging.error(conclusion)
    return 1 if problems else 0


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gebiet", default="berlin")
    parser.add_argument("--export", type=Path, help="entries from an export „Alle Einträge“ instead of the KV database")
    parser.add_argument("--freigeben", action="store_true", help="make the new file the released state when OK")
    parser.add_argument("--trotz-offener-punkte", action="store_true",
                        help="release without asking although something is open")
    parser.add_argument("--vorab", action="store_true",
                        help="only check before a build that a release is possible (code committed, app, bun and S3 there)")
    args = parser.parse_args(argv)

    store = s3_store.open_store()
    if args.vorab:
        if log_problems(precheck_problems(), "Eine Freigabe wäre nicht möglich: erst committen, dann bauen. Ohne "
                                             "Freigabe bauen: ./1_build_ren_netz.sh --ohne-freigabe"):
            return 1
        shared_release.fetch(args.gebiet, store)
        logging.info("Vorprüfung der Freigabe: Code committet, infravelo-apps, bun und S3 vorhanden")
        return 0

    new_path = input_path(args.gebiet)
    if not new_path.exists():
        raise SystemExit(f"{new_path} missing (run write_app_input.py)")
    previous, etag = shared_release.fetch(args.gebiet, store)
    old_path = RELEASED_DIR / new_path.name if previous else None

    with tempfile.TemporaryDirectory() as tmp:
        entries_file = Path(tmp) / "entries.json"
        if args.export:
            export = json.loads(args.export.read_text(encoding="utf-8"))
        else:
            export = kv_entries.fetch_entries(args.gebiet)
        entries_file.write_text(json.dumps(export, ensure_ascii=False), encoding="utf-8")
        new_report = run_queue_report(new_path, entries_file)
        old_report = run_queue_report(old_path, entries_file) if old_path else None

    new_data = json.loads(new_path.read_text(encoding="utf-8"))
    old_data = json.loads(old_path.read_text(encoding="utf-8")) if old_path else None
    errors = entry_problems(len(export["entries"]), ((previous or {}).get("eintraege") or {}).get("anzahl"),
                            new_report["entries"]["unreadable"])
    old_conflicts = RELEASED_CONFLICTS_NAME in (previous or {}).get("dateien", {})
    conflicts = new_conflicts(read_conflicts(CONFLICTS_PATH),
                              read_conflicts(RELEASED_DIR / RELEASED_CONFLICTS_NAME) if old_conflicts else None)
    result = compare(new_report, old_report, ren_edges(new_data), ren_edges(old_data) if old_data else None,
                     active_corrections(export["entries"]), merged_away=kv_entries.merged_away_refs(export["entries"]))
    new_meta = {"path": str(new_path), "erzeugt_am": new_data.get("erzeugt_am"),
                "sha256": s3_store.file_info(new_path)["sha256"]}
    old_meta = ({"path": str(old_path), "erzeugt_am": old_data.get("erzeugt_am"),
                 "sha256": previous["dateien"][old_path.name]["sha256"]} if old_data else None)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report_markdown(result, new_meta, old_meta, errors, conflicts), encoding="utf-8")

    for queue, label in QUEUES.items():
        q = result["queues"][queue]
        logging.info(f"{label}: {q['offen']} offen (vorher {q['vorher']}), {len(q['neu'])} neu, {len(q['weg'])} weg")
    if result["zusammengelegt"]:
        logging.info(f"Korrekturen auf Kanten, die in der App zusammengelegt wurden (erledigt, kein Fehler): "
                     f"{len(result['zusammengelegt'])} {[item['ref'] for item in result['zusammengelegt']]}")
    unexplained = [ref for ref, text in result.get("kanten_weg_historie", {}).items() if text.startswith("nicht in")]
    if unexplained:
        logging.warning(f"REN+-Kanten weg, die netzstaende/kanten.csv nicht kennt (netzstaende/update_history.py "
                        f"laufen lassen?): {len(unexplained)} {unexplained[:20]}")
    logging.info(f"REN+-Kanten: {len(result['kanten_neu'])} neu, {len(result['kanten_weg'])} weg; Kanten mit Korrektur "
                 f"und anderen Stützpunkten: {len(result['korrektur_stuetzpunkte'])}")
    logging.info(f"Bericht: {REPORT_PATH}")

    if previous and not args.export:
        try:
            imported = kv_entries.imported_input(args.gebiet)
        except (SystemExit, OSError) as error:
            logging.warning(f"Nicht geprüft, welche Datei die App nutzt: {error}")
            imported = previous["erzeugt_am"]
        if imported != previous["erzeugt_am"]:
            logging.info(f"Die zuletzt in die App importierte Datei (erzeugt {imported}) ist nicht die freigegebene "
                         f"({previous['erzeugt_am']}): in der App importieren, {old_path}")

    points = open_points(result, conflicts, missing_commit_hint(previous))
    if not args.freigeben:
        for text in errors + points:
            logging.warning(text)
        logging.info("Nur verglichen, nichts freigegeben (freigeben mit --freigeben)")
        return 0
    errors += release_blockers(new_data.get("erzeugt_am"), released=previous,
                               outputs=built_with(args.gebiet))
    if log_problems(errors, "NICHT freigegeben. Diese Fehler lassen sich nicht in der App entscheiden, siehe " + DOCS):
        return 1
    if not confirmed(points, args.trotz_offener_punkte):
        logging.error("NICHT freigegeben. Der Build liegt nur lokal, der gemeinsame Stand in S3 ist unverändert.")
        return 1
    entries_meta = {"quelle": args.export.name if args.export else "KV", "anzahl": len(export["entries"]),
                    "gelesen_am": export.get("exported_at")}
    try:
        target = release(new_path, args.gebiet, new_report, points, entries_meta, previous, etag, store)
    except s3_store.ChangedMeanwhile:
        logging.error("NICHT freigegeben: Jemand anderes hat gerade freigegeben. Neu bauen, dann wird mit dessen Stand "
                      "verglichen.")
        return 1
    logging.info(f"Freigegeben und in S3: {target} (jetzt in der App importieren: {APP_URL}, „Bearbeiten“ am Gebiet)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
