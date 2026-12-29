#!/usr/bin/env python3
"""
MAID list: ends of bus lanes open to cycling where the cycle route continues on a separate sidepath, but no way
connects the road centerline with the sidepath (Berlin, December 2026).

A bus lane open to cycling is mapped on the road (`cycleway:<side>=share_busway`), a cycle track next to it as its
own way. Where the bus lane starts or ends and the road before or after it says `cycleway:<side>=separate`, cyclists
change between the road and the sidepath. Without a connecting way a router (and a matcher that walks the graph)
cannot make that change. The task asks the mapper to check the spot and draw the connection (`highway=cycleway`
+ `cycleway=link`) where cyclists really change.

    .venv/bin/python -I osm-cleanup/bus-lane-links-2026-12/scripts/build_maid.py \
      "$PBF_DIR/berlin-latest.osm.pbf" processing/output/aggregated_rvn_final_ren.gpkg \
      osm-cleanup/bus-lane-links-2026-12

Reads tags and geometry from the local Berlin extract (shared PBF cache, skill osm-pbfs), never from a public API, and
the REN+ network with `radverkehrsnetz` and `Bezirksnummer` from Datensatz C (REN file). Writes
`maid/berlin-busspur-verbindung-2026-12.json` and `spots.csv`. The task ids come from the `spots.csv` of the last run
(task_ids.py): run it on the folder of the list, never on an empty one, or a done task shows up as open again.
"""

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import osmium
import pyogrio
from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.ops import transform
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "processing"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import bezirke  # noqa: E402
from task_ids import AmbiguousIds, assign  # noqa: E402

LIST_ID = "berlin-busspur-verbindung-2026-12"
NETWORKS = ("Radvorrangnetz", "Radergänzungsnetz")
ROADS = {
    "primary", "secondary", "tertiary", "trunk", "residential", "unclassified",
    "primary_link", "secondary_link", "tertiary_link", "living_street",
}
PATHS = {"cycleway", "path", "footway", "bridleway", "pedestrian", "track"}
NETWORK_M = 20  # an end belongs to the network when an edge is this close
LINK_SEARCH_M = 40  # a bike way joining the road this close to the end counts as a connection
SIDEPATH_M = 25  # a sidepath must be this close to the end
SUGGEST_SIDEPATH_M = 15  # only suggest a line when the sidepath is this close ...
SUGGEST_ALONG_M = 12  # ... and join it this far before (start) or after (end) the end of the bus lane
MINUTES_PER_TASK = 8

TO_UTM = Transformer.from_crs(4326, 25833, always_xy=True).transform
TO_WGS = Transformer.from_crs(25833, 4326, always_xy=True).transform
BEZIRK = bezirke.names()


class Ways(osmium.SimpleHandler):
    """Roads and paths with tags, node ids and node positions (UTM)."""

    def __init__(self):
        super().__init__()
        self.ways = {}
        self.node_ways = defaultdict(set)
        self.coords = {}

    def way(self, w):
        highway = w.tags.get("highway")
        if highway not in ROADS and highway not in PATHS:
            return
        try:
            points = [(n.lon, n.lat) for n in w.nodes]
        except osmium.InvalidLocationError:
            return
        nodes = [n.ref for n in w.nodes]
        self.ways[w.id] = ({t.k: t.v for t in w.tags}, nodes)
        for node, point in zip(nodes, points):
            self.node_ways[node].add(w.id)
            self.coords[node] = TO_UTM(*point)


def side_state(tags, side):
    for key in (f"cycleway:{side}", "cycleway:both", "cycleway"):
        if key in tags:
            return tags[key]
    return None


def rideable(tags):
    if tags["highway"] == "cycleway":
        return tags.get("bicycle") != "no"
    return tags.get("bicycle") in ("yes", "designated", "permissive")


def is_crossing(tags):
    return tags.get("cycleway") == "crossing" or tags.get("footway") == "crossing"


def right_of(point, a, b):
    """Negative when `point` lies right of the direction a -> b."""
    return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])


def bus_lane_sides(osm):
    """(way id, side, nodes in riding direction) for every road side with a bus lane open to cycling."""
    sides = []
    for way_id, (tags, nodes) in osm.ways.items():
        if tags["highway"] not in ROADS:
            continue
        for side in ("right", "left"):
            if side_state(tags, side) != "share_busway":
                continue
            if side == "left" and tags.get("oneway") == "yes" and tags.get("oneway:bicycle") != "no":
                continue
            order = nodes if side == "right" else nodes[::-1]
            if tags.get("oneway") == "-1":
                order = order[::-1]
            sides.append((way_id, side, order))
    return sides


def continuing_roads(osm, node, way_id, which):
    """Roads of the same name that continue the riding direction at `node`, with their state on the right side."""
    name = osm.ways[way_id][0].get("name")
    result = []
    for other in osm.node_ways[node]:
        if other == way_id:
            continue
        tags, nodes = osm.ways[other]
        if tags["highway"] not in ROADS or node not in (nodes[0], nodes[-1]):
            continue
        if name and tags.get("name") and tags["name"] != name:
            continue
        forward = nodes[0] == node if which == "end" else nodes[-1] == node
        if tags.get("oneway") == "yes" and not forward:
            continue
        result.append((other, side_state(tags, "right" if forward else "left")))
    return result


def find_spots(osm):
    sides = bus_lane_sides(osm)
    starts, ends = defaultdict(list), defaultdict(list)
    for way_id, side, order in sides:
        starts[order[0]].append(way_id)
        ends[order[-1]].append(way_id)

    path_nodes = [
        n for n, ws in osm.node_ways.items()
        if any(osm.ways[w][0]["highway"] in PATHS and rideable(osm.ways[w][0]) and not is_crossing(osm.ways[w][0])
               for w in ws)
    ]
    path_points = [Point(osm.coords[n]) for n in path_nodes]
    path_tree = STRtree(path_points)

    spots = []
    for way_id, side, order in sides:
        for which, node in (("start", order[0]), ("end", order[-1])):
            # the bus lane goes on in another way: no end here
            if which == "start" and any(w != way_id for w in ends[node]):
                continue
            if which == "end" and any(w != way_id for w in starts[node]):
                continue
            continuing = continuing_roads(osm, node, way_id, which)
            if "separate" not in [state for _, state in continuing]:
                continue
            here = Point(osm.coords[node])
            near = [Point(path_points[k]) for k in path_tree.query(here.buffer(SIDEPATH_M))]
            if not near or min(p.distance(here) for p in near) > SIDEPATH_M:
                continue
            k = order.index(node)
            a, b = osm.coords[order[max(k - 1, 0)]], osm.coords[order[min(k + 1, len(order) - 1)]]
            road_nodes = set(order)
            for other, _ in continuing:
                road_nodes.update(osm.ways[other][1])
            joined = False
            for road_node in road_nodes:
                if Point(osm.coords[road_node]).distance(here) > LINK_SEARCH_M:
                    continue
                for other in osm.node_ways[road_node]:
                    tags, nodes = osm.ways[other]
                    if tags["highway"] not in PATHS or not rideable(tags):
                        continue
                    offsets = [right_of(osm.coords[n], a, b) for n in nodes if n not in road_nodes]
                    if offsets and all(v < 0 for v in offsets):
                        joined = True
            if not joined:
                spots.append({"way": way_id, "side": side, "end": which, "node": node, "direction": (a, b)})
    return spots


def street(osm, spot, edge):
    return osm.ways[spot["way"]][0].get("name") or edge["strassenname"] or "Straße"


def place(osm, spot, name):
    """What makes a bus-lane end the same place in the next run (task_ids.py)."""
    (ax, ay), (bx, by) = spot["direction"]
    x, y = osm.coords[spot["node"]]
    return {"node": spot["node"], "side": spot["side"], "x": x, "y": y, "ende": spot["end"], "strasse": name,
            "bearing": math.degrees(math.atan2(bx - ax, by - ay)) % 360}


def read_known(out):
    """The rows of `spots.csv` with their place. A list without its `spots.csv` would get new ids, so that stops."""
    path = out / "spots.csv"
    if not path.exists():
        if (out / "maid" / f"{LIST_ID}.json").exists():
            sys.exit(f"{path} is missing, but the list exists: its task ids would be lost")
        return []
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["x"], row["y"] = TO_UTM(float(row["lon"]), float(row["lat"]))
        row["bearing"] = float(row["richtung"])
    return rows


def build_path_index(osm):
    lines, ids = [], []
    for way_id, (tags, nodes) in osm.ways.items():
        if tags["highway"] in PATHS and rideable(tags) and not is_crossing(tags) and tags.get("cycleway") != "link":
            if len(nodes) >= 2:
                lines.append(LineString([osm.coords[n] for n in nodes]))
                ids.append(way_id)
    return STRtree(lines), lines, ids


def suggest(osm, spot, path_index):
    """A line from the sidepath to the road (start) or from the road to the sidepath (end), or None."""
    tree, lines, ids = path_index
    node = spot["node"]
    here = Point(osm.coords[node])
    a, b = spot["direction"]
    length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    sign = -1 if spot["end"] == "start" else 1
    target = Point(here.x + sign * SUGGEST_ALONG_M * ux, here.y + sign * SUGGEST_ALONG_M * uy)
    candidates = []
    for k in tree.query(here.buffer(SUGGEST_SIDEPATH_M)):
        line = lines[k]
        on_path = line.interpolate(line.project(target))
        if right_of((on_path.x, on_path.y), a, b) >= 0 or line.distance(here) > SUGGEST_SIDEPATH_M:
            continue
        candidates.append((on_path.distance(target), ids[k], on_path))
    if not candidates:
        return None, None
    _, path_id, on_path = min(candidates, key=lambda c: c[0])
    road_roads = [w for w in osm.node_ways[node] if osm.ways[w][0]["highway"] in ROADS]
    if len(road_roads) > 2:  # a junction: where the link goes is not clear
        return None, path_id
    ends = [(on_path.x, on_path.y), (here.x, here.y)]
    if spot["end"] == "end":
        ends.reverse()
    return [[round(v, 7) for v in TO_WGS(*p)] for p in ends], path_id


def task(osm, spot, name, edge, geometry, path_id, task_id):
    tags = osm.ways[spot["way"]][0]
    sign = tags.get(f"cycleway:{spot['side']}:traffic_sign") or tags.get("cycleway:both:traffic_sign") or ""
    path_tags = osm.ways[path_id][0] if path_id else {}
    path_sign = path_tags.get("traffic_sign", "kein `traffic_sign`")
    where = "beginnt" if spot["end"] == "start" else "endet"
    change = (
        "Vor der Busspur fährt der Radverkehr auf dem eigenen Radweg, ab hier auf der Busspur."
        if spot["end"] == "start"
        else "Bis hier fährt der Radverkehr auf der Busspur, danach auf dem eigenen Radweg."
    )
    lonlat = [round(v, 7) for v in TO_WGS(*osm.coords[spot["node"]])]
    description = "\n\n".join([
        f"Hier {where} eine für den Radverkehr freigegebene Busspur (`cycleway:{spot['side']}=share_busway`"
        + (f", `{sign}`" if sign else "") + f", way/{spot['way']}). {change}",
        "In OSM verbindet aber kein Weg die Fahrbahnlinie mit dem Radweg"
        + (f" (way/{path_id}, `traffic_sign`: {path_sign})" if path_id else "")
        + ". Ein Router kann deshalb nicht zwischen Busspur und Radweg wechseln.",
        "**Bitte prüfen** (Mapillary, Luftbild, infra3D): Wo wechseln Radfahrende zwischen Radweg und Busspur? "
        "Meist an einer Bordsteinabsenkung, einer Überleitung mit Markierung oder direkt am Beginn oder Ende der Busspur, "
        "manchmal erst hinter der Kreuzung. **Die Verbindung zeichnest du selbst** an die Stelle, an der sie vor Ort ist; "
        "ein Vorschlag der Liste ist nur ein grober Anfang.",
        "**So taggen:**\n"
        "- die Verbindung als eigener kurzer Weg: [copyable \"highway=cycleway\"] und [copyable \"cycleway=link\"], "
        "in Fahrtrichtung gezeichnet mit [copyable \"oneway=yes\"];\n"
        "- ein Ende auf einem Knoten der Fahrbahnlinie, das andere auf einem Knoten des Radwegs (beide verbinden);\n"
        "- wo die Verbindung den Bordstein quert, einen Knoten mit [copyable \"barrier=kerb\"] und "
        "`kerb=lowered` (abgesenkt), `kerb=flush` (ebenerdig) oder `kerb=raised` (hoch).",
        "Gibt es vor Ort keinen Wechsel (der Radweg geht weiter, der Bordstein ist hoch, kein Übergang), dann "
        "nichts zeichnen und „Kein Übergang vor Ort“ wählen. Ist der Radweg kein Radweg mehr, bitte seine Tags "
        "korrigieren und „Kein Übergang vor Ort“ wählen.",
    ])
    options = []
    if geometry:
        options.append({
            "id": "link-anlegen",
            "label": "Verbindung anlegen (Vorschlag anpassen)",
            "description": "Legt eine Linie mit `highway=cycleway`, `cycleway=link`, `oneway=yes` an. Sie ist nur "
                           "ein Vorschlag und nicht verbunden: Verschiebe ihre Enden an die richtige Stelle und "
                           "verbinde sie mit der Fahrbahnlinie und dem Radweg. Den Bordstein-Knoten setzt du selbst.",
            "action": "create",
            "geometry": {"type": "LineString", "coordinates": geometry},
            "set": {"highway": "cycleway", "cycleway": "link", "oneway": "yes"},
        })
    options += [
        {
            "id": "selbst-gezeichnet",
            "label": "Verbindung selbst gezeichnet",
            "description": "Du hast die Verbindung ohne Vorschlag gezeichnet und mit Fahrbahn und Radweg verbunden.",
            "action": "none",
        },
        {
            "id": "kein-uebergang",
            "label": "Kein Übergang vor Ort",
            "description": "Radfahrende wechseln hier nicht zwischen Radweg und Busspur; nichts gezeichnet.",
            "action": "none",
        },
    ]
    osm_ids = [f"way/{spot['way']}"] + ([f"way/{path_id}"] if path_id else [])
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": geometry} if geometry else
        {"type": "Point", "coordinates": lonlat},
        "properties": {
            "task_id": task_id,
            "title": f"{name}: Verbindung am {'Beginn' if spot['end'] == 'start' else 'Ende'} der Busspur fehlt",
            "description": description,
            "osm": osm_ids,
            "links": [
                "https://wiki.openstreetmap.org/wiki/DE:Tag:cycleway%3Dlink",
                f"https://www.openstreetmap.org/node/{spot['node']}",
            ],
            "options": options,
            "radverkehrsnetz": edge["radverkehrsnetz"],
            "bezirk": BEZIRK.get(edge["Bezirksnummer"], ""),
            "ende": spot["end"],
            "vorschlag": bool(geometry),
        },
    }


def main(pbf, network_file, out_dir):
    header = osmium.io.Reader(pbf, osmium.osm.osm_entity_bits.NOTHING).header()
    extract = (header.get("osmosis_replication_timestamp") or header.get("timestamp") or "?")[:16]
    network = pyogrio.read_dataframe(
        network_file, columns=["element_nr", "ri", "radverkehrsnetz", "Bezirksnummer", "strassenname"],
        where="ri = 0",
    ).to_crs(25833)
    edges = network.to_dict("records")
    edge_tree = STRtree([e["geometry"] for e in edges])

    osm = Ways()
    osm.apply_file(pbf, locations=True, idx="flex_mem")
    path_index = build_path_index(osm)

    out = Path(out_dir)
    known = read_known(out)
    listed, skipped = [], Counter()
    for spot in find_spots(osm):
        here = Point(osm.coords[spot["node"]])
        near = [k for k in edge_tree.query(here.buffer(NETWORK_M)) if edges[k]["geometry"].distance(here) <= NETWORK_M]
        if not near:
            continue
        edge = edges[min(near, key=lambda k: edges[k]["geometry"].distance(here))]
        if edge["radverkehrsnetz"] not in NETWORKS:
            skipped[edge["radverkehrsnetz"]] += 1
            continue
        name = street(osm, spot, edge)
        listed.append((spot, edge, name, place(osm, spot, name)))
    try:
        ids, notes = assign([item[3] for item in listed], known)
    except AmbiguousIds as error:
        sys.exit(f"Task ids are ambiguous, nothing written: {error}")

    features, rows = [], []
    for (spot, edge, name, here), task_id in zip(listed, ids):
        geometry, path_id = suggest(osm, spot, path_index)
        feature = task(osm, spot, name, edge, geometry, path_id, task_id)
        features.append(feature)
        props = feature["properties"]
        rows.append({
            "task_id": props["task_id"], "element_nr": edge["element_nr"], "radverkehrsnetz": edge["radverkehrsnetz"],
            "bezirk": props["bezirk"], "strasse": name, "ende": spot["end"],
            "bus_way": spot["way"], "radweg_way": path_id or "", "vorschlag": props["vorschlag"],
            **dict(zip(("lon", "lat"), (round(v, 7) for v in TO_WGS(here["x"], here["y"])))),
            "richtung": round(here["bearing"]), "in_liste": True,
        })
    # places that left the list keep their row, so their id is never used again
    columns = list(rows[0])
    gone = [{**{c: row[c] for c in columns}, "in_liste": False} for row in known if row["task_id"] not in set(ids)]

    order = {n: i for i, n in enumerate(NETWORKS)}
    features.sort(key=lambda f: (order[f["properties"]["radverkehrsnetz"]], f["properties"]["bezirk"],
                                 f["properties"]["title"], f["properties"]["task_id"]))

    def row_key(row):
        return order[row["radverkehrsnetz"]], row["bezirk"], row["strasse"], row["task_id"]

    doc = {
        "type": "FeatureCollection",
        "maid_tasks": {
            "version": 1,
            "list_id": LIST_ID,
            "title": "Berlin: Verbindung zwischen Busspur und Radweg ergänzen",
            "description": "Stellen im Radvorrang- und Radergänzungsnetz, an denen eine für den Radverkehr "
                           "freigegebene Busspur beginnt oder endet und der Radverkehr davor oder danach auf einem "
                           "eigenen Radweg fährt, aber kein Weg die Fahrbahn mit dem Radweg verbindet. Bitte prüfen, "
                           "wo Radfahrende wechseln, und die Verbindung als `highway=cycleway` + `cycleway=link` "
                           f"selbst zeichnen. OSM-Auszug {extract}, Liste {date.today().isoformat()}.",
        },
        "features": features,
    }
    (out / "maid").mkdir(parents=True, exist_ok=True)
    with open(out / "maid" / f"{LIST_ID}.json", "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    with open(out / "spots.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(sorted(rows + gone, key=row_key))
    print(json.dumps({
        "extract": extract,
        "tasks": len(features),
        "new_ids": sorted(set(ids) - {row["task_id"] for row in known}),
        "left_the_list": sorted({row["task_id"] for row in known if row["in_liste"] == "True"} - set(ids)),
        "check": notes,
        "by_network": Counter(r["radverkehrsnetz"] for r in rows),
        "with_suggestion": sum(r["vorschlag"] for r in rows),
        "by_end": Counter(r["ende"] for r in rows),
        "skipped_outside": skipped,
        "hours": round(len(features) * MINUTES_PER_TASK / 60, 1),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:4])
