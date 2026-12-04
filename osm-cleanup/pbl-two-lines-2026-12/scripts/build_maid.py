"""MAID list: separate cycleways with the footway right next to them, read as protected lanes until now (Berlin, December 2026).

Usage (from the project root):
  .venv/bin/python -I osm-cleanup/pbl-two-lines-2026-12/scripts/build_maid.py "$PBF_DIR/berlin-latest.osm.pbf" \
    osm-cleanup/pbl-two-lines-2026-12/way_ids.txt osm-cleanup/pbl-two-lines-2026-12/maid

A separate `highway=cycleway` with bollards or parking towards the road and `traffic_mode:right=foot` without a
separation on that side: tilda-geo read it as a protected lane (PBL), unless `segregated` was set. From the next release
on tilda-geo reads it as the cycle half of a segregated foot and cycle path mapped as two lines. A PBL lies on the
carriageway and has the kerb on the footway side, so it needs no `traffic_mode:right`. The task asks which one it is.

Reads tags and geometry from the local extract (shared PBF cache, see skill osm-pbfs; update it to the minute first),
never from a public API. The street name is `is_sidepath:of:name`, else the nearest named road within 50 m.
"""

import json
import math
import sys
from datetime import date
from pathlib import Path

import osmium

LIST_DATE = date.today().isoformat()
PROTECTIVE = {"bollard", "flex_post", "vertical_panel", "studs", "bump", "planter", "fence", "jersey_barrier", "guard_rail"}
ROADS = {"trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "living_street"}
NEAR_M = 50


class Ways(osmium.SimpleHandler):
    """The listed ways with tags and geometry."""

    def __init__(self, ids):
        super().__init__()
        self.ids = ids
        self.found = {}

    def way(self, w):
        if w.id in self.ids:
            self.found[w.id] = ({t.k: t.v for t in w.tags}, [[round(n.lon, 7), round(n.lat, 7)] for n in w.nodes])


def metres(a, b, origin_lat):
    """Planar coordinates in metres of `b` relative to `a`."""
    return ((b[0] - a[0]) * 111320 * math.cos(math.radians(origin_lat)), (b[1] - a[1]) * 110540)


def distance_to_line(point, line):
    best = math.inf
    for a, b in zip(line, line[1:]):
        ax, ay = metres(point, a, point[1])
        bx, by = metres(point, b, point[1])
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = 0 if length == 0 else max(0, min(1, -(ax * dx + ay * dy) / length))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


class NearestRoad(osmium.SimpleHandler):
    """The nearest named road to the middle of each way."""

    def __init__(self, points):
        super().__init__()
        self.points = points
        self.nearest = {way_id: (NEAR_M, None) for way_id in points}

    def way(self, w):
        if w.tags.get("highway") not in ROADS or "name" not in w.tags:
            return
        try:
            line = [(n.lon, n.lat) for n in w.nodes]
        except osmium.InvalidLocationError:
            return
        lons, lats = [p[0] for p in line], [p[1] for p in line]
        for way_id, point in self.points.items():
            if not (min(lons) - 0.001 <= point[0] <= max(lons) + 0.001 and min(lats) - 0.001 <= point[1] <= max(lats) + 0.001):
                continue
            d = distance_to_line(point, line)
            if d < self.nearest[way_id][0]:
                self.nearest[way_id] = (d, w.tags["name"])


def read_as_pbl_until_now(tags):
    """Protected towards the road (left: these ways are drawn in the riding direction) as tilda-geo reads it."""
    separation = tags.get("separation:left", tags.get("separation:both", ""))
    return bool(PROTECTIVE & set(separation.split(";"))) or tags.get("traffic_mode:left") == "parking"


def towards_road(tags):
    """How the way is protected towards the road, as tagged."""
    parts = [f"`{k}={tags[k]}`" for k in ("separation:left", "separation:both", "traffic_mode:left") if k in tags]
    return ", ".join(parts) or "nichts"


def pbl_edit(tags):
    """A protected lane: the kerb is on the footway side, so no traffic mode and no `separation=no` there.
    `separation:both=no` goes too; a `no` towards the road says nothing (parked cars protect the lane)."""
    return ["traffic_mode:right"] + [key for key in ("separation:right", "separation:both") if tags.get(key) == "no"]


def task(way_id, tags, lonlat, name):
    remove = pbl_edit(tags)
    pbl = {
        "id": "pbl",
        "label": "Geschützter Radfahrstreifen auf der Fahrbahn, Bordstein zum Gehweg",
        "description": "Der Gehweg liegt hinter dem Bordstein und braucht kein Tag. Die Fuß-Angabe (und ein `separation=no` "
                       "auf der Gehwegseite) wird entfernt; TILDA liest den Weg weiter als geschützten Radfahrstreifen.",
        "remove": remove,
    }
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": lonlat},
        "properties": {
            "task_id": f"way-{way_id}",
            "title": f"{name}: Radweg mit Gehweg daneben prüfen",
            "description": f"Ein eigener Radweg mit dem Gehweg direkt daneben (`traffic_mode:right=foot`, keine Trennung "
                           f"zum Gehweg). Zur Fahrbahn getaggt: {towards_road(tags)}.\n\n"
                           "TILDA las ihn bisher als geschützten Radfahrstreifen. Ab der nächsten TILDA-Version liest TILDA "
                           "so einen Weg als getrennten Geh- und Radweg im Seitenraum (zwei Linien). Bitte im Luftbild oder "
                           "in Mapillary prüfen: Liegt der Radweg auf der Fahrbahn (Bordstein zum Gehweg) oder im "
                           "Seitenraum direkt neben dem Gehweg?",
            "osm": [f"way/{way_id}"],
            "links": ["https://wiki.openstreetmap.org/wiki/Key:traffic_mode",
                      f"https://www.openstreetmap.org/way/{way_id}"],
            "options": [
                {
                    "id": "segregated",
                    "label": "Radweg im Seitenraum, Gehweg direkt daneben (getrennter Geh- und Radweg)",
                    "description": "Die Angaben stimmen so; TILDA liest den Weg ab der nächsten Version richtig. "
                                   "Kein `segregated` nötig.",
                    "set": {"check_date": LIST_DATE},
                },
                pbl,
            ],
        },
    }


def main(pbf, ids_file, out_dir):
    ids = [int(line) for line in open(ids_file) if line.strip() and not line.startswith("#")]
    header = osmium.io.Reader(pbf, osmium.osm.osm_entity_bits.NOTHING).header()
    extract = (header.get("osmosis_replication_timestamp") or header.get("timestamp") or "?")[:16]
    ways = Ways(set(ids))
    ways.apply_file(pbf, locations=True, idx="flex_mem")
    middles = {way_id: lonlat[len(lonlat) // 2] for way_id, (_, lonlat) in ways.found.items()}
    roads = NearestRoad(middles)
    roads.apply_file(pbf, locations=True, idx="flex_mem")

    features = []
    for way_id in ids:
        if way_id not in ways.found:
            print(f"way/{way_id}: not in the extract (deleted?), skipped", file=sys.stderr)
            continue
        tags, lonlat = ways.found[way_id]
        if tags.get("traffic_mode:right") != "foot":
            print(f"way/{way_id}: no traffic_mode:right=foot any more, skipped", file=sys.stderr)
            continue
        if not read_as_pbl_until_now(tags):
            print(f"way/{way_id}: no protection towards the road any more, skipped", file=sys.stderr)
            continue
        name = tags.get("is_sidepath:of:name") or roads.nearest[way_id][1] or "Radweg"
        features.append(task(way_id, tags, lonlat, name))
    doc = {
        "type": "FeatureCollection",
        "maid_tasks": {
            "version": 1,
            "list_id": "berlin-radweg-gehweg-daneben-2026-12",
            "title": "Berlin: Radwege mit Gehweg daneben prüfen (geschützter Radfahrstreifen oder Seitenraum)",
            "description": "Eigene Radwege mit Pollern oder Parken zur Fahrbahn und dem Gehweg direkt daneben "
                           "(`traffic_mode:right=foot`). TILDA las sie als geschützte Radfahrstreifen, ab der nächsten "
                           f"Version als getrennte Geh- und Radwege. Wege aus den tilda-geo-Daten von Mitte November 2026 "
                           f"(Auszug {extract}, Liste {LIST_DATE}).",
        },
        "features": features,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "berlin-radweg-gehweg-daneben.json", "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(json.dumps({"extract": extract, "tasks": len(features)}))


if __name__ == "__main__":
    main(*sys.argv[1:4])
