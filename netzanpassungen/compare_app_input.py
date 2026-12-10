#!/usr/bin/env python3
"""
compare_app_input.py
--------------------------------------------------------------------
Release gate for the input file of the Netzanpassungen app. A new input file
(netzanpassungen/output/nicht_freigegeben/netzanpassungen_<gebiet>.json) goes to the app only after this check; then it is copied to
netzanpassungen/output/released/ ("freigegeben") with a manifest. The app imports only that copy.

The check reads the entries of the area from the KV database (read-only, kv_entries.py) or from an export, and runs
the queue logic of the app itself (infravelo-apps/netzanpassungen/scripts/queue-report.ts, needs `bun`) on the new
and on the released file, with the same entries. So every difference comes from the file, not from the entries.

Reported per queue of the Aufgaben tab (Lücken, Knotenvorschläge Netz, Parallele Kanten,
Sackgassen, Automatische Änderungen, Prüfliste, Korrekturen mit Problemen): what is new and what is gone, with ids.
Also the REN+ edges (element_nr) that appeared or vanished, and the edges with a correction whose number of points
changed.

Errors (the file is not released):
- no entries read, clearly fewer than at the last release (MIN_ENTRY_SHARE), or entries the app cannot read;
- a new row in the conflict list of step 3 (ren-network/output/korrekturen_konflikte.csv) of a kind that is hand work
  (BLOCKING_CONFLICT_KINDS), compared with the list kept with the last release;
- a new open dead end (Sackgassen);
- a correction that no longer fits (Korrekturen mit Problemen), and a correction whose edge is missing in the file,
  except one on an edge a person merged away in the app (Parallele Kanten, zusammenlegen: obsolete by that decision,
  listed as info) and one retired in the app (`verworfen`, skipped);
- a new error of the Prüfliste (a virtual node beside or without its edge, a drawn edge without its node).
Any error can be accepted for this release with --akzeptieren and the key printed in [brackets] before it (e.g.
`sackgassen:k:58550028`, `korrekturen:<entry id>`, `konflikte:<art>|<eintrag_id>|<ref>`, `eintraege:<count>`); accepted
items are written to the manifest. Without a released file (first run) only the absolute errors count (corrections,
Prüfliste); open dead ends are listed.

    .venv/bin/python netzanpassungen/compare_app_input.py                 # compare, write the report, no release
    .venv/bin/python netzanpassungen/compare_app_input.py --freigeben     # release when there is no error
    .venv/bin/python netzanpassungen/compare_app_input.py --freigeben --akzeptieren sackgassen:k:58550028
    .venv/bin/python netzanpassungen/compare_app_input.py --vorab         # before a build: could it be released?

Output: netzanpassungen/output/vergleich_eingabedatei.md (the report) and, on release,
netzanpassungen/output/released/netzanpassungen_<gebiet>.json, manifest.json and queues.json.
A release also needs both checkouts clean in the code that builds the file and computes the queues (BUILD_PATHS,
APP_PATHS) and a file built after the last commit of that code, so the manifest names exactly what built it.
--vorab checks only that (both checkouts clean, queue-report.ts and bun there), before a build: 1_build_ren_netz.sh
runs it first, so it stops at once instead of after the whole build.
Exit code 0: no error (released with --freigeben); 1: errors, nothing released.
"""

import argparse
import csv
import hashlib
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

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
RELEASED_DIR = OUTPUT_DIR / "released"
# The input file as built, before this check (write_app_input.py)
UNRELEASED_DIR = OUTPUT_DIR / "nicht_freigegeben"
REPORT_PATH = OUTPUT_DIR / "vergleich_eingabedatei.md"
CONFLICTS_PATH = ROOT / "ren-network" / "output" / "korrekturen_konflikte.csv"
RELEASED_CONFLICTS_NAME = "korrekturen_konflikte.csv"
# Rows of these kinds in the conflict list of step 3 are hand work that did not apply: a new one stops the release
# (bridge_check is gone since 2026-12-10; old rows of that kind in a kept conflict list are not blocking)
BLOCKING_CONFLICT_KINDS = ("section_assignment", "virtual_node", "knoten", "edge_correction")
# Fewer entries than this share of the last release stop the release (a wrong area, an empty KV read or export)
MIN_ENTRY_SHARE = 0.9
APPS_DIR = Path(os.environ.get("INFRAVELO_APPS_DIR", ROOT.parent / "infravelo-apps"))
QUEUE_SCRIPT = Path("netzanpassungen") / "scripts" / "queue-report.ts"

# Only these queues are compared. A queue only the last released queues.json has (`bruecken`, „Brücken und Tunnel“, removed
# 2026-12-10) is ignored, as is a queue only the new report has.
QUEUES = {
    "luecken": "Lücken",
    "netz": "Knotenvorschläge Netz",
    "parallel": "Parallele Kanten",
    "sackgassen": "Sackgassen",
    "automatik": "Automatische Änderungen",
    "pruefliste": "Prüfliste (Fehler)",
    "korrekturen": "Korrekturen mit Problemen",
}
# New items in these queues stop the release
BLOCKING_NEW = ("sackgassen", "pruefliste", "korrekturen")
# Items in these queues stop the release even without a released file to compare with
BLOCKING_ALWAYS = ("pruefliste", "korrekturen")


def input_path(gebiet):
    return UNRELEASED_DIR / f"netzanpassungen_{gebiet}.json"


def released_path(gebiet):
    return RELEASED_DIR / f"netzanpassungen_{gebiet}.json"


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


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
    of the KV id, as in the queue „Korrekturen mit Problemen“, so --akzeptieren korrekturen:<id> names the same item."""
    found = {}
    for entry in entries:
        data = entry.get("data") or {}
        if data.get("kind") == "edge_correction" and not data.get("geloescht") and not kv_entries.is_retired(data):
            found[data["kante"]["ref"]] = (str(entry.get("id", "")).rsplit(":", 1)[-1], data)
    return found


def entry_problems(count, previous_count, unreadable):
    """Errors of the entry read: none at all, clearly fewer than at the last release, or entries the app cannot
    read. Each is (accept key, text)."""
    problems = []
    if count == 0:
        problems.append(("eintraege:0", "Keine Einträge gelesen (Gebiet falsch, KV-Lesen leer oder Export leer)"))
    elif previous_count and count < MIN_ENTRY_SHARE * previous_count:
        problems.append((f"eintraege:{count}", f"Nur {count} Einträge gelesen, bei der letzten Freigabe "
                                               f"{previous_count}"))
    for kv_id in unreadable:
        problems.append((f"eintraege:{kv_id}", f"Eintrag {kv_id} kann die App nicht lesen"))
    return problems


def conflict_key(row):
    """A row of korrekturen_konflikte.csv by what it is about, without the measured distances of the text."""
    return "|".join(str(row.get(column) or "") for column in ("art", "eintrag_id", "ref"))


def read_conflicts(path):
    if not Path(path).exists():
        return None
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def conflict_problems(new_rows, old_rows):
    """New rows of the blocking kinds in the conflict list of step 3 (hand work that did not apply), compared with
    the list kept with the last release. Without that list (first release with it) nothing blocks. Each is
    (accept key, text)."""
    if old_rows is None or new_rows is None:
        return []
    old = {conflict_key(row) for row in old_rows}
    return [(f"konflikte:{conflict_key(row)}", f"Schritt 3: {row.get('art')} {row.get('ref') or ''}: {row.get('grund')}")
            for row in new_rows
            if row.get("art") in BLOCKING_CONFLICT_KINDS and conflict_key(row) not in old]


def queue_ids(report, queue):
    return {item["id"]: item for item in report["queues"].get(queue, [])}


def compare(new_report, old_report, new_edges, old_edges, corrections, accepted=(), extra=(), merged_away=()):
    """Differences between the released and the new file. Returns a dict with per-queue `neu`/`weg`, edges,
    corrections and `fehler` (errors not accepted) / `akzeptiert` (errors accepted). `old_report`/`old_edges` None:
    no released file yet. `extra`: further errors as (accept key, text), e.g. of the entry read or step 3.
    `merged_away`: element_nr a person merged away in the app (kv_entries.merged_away_refs); a correction whose edge
    is one of them and missing is obsolete by that decision, listed in `zusammengelegt`, no error."""
    accepted = set(accepted)
    result = {"queues": {}, "fehler": [], "akzeptiert": [], "zusammengelegt": []}
    for key, text in extra:
        queue, _, item_id = key.partition(":")
        item = {"queue": queue, "id": item_id, "text": f"[{key}] {text}"}
        (result["akzeptiert"] if key in accepted else result["fehler"]).append(item)
    for queue in QUEUES:
        new = queue_ids(new_report, queue)
        old = queue_ids(old_report, queue) if old_report else {}
        added = sorted(set(new) - set(old)) if old_report else sorted(new)
        gone = sorted(set(old) - set(new))
        result["queues"][queue] = {"offen": len(new), "vorher": len(old) if old_report else None,
                                   "neu": [new[key] for key in added], "weg": [old[key] for key in gone]}
        blocking = queue in BLOCKING_ALWAYS or (queue in BLOCKING_NEW and old_report is not None)
        if not blocking:
            continue
        candidates = sorted(new) if queue in BLOCKING_ALWAYS else added
        for key in candidates:
            item = {"queue": queue, "id": key, "text": f"[{queue}:{key}] {describe(queue, new[key])}"}
            (result["akzeptiert"] if f"{queue}:{key}" in accepted else result["fehler"]).append(item)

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
            item = {"queue": "korrekturen", "id": entry_id,
                    "text": f"[korrekturen:{entry_id}] Kante {ref} mit Korrektur fehlt in der neuen Datei"}
            target = result["akzeptiert"] if f"korrekturen:{entry_id}" in accepted else result["fehler"]
            if not any(existing["id"] == entry_id for existing in target):
                target.append(item)
            continue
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


def report_markdown(result, new_meta, old_meta):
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
        if q["neu"] or q["weg"]:
            lines += ["", f"## {label}"]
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
    lines += ["", f"## Fehler: {len(result['fehler'])}"] + [f"- {item['text']}" for item in result["fehler"]]
    if result["akzeptiert"]:
        lines += ["", f"## Akzeptiert: {len(result['akzeptiert'])}"] + [f"- {item['text']}"
                                                                        for item in result["akzeptiert"]]
    return "\n".join(lines) + "\n"


# The code that builds the input file (infravelo-radnetz) and computes the queues (infravelo-apps). A release
# needs both clean there, and a file built after their last commit, so the manifest names exactly what built it.
BUILD_PATHS = ["1_build_ren_netz.sh", "ren-network", "netzanpassungen", "data", "processing/helpers"]
APP_PATHS = ["netzanpassungen/src/network", "netzanpassungen/scripts", "shared"]
CHECKOUTS = [("infravelo-radnetz", ROOT, BUILD_PATHS), ("infravelo-apps", APPS_DIR, APP_PATHS)]


def git_head(path):
    """Short commit of the checkout at `path`."""
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=path, capture_output=True, text=True)
    return head.stdout.strip() or None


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
        dirty = dirty_files(path, paths)
        if dirty:
            problems.append(f"{name}: nicht committet: {', '.join(dirty)}")
    return problems


def precheck_problems(checkouts=CHECKOUTS, apps_dir=APPS_DIR):
    """Before a build: what would stop the release whatever the file holds (the app script or bun missing,
    uncommitted code). [] when a release is possible."""
    return app_problems(apps_dir) + uncommitted(checkouts)


def release_blockers(erzeugt_am, checkouts=CHECKOUTS):
    """Why the file must not be released for traceability: uncommitted code, or a file older than the last commit
    of the code that builds it. `checkouts`: [(name, path, paths)]. [] when all is clean."""
    problems = uncommitted(checkouts)
    built = datetime.fromisoformat(erzeugt_am) if erzeugt_am else None
    for name, path, paths in checkouts:
        committed = last_commit_time(path, paths) if name == "infravelo-radnetz" else None
        if committed and (built is None or built < committed):
            problems.append(f"{name}: die Datei (erzeugt {erzeugt_am}) ist älter als der letzte Commit des Codes "
                            f"({committed.isoformat()}): neu bauen")
    return problems


def release(new_path, gebiet, new_report, result, accepted, entries_meta, conflicts_path=CONFLICTS_PATH):
    RELEASED_DIR.mkdir(parents=True, exist_ok=True)
    target = released_path(gebiet)
    manifest_path = RELEASED_DIR / "manifest.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None
    shutil.copyfile(new_path, target)
    with open(new_path, encoding="utf-8") as handle:
        erzeugt_am = json.load(handle).get("erzeugt_am")
    manifest = {
        "gebiet": gebiet,
        "datei": target.name,
        "erzeugt_am": erzeugt_am,
        "sha256": sha256(target),
        "freigegeben_am": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "infravelo_radnetz": git_head(ROOT),
        "infravelo_apps": git_head(APPS_DIR),
        "eintraege": entries_meta,
        "offen": {queue: len(items) for queue, items in new_report["queues"].items()},
        "akzeptiert": [item["text"] for item in result["akzeptiert"]],
        "vorher": ({key: previous.get(key) for key in ("erzeugt_am", "sha256", "freigegeben_am")}
                   if previous else None),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    (RELEASED_DIR / "queues.json").write_text(json.dumps(new_report, ensure_ascii=False, indent=1), encoding="utf-8")
    if Path(conflicts_path).exists():
        shutil.copyfile(conflicts_path, RELEASED_DIR / RELEASED_CONFLICTS_NAME)
    return target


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
    parser.add_argument("--neu", type=Path, help="new input file (default: output/nicht_freigegeben/netzanpassungen_<gebiet>.json)")
    parser.add_argument("--freigegeben", type=Path, help="released file (default: output/released/…)")
    parser.add_argument("--export", type=Path, help="entries from an export „Alle Einträge“ instead of the KV database")
    parser.add_argument("--akzeptieren", action="append", default=[], metavar="QUEUE:ID",
                        help="accept one error for this release, e.g. sackgassen:k:58550028 (repeatable)")
    parser.add_argument("--freigeben", action="store_true", help="copy the new file to output/released/ when OK")
    parser.add_argument("--vorab", action="store_true",
                        help="only check before a build that a release is possible (code committed, app and bun there)")
    args = parser.parse_args(argv)

    if args.vorab:
        if log_problems(precheck_problems(), "Eine Freigabe wäre nicht möglich: erst committen, dann bauen. Ohne "
                                             "Freigabe bauen: ./1_build_ren_netz.sh --ohne-freigabe"):
            return 1
        logging.info("Vorprüfung der Freigabe: Code committet, infravelo-apps und bun vorhanden")
        return 0

    new_path = args.neu or input_path(args.gebiet)
    old_path = args.freigegeben or released_path(args.gebiet)
    if not new_path.exists():
        raise SystemExit(f"{new_path} missing (run write_app_input.py)")

    with tempfile.TemporaryDirectory() as tmp:
        entries_file = Path(tmp) / "entries.json"
        if args.export:
            export = json.loads(args.export.read_text(encoding="utf-8"))
        else:
            export = kv_entries.fetch_entries(args.gebiet)
        entries_file.write_text(json.dumps(export, ensure_ascii=False), encoding="utf-8")
        new_report = run_queue_report(new_path, entries_file)
        old_report = run_queue_report(old_path, entries_file) if old_path.exists() else None

    new_data = json.loads(new_path.read_text(encoding="utf-8"))
    old_data = json.loads(old_path.read_text(encoding="utf-8")) if old_path.exists() else None
    manifest_path = RELEASED_DIR / "manifest.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    extra = entry_problems(len(export["entries"]), (previous.get("eintraege") or {}).get("anzahl"),
                           new_report["entries"]["unreadable"])
    extra += conflict_problems(read_conflicts(CONFLICTS_PATH), read_conflicts(RELEASED_DIR / RELEASED_CONFLICTS_NAME))
    result = compare(new_report, old_report, ren_edges(new_data), ren_edges(old_data) if old_data else None,
                     active_corrections(export["entries"]), args.akzeptieren, extra,
                     merged_away=kv_entries.merged_away_refs(export["entries"]))
    new_meta = {"path": str(new_path), "erzeugt_am": new_data.get("erzeugt_am"), "sha256": sha256(new_path)}
    old_meta = ({"path": str(old_path), "erzeugt_am": old_data.get("erzeugt_am"), "sha256": sha256(old_path)}
                if old_data else None)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report_markdown(result, new_meta, old_meta), encoding="utf-8")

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
    if result["fehler"]:
        for item in result["fehler"]:
            logging.error(item["text"])
        logging.error(f"{len(result['fehler'])} Fehler: die Eingabedatei ist NICHT freigegeben. Ursache beheben oder "
                      f"einzeln annehmen mit --akzeptieren und dem Schlüssel in [eckigen Klammern].")
        return 1
    if args.freigeben:
        if log_problems(release_blockers(new_data.get("erzeugt_am")),
                        "Nicht freigegeben: erst committen, dann bauen und freigeben (der Stand muss nachvollziehbar "
                        "sein)."):
            return 1
        entries_meta = {"quelle": str(args.export) if args.export else "KV", "anzahl": len(export["entries"]),
                        "gelesen_am": export.get("exported_at")}
        target = release(new_path, args.gebiet, new_report, result, args.akzeptieren, entries_meta)
        logging.info(f"Freigegeben: {target} (in der App importieren)")
    else:
        logging.info("Keine Fehler; freigeben mit --freigeben")
    return 0


if __name__ == "__main__":
    sys.exit(main())
