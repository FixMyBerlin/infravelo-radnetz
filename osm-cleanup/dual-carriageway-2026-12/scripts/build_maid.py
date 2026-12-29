"""MAID lists: set or remove dual_carriageway=yes (Berlin, December 2026).

Usage (from the project root, after detect.py):
  .venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/build_maid.py <output dir>

Reads `<output dir>/ways.pkl` and writes the lists to `<output dir>/maid/` and the counts to `<output dir>/summary.json`.

Four lists, each once for the RVN (a task with at least one way in the RVN) and once for the rest of Berlin:
1. carriageways without the tag. One task is a section of a street: the untagged ways of class A and B that follow
   each other on the same street, together with those of the other carriageway next to them, at most MAX_WAYS ways.
2. islands and deltas without the tag (`split` in detect.py) that are not part of such a section. One task holds those
   of one street that lie within NEAR_SPLIT m of each other.
3. special cases without the tag: ways of class C, and sections whose carriageways are more than WIDE m apart.
4. ways that carry the tag but should not: two-way roads, links, roundabouts and motorways, and runs of one-way ways
   without another carriageway (`unpaired_runs`).
A task keeps its list and its `task_id` for good, since Maid stores what is done or ignored under `list_id` and
`task_id`. So the script first reads the lists in `../maid/`: a task there stays in its list with the ways that still
need the answer (`keep`), whatever class or section they would get now, and is gone when none does. Ways that are in no
task there never join one; they form new tasks with ids of their own.

Ways in `false_positives.csv` and streets that run around a square (`ring` in detect.py) are in none of the lists 1-3.

"Nein" is the status "Ignorieren" in Maid, not an option: Maid exports the ignored tasks of a list (menu "⋯"), and
`add_false_positives.py` adds their ways to `false_positives.csv`. An option with `"action": "none"` only marks the
task done and is not exported.
"""

import json
import pickle
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from pyproj import Transformer
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

LIST_DATE = date.today().isoformat()
LIST_SUFFIX = "2026-12"  # part of every list_id; it names the lists, not the date of a run, and never changes
PUBLISHED = Path(__file__).resolve().parents[1] / "maid"
MAX_WAYS = 40
NEAR_SPLIT = 250.0  # m between islands or deltas of one street in the same task
WIDE = 35.0  # m between the carriageways, mean weighted by length
SHORT_RUN = 60.0  # m: a shorter run next to a paired tagged way is a junction or end piece (detect.SHORT)
THIN_LOOP = 12.0  # m: a loop narrower than this is a split around a traffic island
NEAR_SAME = 200.0  # m: look this far for a tagged way of the same street outside the run
YES = {"yes", "1", "true"}
PAIR_SHARE = 0.5  # share of a way's points with another carriageway (detect.PAIR_SHARE)
TO_UTM = Transformer.from_crs(4326, 25833, always_xy=True).transform
NET_ORDER = {"rvn": 0, "ren": 1, "rest": 2}
NET_DE = {"rvn": "Radvorrangnetz", "ren": "Radverkehrsnetz (REN)", "rest": "außerhalb des Radverkehrsnetzes"}
REGIONS = {"rvn": "Radvorrangnetz", "rest": "übriges Berlin"}
CLASS_DE = {
    "A": "hoch: Gegenfahrbahn gefunden, Nachbarwege schon getaggt",
    "B": "mittel: Gegenfahrbahn gefunden, nichts in der Nähe getaggt",
    "C": "niedrig: Sonderfall, bitte genau prüfen",
    "split": "hoch: Mittelinsel oder Delta an der Form erkannt",
}
CLASS_ORDER = {"A": 0, "B": 1}

LISTS = {
    "fahrbahnen": ("1-fahrbahnen", "dual_carriageway ergänzen – getrennte Fahrbahnen",
                   "Straßenabschnitte mit getrennten Richtungsfahrbahnen, denen `dual_carriageway=yes` fehlt. Zuerst "
                   "die Lücken in schon getaggten Straßen, dann die Straßen ohne Tag."),
    "inseln": ("2-inseln-deltas", "dual_carriageway ergänzen – Mittelinseln und Deltas",
               "Stellen, an denen sich eine Straße nur kurz in zwei Einbahn-Fahrbahnen teilt: um eine Mittelinsel "
               "(zum Beispiel an einem Fußgängerübergang) oder vor einer anderen Straße wie ein Flussdelta."),
    "pruefen": ("3-pruefen", "dual_carriageway – Sonderfälle prüfen",
                "Fahrbahnen ohne Namen, sehr nah (unter 7 m) oder weit (über 35 m) auseinanderliegende Fahrbahnen und "
                "einzelne kurze Endstücke. Hier ist oft „Ignorieren“ richtig."),
    "entfernen": ("4-entfernen", "dual_carriageway entfernen – falsch getaggt",
                  "Wege mit `dual_carriageway=yes`, die keine getrennte Richtungsfahrbahn sind: Einbahn-Wege ohne "
                  "Gegenfahrbahn, Straßen ohne Einbahnregel, Rampen, Kreisverkehre und Autobahnen. Mittelinseln, "
                  "Deltas und Stücke in Kreuzungen sind nicht dabei, sie behalten das Tag."),
}

RULES = (
    "\n\n`dual_carriageway=yes` gehört an die beiden Einbahn-Wege, wenn die Richtungen baulich getrennt sind:\n"
    "- Mittelstreifen: Grünstreifen, Bordstein, Gleisbett, Leitplanke oder Mauer, auch durch die Kreuzung hindurch\n"
    "- Mittelinsel: die Straße teilt sich kurz um eine Insel, zum Beispiel an einem Fußgängerübergang\n"
    "- Delta: die Straße teilt sich vor einer anderen Straße auf\n\n"
    "Kein Tag bekommen Kreisverkehre und Straßen, die als Einbahnstraße um einen Platz führen."
)
INTRO = RULES + (
    "\n\n**Ja:** die Antwort „Ja, getrennte Richtungsfahrbahn“ setzt `dual_carriageway=yes` an allen Wegen der Aufgabe.\n\n"
    "**Nein:** den Status „Ignorieren“ wählen. Die ignorierten Aufgaben lädt man in Maid über das Menü „⋯“ der "
    "Liste herunter („Herunterladen“ oder „Ignorierte kopieren“); `add_false_positives.py` trägt ihre Wege in "
    "`false_positives.csv` ein, dann kommen sie nicht wieder."
)
REMOVE_INTRO = (
    "\n\n**Tag entfernen:** die Antwort „dual_carriageway entfernen“ entfernt das Tag an allen Wegen der Aufgabe.\n\n"
    "**Das Tag stimmt:** den Status „Ignorieren“ wählen. Die ignorierten Aufgaben lädt man in Maid über das Menü „⋯“ "
    "der Liste herunter; `add_false_positives.py` trägt ihre Wege in `false_positives.csv` ein."
)
KIND_DE = {
    "two_way": "Straße ohne Einbahnregel",
    "link": "Rampe",
    "roundabout": "Kreisverkehr",
    "motorway": "Autobahn",
    "bus": "Busstraße",
}
RUN_DE = {
    "hoch": "hoch: kein getaggter Weg mit Gegenfahrbahn schließt an",
    "mittel": "mittel: langes Stück ohne Gegenfahrbahn, schließt an eine getrennte Fahrbahn an",
}
REMOVE_ORDER = {"hoch": 0, "two_way": 1, "link": 2, "roundabout": 3, "motorway": 4, "bus": 5, "mittel": 6}


class Groups:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def join(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def sections(rows, ways):
    """Lists of rows that form one task."""
    by_id = {r["way"]: r for r in rows}
    bucket = {r["way"]: ("C" if r["class"] == "C" else "AB") for r in rows}
    starts = defaultdict(list)
    for r in rows:
        starts[ways[r["way"]]["start"]].append(r["way"])
    groups = Groups()
    for r in rows:
        groups.find(r["way"])
        for nxt in starts[ways[r["way"]]["end"]]:
            if bucket[nxt] == bucket[r["way"]] and by_id[nxt]["street"] == r["street"]:
                groups.join(r["way"], nxt)
        for p in r["partner_ways"].split():
            p = int(p)
            if p in by_id and bucket[p] == bucket[r["way"]] and by_id[p]["street"] == r["street"]:
                groups.join(r["way"], p)
    members = defaultdict(list)
    for r in rows:
        members[groups.find(r["way"])].append(r)
    out = []
    for group in members.values():
        group.sort(key=lambda r: (ways[r["way"]]["lonlat"][0][0], ways[r["way"]]["lonlat"][0][1]))
        for i in range(0, len(group), MAX_WAYS):
            out.append(group[i:i + MAX_WAYS])
    return out


def section_class(section):
    """The list of a section (key of LISTS)."""
    if any(r["class"] == "C" for r in section):
        return "pruefen"
    if all(r["split"] for r in section):
        return "inseln"
    return "pruefen" if is_wide(section) else "fahrbahnen"


def to_utm_line(lonlat):
    return LineString([TO_UTM(*c) for c in lonlat])


def join_splits(groups, ways):
    """Joins the sections of one street that lie within NEAR_SPLIT m of each other, at most MAX_WAYS ways each."""
    geoms = [unary_union([to_utm_line(ways[r["way"]]["lonlat"]) for r in g]) for g in groups]
    streets = defaultdict(list)
    for i, g in enumerate(groups):
        streets[g[0]["street"]].append(i)
    joined = Groups()
    for street, members in streets.items():
        for k, i in enumerate(members):
            joined.find(i)
            for j in members[:k] if street else []:
                if geoms[i].distance(geoms[j]) <= NEAR_SPLIT:
                    joined.join(i, j)
    parts = defaultdict(list)
    for i in range(len(groups)):
        parts[joined.find(i)].append(i)
    out = []
    for part in parts.values():
        part.sort(key=lambda i: (geoms[i].centroid.x, geoms[i].centroid.y))
        current = []
        for i in part:
            if current and len(current) + len(groups[i]) > MAX_WAYS:
                out.append(current)
                current = []
            current = current + groups[i]
        out.append(current)
    return out


def is_wide(section):
    length = sum(r["length_m"] for r in section)
    return sum(r["dist_median"] * r["length_m"] for r in section) / length > WIDE


def label(section, ways):
    names = Counter(ways[r["way"]]["name"] or ways[r["way"]]["ref"] for r in section)
    name = names.most_common(1)[0][0]
    return name or "Straße ohne Namen"


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def task(section, topic, ways):
    ids = sorted(r["way"] for r in section)
    net = min((r["net"] for r in section), key=NET_ORDER.get)
    name = label(section, ways)
    length = round(sum(r["length_m"] for r in section))
    cls = {"inseln": "split", "pruefen": "C"}.get(topic) or ("A" if any(r["class"] == "A" for r in section) else "B")
    lines = []
    for r in sorted(section, key=lambda r: r["way"]):
        lines.append(f"- way/{r['way']} ({r['highway']}, {round(r['length_m'])} m): {r['reason'] or 'kein Grund'}")
    hint = ""
    if topic == "pruefen" and all(r["class"] != "C" for r in section):
        hint = ("\n\nDie Fahrbahnen liegen weit auseinander: Oft sind das zwei Seiten eines Platzes oder "
                "zwei getrennte Straßen, dann „Ignorieren“.")
    description = (
        f"**{name}**: {plural(len(ids), 'Weg', 'Wege')} ohne `dual_carriageway`, zusammen {length} m, {NET_DE[net]}.\n\n"
        f"Konfidenz {CLASS_DE[cls]}.\n\n" + "\n".join(lines) + hint + INTRO
    )
    question = "Mittelinsel oder Delta?" if topic == "inseln" else "getrennte Richtungsfahrbahn?"
    coords = [[[round(x, 7), round(y, 7)] for x, y in ways[i]["lonlat"]] for i in ids]
    osm = [f"way/{i}" for i in ids]
    return {
        "type": "Feature",
        "geometry": {"type": "MultiLineString", "coordinates": coords},
        "properties": {
            "task_id": f"dc-{ids[0]}",
            "title": f"{name}: {question} ({plural(len(ids), 'Weg', 'Wege')})",
            "description": description,
            "osm": osm,
            "links": [
                "https://wiki.openstreetmap.org/wiki/Key:dual_carriageway",
                f"https://www.openstreetmap.org/way/{ids[0]}",
            ],
            "options": [
                {
                    "id": "yes",
                    "label": "Ja, getrennte Richtungsfahrbahn",
                    "description": "Mittelstreifen, Mittelinsel oder Delta zwischen den Richtungen. Setzt `dual_carriageway=yes` "
                                   "an allen Wegen der Aufgabe.",
                    "set": {"dual_carriageway": "yes"},
                    "osm": osm,
                },
            ],
            "class": cls,
            "net": net,
            "length_m": length,
        },
    }


def join_others(others):
    """Groups of tagged ways that are no carriageway: same kind and street, touching each other."""
    at = defaultdict(list)
    for i, w in enumerate(others):
        for c in w["lonlat"]:
            at[c].append(i)
    groups = Groups()
    for i in range(len(others)):
        groups.find(i)
    for touching in at.values():
        for i in touching:
            for j in touching:
                if i < j and all(others[i][k] == others[j][k] for k in ("kind", "name")):
                    groups.join(i, j)
    members = defaultdict(list)
    for i, w in enumerate(others):
        members[groups.find(i)].append(w)
    return [g[i:i + MAX_WAYS] for g in members.values() for i in range(0, len(g), MAX_WAYS)]


def remove_task(task_id, title, text, ids, lonlats, **props):
    osm = [f"way/{i}" for i in ids]
    return {
        "type": "Feature",
        "geometry": {"type": "MultiLineString",
                     "coordinates": [[[round(x, 7), round(y, 7)] for x, y in line] for line in lonlats]},
        "properties": {
            "task_id": task_id,
            "title": title,
            "description": text + REMOVE_INTRO,
            "osm": osm,
            "links": [
                "https://wiki.openstreetmap.org/wiki/Key:dual_carriageway",
                f"https://www.openstreetmap.org/way/{ids[0]}",
            ],
            "options": [{"id": "remove", "label": "dual_carriageway entfernen", "remove": ["dual_carriageway"],
                         "osm": osm}],
            **props,
        },
    }


def other_task(group):
    group = sorted(group, key=lambda w: w["way"])
    first = group[0]
    kind, name = first["kind"], first["name"] or first["tags"]["highway"]
    net = min((w["net"] for w in group), key=NET_ORDER.get)
    length = round(sum(w["length_m"] for w in group))
    hints = {
        "two_way": "Die Straße hat keine Einbahnregel. Ist sie eine getrennte Fahrbahn, die als eine Linie gezeichnet "
                   "ist, oder eine Fahrbahn ohne Mittelstreifen? Ist sie eigentlich eine Einbahn-Fahrbahn, fehlt "
                   "`oneway`: das bitte von Hand ergänzen und die Aufgabe ignorieren.",
        "link": "Eine Rampe oder Abbiegespur gehört nicht zu einer getrennten Fahrbahn, auch wenn sie neben einem "
                "Mittelstreifen liegt.",
        "roundabout": "Ein Kreisverkehr ist keine getrennte Fahrbahn.",
        "motorway": "Eine Autobahn ist immer getrennt; das Tag ist überflüssig.",
        "bus": "Eine Busstraße ist keine Fahrbahn einer getrennten Straße.",
    }
    lines = [f"- way/{w['way']} ({w['tags']['highway']}, {round(w['length_m'])} m)" for w in group]
    text = (f"**{name}**: {plural(len(group), 'Weg', 'Wege')} mit `dual_carriageway=yes`, zusammen {length} m, "
            f"{NET_DE[net]}. Keine Einbahn-Fahrbahn, sondern: {KIND_DE[kind]}.\n\n" + "\n".join(lines)
            + f"\n\n{hints[kind]}")
    return remove_task(f"dc-other-{first['way']}",
                       f"{name}: dual_carriageway an {KIND_DE[kind]}? ({plural(len(group), 'Weg', 'Wege')})",
                       text, [w["way"] for w in group], [w["lonlat"] for w in group],
                       level=kind, net=net, length_m=length)


def unpaired_runs(rows, ways):
    """Runs of touching one-way ways with dual_carriageway=yes and no other carriageway, with a confidence.

    Ways around an island and in a delta count like ways with another carriageway. A run up to SHORT_RUN m long next
    to such a way is a junction piece or the end of the dual carriageway, and keeps the tag."""
    tagged = [r for r in rows if r["dual_carriageway"] in YES]
    # Only a way with its own other carriageway counts, not the class: junction pieces get theirs from tagged
    # neighbours.
    paired = {r["way"] for r in tagged if r["share"] >= PAIR_SHARE or r["split"]}
    by_node = defaultdict(set)
    for r in tagged:
        by_node[ways[r["way"]]["start"]].add(r["way"])
        by_node[ways[r["way"]]["end"]].add(r["way"])
    groups = Groups()
    lone = [r for r in tagged if r["way"] not in paired]
    for r in lone:
        groups.find(r["way"])
        for node in (ways[r["way"]]["start"], ways[r["way"]]["end"]):
            for other in by_node[node] - paired:
                groups.join(r["way"], other)
    members = defaultdict(list)
    for r in lone:
        members[groups.find(r["way"])].append(r)
    lines = {r["way"]: to_utm_line(ways[r["way"]]["lonlat"]) for r in tagged}
    out = []
    for run in members.values():
        ids = {r["way"] for r in run}
        if any(r["false_positive"] for r in run):
            continue
        length = sum(r["length_m"] for r in run)
        ends = {n for i in ids for n in (ways[i]["start"], ways[i]["end"]) if by_node[n] & paired}
        if ends and length <= SHORT_RUN:
            continue
        geom = unary_union([lines[i] for i in ids])
        loop = max(polygonize(geom), key=lambda g: g.area, default=None)
        if loop is not None and 2 * loop.area / loop.length < THIN_LOOP:
            continue
        streets = {r["street"] for r in run if r["street"]}
        near = [lines[r["way"]].distance(geom) for r in tagged if r["way"] not in ids and r["street"] in streets]
        near = min((d for d in near if d <= NEAR_SAME), default=None)
        out.append({"rows": run, "level": "mittel" if ends else "hoch", "ring": loop is not None, "near_same": near,
                    "length_m": length})
    return out


def part_of_run(run, section):
    return {**run, "rows": section, "length_m": sum(r["length_m"] for r in section)}


def unpaired_task(run, ways):
    section = sorted(run["rows"], key=lambda r: r["way"])
    ids = [r["way"] for r in section]
    net = min((r["net"] for r in section), key=NET_ORDER.get)
    name = label(section, ways)
    length = round(run["length_m"])
    lines = [f"- way/{r['way']} ({r['highway']}, {round(r['length_m'])} m)" for r in section]
    hints = []
    if run["ring"]:
        hints.append("Die Wege bilden einen Ring um eine Fläche (Platz, Grünfläche, Kirche). Ein Ring ist keine "
                     "getrennte Richtungsfahrbahn.")
    if run["level"] == "mittel":
        hints.append("Liegt die Gegenfahrbahn mehr als 60 m entfernt (breiter Mittelstreifen, Wald, Gleise) oder in "
                     "einem Tunnel, stimmt das Tag: dann „Ignorieren“.")
    if run["near_same"] is not None:
        hints.append(f"Der nächste andere Weg derselben Straße mit dem Tag liegt {round(run['near_same'])} m entfernt.")
    text = (f"**{name}**: {plural(len(ids), 'Einbahn-Weg', 'Einbahn-Wege')} mit `dual_carriageway=yes`, zusammen "
            f"{length} m, {NET_DE[net]}. Daneben liegt keine gegenläufige Fahrbahn (bis 60 m).\n\n"
            f"Konfidenz {RUN_DE[run['level']]}.\n\n" + "\n".join(lines) + "\n\n" + " ".join(hints)).rstrip()
    return remove_task(f"dc-lone-{ids[0]}",
                       f"{name}: dual_carriageway ohne Gegenfahrbahn ({plural(len(ids), 'Weg', 'Wege')})",
                       text, ids, [ways[i]["lonlat"] for i in ids], level=run["level"], net=net, length_m=length)


def tagged_others(data):
    """Tagged ways that are no one-way carriageway, without the links that are a branch of an island or a delta."""
    ways = data["ways"]
    split_ends = {(r["street"], c) for r in data["rows"] if r["split"]
                  for c in (ways[r["way"]]["lonlat"][0], ways[r["way"]]["lonlat"][-1])}
    out = []
    for w in data["tagged_others"]:
        name = w["tags"].get("name") or w["tags"].get("ref") or ""
        ends = (w["lonlat"][0], w["lonlat"][-1])
        branch = w["kind"] == "link" and name and any((name.strip().lower(), c) in split_ends for c in ends)
        if not w["false_positive"] and not branch:
            out.append({**w, "name": name})
    return out


def published():
    """{(region, topic): {task_id: way ids}} of the lists in PUBLISHED."""
    out = {}
    for region in REGIONS:
        for topic, (name, _, _) in LISTS.items():
            path = PUBLISHED / f"berlin-dual-carriageway-{region}-{name}.json"
            if path.exists():
                features = json.loads(path.read_text(encoding="utf-8"))["features"]
                out[region, topic] = {t["properties"]["task_id"]: [int(o.split("/")[1]) for o in t["properties"]["osm"]]
                                      for t in features}
    return out


def keep(tasks, open_ways, build):
    """Published tasks with those of their ways that are still in `open_ways` (by id), and the ids of these ways."""
    kept, used = [], set()
    for task_id, ids in tasks.items():
        items = [open_ways[i] for i in ids if i in open_ways and i not in used]
        if items:
            built = build(items)
            built["properties"]["task_id"] = task_id
            kept.append(built)
            used.update(i for i in ids if i in open_ways)
    return kept, used


def own_ids(new, taken):
    """Gives a new task another id when a published one has it already (its way left that task and came back)."""
    for t in new:
        q = t["properties"]
        base, n = q["task_id"], 2
        while q["task_id"] in taken:
            q["task_id"] = f"{base}-{n}"
            n += 1
        taken.add(q["task_id"])


def main(out_dir):
    out = Path(out_dir)
    data = pickle.load(open(out / "ways.pkl", "rb"))
    rows, ways, extract = data["rows"], data["ways"], data["extract"]
    todo = [r for r in rows if r["class"] and r["dual_carriageway"] == "" and not r["false_positive"]]
    old = published()
    taken = {task_id for tasks in old.values() for task_id in tasks}
    lists = defaultdict(list)

    # lists 1 to 3: ways without the tag
    open_ways, used = {r["way"]: r for r in todo}, set()
    for region in REGIONS:
        for topic in ("fahrbahnen", "inseln", "pruefen"):
            lists[region, topic], ids = keep(old.get((region, topic), {}), open_ways,
                                             lambda section, topic=topic: task(section, topic, ways))
            used |= ids
    by_topic = defaultdict(list)
    for section in sections([r for r in todo if r["way"] not in used], ways):
        by_topic[section_class(section)].append(section)
    by_topic["inseln"] = join_splits(by_topic["inseln"], ways)
    tasks = {topic: [task(s, topic, ways) for s in by_topic[topic]] for topic in ("fahrbahnen", "inseln", "pruefen")}

    # list 4: ways that should not carry it
    others, runs = {w["way"]: w for w in tagged_others(data)}, unpaired_runs(rows, ways)
    run_of = {r["way"]: (r, run) for run in runs for r in run["rows"]}
    used = set()
    for region in REGIONS:
        of_list = old.get((region, "entfernen"), {})
        kept, ids = keep({k: v for k, v in of_list.items() if k.startswith("dc-other-")}, others, other_task)
        kept_runs, run_ids = keep({k: v for k, v in of_list.items() if k.startswith("dc-lone-")}, run_of,
                                  lambda items: unpaired_task(part_of_run(items[0][1], [r for r, _ in items]), ways))
        lists[region, "entfernen"] = kept + kept_runs
        used |= ids | run_ids
    rests = [(run, [r for r in run["rows"] if r["way"] not in used]) for run in runs]
    tasks["entfernen"] = ([other_task(g) for g in join_others([w for i, w in others.items() if i not in used])]
                          + [unpaired_task(part_of_run(run, rest), ways) for run, rest in rests if rest])
    new_tasks = 0
    for topic, new in tasks.items():
        own_ids(new, taken)
        new_tasks += len(new)
        for t in new:
            lists["rvn" if t["properties"]["net"] == "rvn" else "rest", topic].append(t)

    def order(t):
        q = t["properties"]
        return (CLASS_ORDER.get(q.get("class"), 0), REMOVE_ORDER.get(q.get("level"), 0), NET_ORDER[q["net"]],
                -q["length_m"])

    (out / "maid").mkdir(exist_ok=True)
    summary = {"extract": extract, "list_date": LIST_DATE,
               "false_positives_skipped": sum(1 for r in rows if r["class"] and r["false_positive"])
               + sum(1 for w in data["tagged_others"] if w["false_positive"]),
               "ring_ways_untagged": sum(1 for r in rows if r["ring"] and r["dual_carriageway"] == ""),
               "junction_pieces_in_lists": sum(1 for r in todo if r["junction_piece"]),
               "split_ways_in_lists": dict(Counter(r["split"] for r in todo if r["split"])),
               "tasks_published": sum(len(t) for t in old.values()), "tasks_new": new_tasks,
               "lists": {}}
    for region, region_de in REGIONS.items():
        for topic, (name, title, text) in LISTS.items():
            feats = sorted(lists[region, topic], key=order)
            list_id = f"berlin-dual-carriageway-{region}-{name}"
            doc = {
                "type": "FeatureCollection",
                "maid_tasks": {
                    "version": 1, "list_id": f"{list_id}-{LIST_SUFFIX}", "title": f"{region_de}: {title}",
                    "description": f"{text} Gebiet: {region_de} (Auszug {extract} UTC, Liste {LIST_DATE})."
                                   + (RULES + REMOVE_INTRO if topic == "entfernen" else INTRO),
                },
                "features": feats,
            }
            with open(out / "maid" / f"{list_id}.json", "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, indent=1)
            summary["lists"][list_id] = {
                "tasks": len(feats), "ways": sum(len(t["properties"]["osm"]) for t in feats),
                "km": round(sum(t["properties"]["length_m"] for t in feats) / 1000, 1),
                "by_class": dict(Counter(t["properties"].get("class") or t["properties"]["level"] for t in feats)),
            }
    with open(out / "summary.json", "w") as f:
        json.dump(summary, f, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
