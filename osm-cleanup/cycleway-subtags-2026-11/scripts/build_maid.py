"""MAID lists: `segregated` and `traffic_mode=foot` on lanes tagged on the road line (Berlin, November 2026).

Usage (from the project root):
  .venv/bin/python -I osm-cleanup/cycleway-subtags-2026-11/scripts/build_maid.py <berlin.osm.pbf> <output dir>

Lanes on the carriageway (`cycleway:<side>=lane`, also via `cycleway:both` and `cycleway`) with
- `segregated` (`cycleway:<side>:segregated`, `…:both:…`, `cycleway:segregated`), or
- foot traffic next to them (`cycleway:<side>:traffic_mode[:left|:right]=foot`).
Both describe a footway on the same way. tilda-geo then reads the lane as a foot and cycle path next to the road, or
never as a protected lane. A lane lies on the carriageway, so the tags are wrong there, unless the "lane" is really a
track next to the footway. The task asks which one it is.

Four lists: per case one for the RVN (`osm-cleanup/oneway-2026-11/rvn_way_ids.txt`) and one for the rest of Berlin.
A way with both cases is only in the `segregated` list; its answers also handle the foot traffic.
"""

import json
import re
import sys
from datetime import date
from pathlib import Path

import osmium

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import RVN_IDS, SEPARATE_HIGHWAYS, SIDES, SUB_KEY, side_type, side_value  # noqa: E402

LIST_DATE = date.today().isoformat()
SIDE_DE = {"left": "links", "right": "rechts"}
TRAFFIC_MODE = re.compile(r"traffic_mode(:left|:right|:both)?")


def lane_sides(tags, key):
    """The lane sides that read `key` (a side key reads only its side, `both` and the plain key both sides)."""
    m = SUB_KEY.match(key)
    sides = [m.group(1)] if m.group(1) in SIDES else list(SIDES)
    return [s for s in sides if side_type(tags, s) == "lane"
            and side_value(tags, s, "lane") in (None, "advisory", "exclusive")]


def find(tags):
    """{case: (keys, sides)} with the cases `segregated` and `foot`."""
    found = {}
    for key, value in tags.items():
        m = SUB_KEY.match(key)
        if not m:
            continue
        sub = m.group(2)
        case = "segregated" if sub == "segregated" else "foot" if TRAFFIC_MODE.fullmatch(sub) and value == "foot" else None
        sides = lane_sides(tags, key) if case else []
        if sides:
            keys, all_sides = found.setdefault(case, ([], set()))
            keys.append(key)
            all_sides.update(sides)
    return found


class Reader(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.hits = []

    def way(self, w):
        tags = {t.k: t.v for t in w.tags}
        if not tags.get("highway") or tags["highway"] in SEPARATE_HIGHWAYS:
            return
        found = find(tags)
        if not found:
            return
        try:
            lonlat = [(round(n.lon, 7), round(n.lat, 7)) for n in w.nodes]
        except osmium.InvalidLocationError:
            return
        self.hits.append({"id": w.id, "tags": tags, "found": found, "lonlat": lonlat})


def task(hit, case):
    tags = hit["tags"]
    keys = sorted({k for c in hit["found"].values() for k in c[0]})  # all foot and segregated keys of the way
    sides = sorted(set().union(*(c[1] for c in hit["found"].values())), key=SIDES.index)
    side_text = " und ".join(SIDE_DE[s] for s in sides)
    lanes = sorted({side_value(tags, s, "lane") or "lane" for s in sides})
    name = tags.get("name") or tags.get("highway")
    what = "mit `segregated`" if case == "segregated" else "mit Fußverkehr"
    options = [{
        "id": "lane",
        "label": "Spur auf der Fahrbahn, Gehweg dahinter (Bordstein)",
        "description": "Die Fuß-Angaben gehören nicht zur Spur. Sie werden entfernt; der Gehweg ist eigene Geometrie oder `sidewalk`.",
        "remove": keys,
    }]
    both_only = all(f"cycleway:{s}" not in tags for s in sides) and tags.get("cycleway:both") == "lane"
    per_side = all(tags.get(f"cycleway:{s}") == "lane" for s in sides)
    if (both_only and sides == ["left", "right"]) or per_side:
        lane_keys = ["cycleway:both:lane"] if both_only else [f"cycleway:{s}:lane" for s in sides]
        options.append({
            "id": "track",
            "label": "Radweg im Seitenraum neben dem Gehweg (getrennter Geh- und Radweg)",
            "description": "Dann ist es kein Schutz- oder Radfahrstreifen: `lane` wird zu `track`, die Fuß-Angaben bleiben.",
            "set": {"cycleway:both": "track"} if both_only else {f"cycleway:{s}": "track" for s in sides},
            "remove": [k for k in lane_keys if k in tags],
        })
    options.append({
        "id": "keep",
        "label": "Die Angaben stimmen so",
        "description": "Nichts ändern, Aufgabe als erledigt markieren. Gern einen Hinweis in `note` ergänzen.",
        "set": {f"cycleway:{sides[0]}:check_date": LIST_DATE},
    })
    why = ("`segregated` beschreibt, wie Rad- und Fußverkehr auf demselben Weg getrennt sind. Eine Spur liegt auf der "
           "Fahrbahn, der Gehweg dahinter ist ein eigener Weg. TILDA erkennt eine Spur mit `segregated` nie als "
           "geschützten Radfahrstreifen." if case == "segregated" else
           "Fußverkehr direkt neben einer Spur auf der Fahrbahn gibt es nicht; das passt zu einem getrennten Geh- und "
           "Radweg im Seitenraum. TILDA liest die Spur deshalb als Geh- und Radweg neben der Straße.")
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": hit["lonlat"]},
        "properties": {
            "task_id": f"way-{hit['id']}",
            "title": f"{name}: Spur {side_text} {what} prüfen",
            "description": f"Getaggt ist eine Spur auf der Fahrbahn ({', '.join(lanes)}) {side_text}, zugleich mit:\n\n"
                           + "\n".join(f"- `{k}={tags[k]}`" for k in keys)
                           + f"\n\n{why} Bitte im Luftbild oder in Mapillary prüfen, was es ist.",
            "osm": [f"way/{hit['id']}"],
            "links": ["https://wiki.openstreetmap.org/wiki/Key:cycleway", f"https://www.openstreetmap.org/way/{hit['id']}"],
            "options": options,
        },
    }


LISTS = {
    ("segregated", "rvn"): ("berlin-rvn-spur-segregated", "Radvorrangnetz Berlin: Spuren mit `segregated` prüfen", "Nur Wege im Radvorrangnetz."),
    ("segregated", "rest"): ("berlin-spur-segregated", "Berlin: Spuren mit `segregated` prüfen", "Berlin ohne das Radvorrangnetz."),
    ("foot", "rvn"): ("berlin-rvn-spur-fussverkehr", "Radvorrangnetz Berlin: Spuren mit Fußverkehr prüfen", "Nur Wege im Radvorrangnetz."),
    ("foot", "rest"): ("berlin-spur-fussverkehr", "Berlin: Spuren mit Fußverkehr prüfen", "Berlin ohne das Radvorrangnetz."),
}
LIST_DESCRIPTION = {
    "segregated": "Spuren auf der Fahrbahn (`cycleway:<Seite>=lane`) mit `segregated`. Das beschreibt einen Gehweg auf "
                  "demselben Weg; TILDA erkennt solche Spuren nie als geschützten Radfahrstreifen.",
    "foot": "Spuren auf der Fahrbahn (`cycleway:<Seite>=lane`) mit Fußverkehr daneben (`traffic_mode=foot`). TILDA liest "
            "sie als getrennten Geh- und Radweg neben der Straße.",
}


def main(pbf, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    header = osmium.io.Reader(pbf, osmium.osm.osm_entity_bits.NOTHING).header()
    extract = (header.get("osmosis_replication_timestamp") or header.get("timestamp") or "?")[:10]
    rvn = {int(line) for line in open(RVN_IDS) if line.strip() and not line.startswith("#")}
    reader = Reader()
    reader.apply_file(pbf, locations=True, idx="flex_mem")

    features = {key: [] for key in LISTS}
    for hit in sorted(reader.hits, key=lambda h: h["id"]):
        case = "segregated" if "segregated" in hit["found"] else "foot"
        features[(case, "rvn" if hit["id"] in rvn else "rest")].append(task(hit, case))
    counts = {}
    for (case, net), (list_id, title, scope) in LISTS.items():
        doc = {
            "type": "FeatureCollection",
            "maid_tasks": {"version": 1, "list_id": f"{list_id}-{LIST_DATE[:7]}", "title": title,
                           "description": f"{LIST_DESCRIPTION[case]} {scope} (Auszug {extract}, Liste {LIST_DATE})."},
            "features": features[(case, net)],
        }
        with open(out / f"{list_id}.json", "w") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        counts[list_id] = len(doc["features"])
    both = sum(1 for h in reader.hits if len(h["found"]) == 2)
    print(json.dumps({"extract": extract, "tasks": counts, "ways_with_both_cases": both}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
