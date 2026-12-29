"""Find the carriageways of dual carriageways in Berlin (December 2026).

Usage (from the project root):
  .venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/detect.py <berlin.osm.pbf> <ren_netz.gpkg> <output dir>

Writes `<output dir>/ways.csv` (one row per one-way road with all measures and its class) and
`<output dir>/ways.pkl` (the same rows plus geometry, for `build_maid.py`). See the README for the rules.

A carriageway of a dual carriageway is a one-way road with the carriageway of the other direction next to it, on its
left (right-hand traffic), parallel and against it, a few to about 50 m away, with no other parallel road between them.
Points every SAMPLE_STEP m along each one-way road look for such a partner. A way is "paired" when PAIR_SHARE of its
points find one.

A road that splits only for a short stretch counts as well (`splits`): around an island in the middle, or like a river
delta where it meets another road.
"""

import csv
import math
import pickle
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmium
import shapely
from pyproj import Transformer
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

CLEANUP = Path(__file__).resolve().parents[2]
RVN_IDS = CLEANUP / "oneway-2026-11" / "rvn_way_ids.txt"
FALSE_POSITIVES = CLEANUP / "dual-carriageway-2026-12" / "false_positives.csv"

SAMPLE_STEP = 10.0  # m between points along a way
MAX_DIST = 60.0  # m from a point to the partner line
MIN_DIST = 2.0  # m: closer is the same line drawn twice
MAX_ANGLE = 30.0  # degrees between the way and the reversed partner
PAIR_SHARE = 0.5  # share of the points that must find a partner
NEAR_DIST = 7.0  # m: closer pairs are often only lines on the road (see README)
FAR_DIST = 45.0  # m: farther pairs are often two one-way streets with houses between
SHORT = 60.0  # m: a short piece between two tagged ways (a junction piece)
RING_MAX = 400.0  # m along a chain of the same street to its own partner: a ring around a square
RING_ROW = 800.0  # m: all one-way ways of the street around a square together
RING_SIDE = 30.0  # m: the closing side of a ring at least
RING_MAX_TURN = 120.0  # degrees per step along such a chain
LOOP_MAX = 400.0  # m around a loop of one-way ways of one street (both sides of an island together)
LOOP_WAYS = 9  # ways in such a loop at most
ISLAND_WIDTH = 12.0  # m between the two sides of an island, mean
ROUND = 0.8  # 4πA/P² of a loop: a circle has 1, a square 0.785; rounder is a roundabout or a turning circle
SQUARE = 0.5  # the same for a loop wider than ISLAND_WIDTH: rounder is a street around a square
DELTA_MAX = 100.0  # m of each branch of a delta
DELTA_DETOUR = 1.3  # length of a branch over its straight line: more is a street around a square
DELTA_ANGLE = 100.0  # degrees between the branches of a delta at most
TRAM_DIST = 6.0  # m from the middle between the carriageways to a tram track

# roads with carriageways for motor traffic; motorway is left out: it implies dual_carriageway=yes
MAIN = {"trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "road"}
LINKS = {"motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}
YES = {"yes", "1", "true"}

to_utm = Transformer.from_crs("EPSG:4326", "EPSG:25833", always_xy=True).transform


def direction(tags):
    """+1 one-way with the line, -1 against it, 0 two-way."""
    oneway = tags.get("oneway")
    if oneway in YES:
        return 1
    if oneway in ("-1", "reverse"):
        return -1
    return 0


def is_bus_only(tags):
    """A road (or busway) that only buses or other public service vehicles may use."""
    if tags.get("highway") == "busway":
        return True
    closed = any(tags.get(k) == "no" for k in ("access", "vehicle", "motor_vehicle"))
    return closed and any(tags.get(k) in ("yes", "designated") for k in ("bus", "psv"))


def street_key(tags):
    """What makes two ways the same street: the name, else the ref, else nothing."""
    return (tags.get("name") or tags.get("ref") or "").strip().lower()


class Reader(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.ways = []
        self.trams = []

    def way(self, w):
        tags = {t.k: t.v for t in w.tags}
        if tags.get("railway") == "tram":
            try:
                self.trams.append(LineString([to_utm(n.lon, n.lat) for n in w.nodes]))
            except (osmium.InvalidLocationError, ValueError):
                pass
            return
        hw = tags.get("highway")
        if hw not in MAIN and hw not in LINKS and hw != "busway" and hw != "motorway":
            return
        if tags.get("area") == "yes":
            return
        try:
            lonlat = [(n.lon, n.lat) for n in w.nodes]
        except osmium.InvalidLocationError:
            return
        if len(lonlat) < 2:
            return
        geom = LineString([to_utm(lon, lat) for lon, lat in lonlat])
        if geom.length == 0:
            return
        self.ways.append({
            "id": w.id, "tags": tags, "nodes": [n.ref for n in w.nodes], "lonlat": lonlat, "geom": geom,
            "dir": direction(tags),
        })


def kind(way):
    """`candidate` (could be a carriageway), or why not."""
    tags = way["tags"]
    hw = tags["highway"]
    if hw == "motorway":
        return "motorway"
    if is_bus_only(tags):
        return "bus"
    if hw in LINKS:
        return "link"
    if tags.get("junction") in ("roundabout", "circular"):
        return "roundabout"
    if way["dir"] == 0:
        return "two_way"
    return "candidate"


def tangents(geom, dists, sign):
    """Unit travel direction of `geom` at the distances `dists` along it."""
    a = shapely.line_interpolate_point(geom, np.maximum(dists - 2.0, 0))
    b = shapely.line_interpolate_point(geom, np.minimum(dists + 2.0, geom.length))
    d = shapely.get_coordinates(b) - shapely.get_coordinates(a)
    n = np.linalg.norm(d, axis=1, keepdims=True)
    n[n == 0] = 1
    return d / n * sign


def find_partners(cands, others):
    """Per candidate: the partner found at each sample point (way index, distance, midpoint) or None.

    At each point the nearest parallel road on the left counts (one-way or not, `others` are the two-way roads). It is
    the partner only when it is a one-way road against the candidate. So a side road (Nebenfahrbahn) next to a dual
    carriageway does not pair with the far carriageway: the near carriageway lies between them."""
    roads = cands + others
    geoms = [r["geom"] for r in roads]
    dirs = np.array([r["dir"] if k < len(cands) else 1 for k, r in enumerate(roads)])
    tree = STRtree(geoms)
    cos_max = math.cos(math.radians(MAX_ANGLE))
    results = []
    for i, c in enumerate(cands):
        length = c["geom"].length
        if length <= SAMPLE_STEP:
            dists = np.array([length / 2])
        else:
            dists = np.arange(SAMPLE_STEP / 2, length, SAMPLE_STEP)
        pts = shapely.line_interpolate_point(c["geom"], dists)
        own = tangents(c["geom"], dists, c["dir"])
        pidx, widx = tree.query(pts, predicate="dwithin", distance=MAX_DIST)
        best = [None] * len(dists)
        keep = widx != i
        pidx, widx = pidx[keep], widx[keep]
        if len(pidx):
            lines = np.array(geoms, dtype=object)[widx]
            loc = shapely.line_locate_point(lines, pts[pidx])
            near = shapely.line_interpolate_point(lines, loc)
            dist = shapely.distance(pts[pidx], near)
            # direction of the other road at the nearest point
            a = shapely.line_interpolate_point(lines, np.maximum(loc - 2.0, 0))
            b = shapely.line_interpolate_point(lines, np.minimum(loc + 2.0, shapely.length(lines)))
            pd = shapely.get_coordinates(b) - shapely.get_coordinates(a)
            pn = np.linalg.norm(pd, axis=1)
            pn[pn == 0] = 1
            pd = pd / pn[:, None] * dirs[widx][:, None]
            od = own[pidx]
            dot = (od * pd).sum(axis=1)
            off = shapely.get_coordinates(near) - shapely.get_coordinates(pts[pidx])
            # the other road must lie beside the point, on the left: its offset across the way (> 0: left) is at
            # least MIN_DIST and larger than the offset along the way (a way that continues this one lies ahead)
            across = od[:, 0] * off[:, 1] - od[:, 1] * off[:, 0]
            along = (od * off).sum(axis=1)
            parallel = (np.abs(dot) > cos_max) & (across >= MIN_DIST) & (np.abs(along) < across)
            mid = (shapely.get_coordinates(near) + shapely.get_coordinates(pts[pidx])) / 2
            nearest = {}
            for k in np.nonzero(parallel)[0]:
                p = pidx[k]
                if p not in nearest or dist[k] < dist[nearest[p]]:
                    nearest[p] = k
            for p, k in nearest.items():
                w = widx[k]
                if w < len(cands) and dot[k] < -cos_max:
                    best[p] = (int(w), float(dist[k]), (float(mid[k][0]), float(mid[k][1])))
        results.append(best)
    return results


def link_chains(cands):
    """Per candidate: (ways before, ways after) on the same street in the direction of travel (indices).

    A way is before when its travel end is this way's travel start, after when its travel start is this way's travel
    end, and both carry the same street key."""
    starts, ends = defaultdict(list), defaultdict(list)
    for i, c in enumerate(cands):
        first, last = (c["nodes"][0], c["nodes"][-1]) if c["dir"] > 0 else (c["nodes"][-1], c["nodes"][0])
        c["start"], c["end"] = first, last
        starts[first].append(i)
        ends[last].append(i)
    out = []
    for i, c in enumerate(cands):
        key = street_key(c["tags"])
        before = [j for j in ends[c["start"]] if j != i and street_key(cands[j]["tags"]) == key]
        after = [j for j in starts[c["end"]] if j != i and street_key(cands[j]["tags"]) == key]
        out.append((before, after))
    return out


def bearing(c, at_end):
    """Travel bearing (radians) of way `c` at its travel end (`at_end`) or travel start."""
    xy = list(c["geom"].coords)
    if c["dir"] < 0:
        xy.reverse()
    a, b = (xy[-2], xy[-1]) if at_end else (xy[0], xy[1])
    return math.atan2(b[1] - a[1], b[0] - a[0])


def connected_length(cands, chains):
    """Per candidate: length of all one-way ways of its street that are connected to it."""
    row_length = {}
    for i in range(len(cands)):
        if i in row_length:
            continue
        seen, todo = {i}, [i]
        while todo:
            j = todo.pop()
            for k in chains[j][0] + chains[j][1]:
                if k not in seen:
                    seen.add(k)
                    todo.append(k)
        total = sum(cands[j]["geom"].length for j in seen)
        for j in seen:
            row_length[j] = total
    return row_length


def rings(cands, chains, partners):
    """Ways of a street that runs as one row of one-way ways around a square or garden (a ring or a U).

    From each way the chain is followed along its main continuation (the way of the same street with the smallest
    turn; a U-turn through the median turns more than the carriageway that goes on), as long as no step turns more
    than RING_MAX_TURN degrees (where a dual carriageway ends, its other carriageway starts at the same node, turned
    by about 180°). When the chain reaches the way's own partner within RING_MAX m, the way, the chain and the partner
    form a ring, but only when the ways between them without a partner of their own (the side that closes the ring)
    are at least RING_SIDE m long (the piece that joins the ends of a dual carriageway is about as short as its median
    is wide), and only when all one-way ways of that street connected to the way are RING_ROW m long or less
    together: a dual carriageway whose ends are joined by a piece of the same name is much longer."""
    row_length = connected_length(cands, chains)
    out = set()
    for i, c in enumerate(cands):
        own = {p[0] for p in partners[i] if p is not None}
        if not own or row_length[i] > RING_ROW:
            continue
        path, j, length = [], i, 0.0
        while length <= RING_MAX and len(path) < 30:
            after = chains[j][1]
            if not after:
                break
            here = bearing(cands[j], True)
            turns = {k: abs((bearing(cands[k], False) - here + math.pi) % (2 * math.pi) - math.pi) for k in after}
            j = min(turns, key=turns.get)
            if turns[j] > math.radians(RING_MAX_TURN) or j == i or j in path:
                break
            if j in own:
                # the side that closes the ring: the ways of the chain without a partner of their own
                closing = sum(cands[q]["geom"].length for q in path
                              if sum(p is not None for p in partners[q]) < PAIR_SHARE * len(partners[q]))
                if closing >= RING_SIDE:
                    out.update(path + [i, j])
                break
            path.append(j)
            length += cands[j]["geom"].length
    return out


def splits(cands, two_way, roads):
    """(split per candidate index: "island" or "delta", indices of the ways on round loops).

    Island: one-way ways of one street form a loop that leaves a node and comes back to it, its two sides less than
    ISLAND_WIDTH m apart. A round loop is a roundabout or turning circle without its tag, a wide and compact one a
    street around a square, one with a single exit a loop around a car park or at a dead end; they are no split. More
    than two ways without a name are the inside of a junction of two dual carriageways.
    Delta: a two-way road splits into a one-way branch that leaves and one that arrives, both of the same street, and
    both meet the same other road (at different nodes) after at most DELTA_MAX m, without a detour."""
    outs, ins, streets_at, two_way_at, pos = defaultdict(list), defaultdict(list), defaultdict(set), set(), {}
    ways_at = defaultdict(set)
    keys = [street_key(c["tags"]) for c in cands]
    for i, c in enumerate(cands):
        outs[c["start"]].append(i)
        ins[c["end"]].append(i)
    for w in roads:
        key = street_key(w["tags"]) or f"way/{w['id']}"
        for n, xy in zip(w["nodes"], w["geom"].coords):
            streets_at[n].add(key)
            ways_at[n].add(w["id"])
            pos[n] = xy
    for w in two_way:
        two_way_at.update(w["nodes"])

    def branches(node, key, limit, max_ways, forward=True, home=False):
        """Chains of one-way ways of street `key` from `node` with or against the travel direction: (end, ways,
        length). With `home`, only chains that can still come back to `node` within the limit."""
        links, far = (outs, "end") if forward else (ins, "start")
        todo = [(node, [], 0.0)]
        while todo:
            at, path, length = todo.pop()
            for j in links[at]:
                total = length + cands[j]["geom"].length
                end = cands[j][far]
                if keys[j] != key or j in path or total + (math.dist(pos[end], pos[node]) if home else 0) > limit:
                    continue
                yield end, path + [j], total
                if end != node and len(path) + 1 < max_ways:
                    todo.append((end, path + [j], total))

    split, loops = {}, set()
    row = connected_length(cands, link_chains(cands))
    for i, c in enumerate(cands):
        if not any(keys[j] == keys[i] for j in ins[c["start"]]):
            continue
        for end, path, length in branches(c["start"], keys[i], LOOP_MAX, LOOP_WAYS, home=True):
            if end != c["start"] or path[0] != i:
                continue
            area = sum(f.area for f in polygonize(unary_union([cands[j]["geom"] for j in path])))
            width, roundness = 2 * area / length, 4 * math.pi * area / length ** 2
            ids = {cands[j]["id"] for j in path}
            exits = {n for j in path for n in cands[j]["nodes"] if ways_at[n] - ids}
            if roundness >= ROUND or len(exits) < 2 or (width >= ISLAND_WIDTH and roundness >= SQUARE and row[i] <= RING_ROW):
                loops.update(path)
            elif area and width < ISLAND_WIDTH and (keys[i] or len(path) <= 2):
                split.update(dict.fromkeys(path, "island"))

    def straight(node, end, length):
        return length <= DELTA_DETOUR * math.dist(pos[node], pos[end])

    for node in two_way_at & set(outs) & set(ins):
        for key in {keys[i] for i in outs[node]}:
            leaving = [b for b in branches(node, key, DELTA_MAX, 5) if straight(node, b[0], b[2])]
            arriving = [b for b in branches(node, key, DELTA_MAX, 5, forward=False) if straight(node, b[0], b[2])]
            for end_a, path_a, _ in leaving:
                for end_b, path_b, _ in arriving:
                    if end_a == end_b or not (streets_at[end_a] & streets_at[end_b]) - {key} - streets_at[node]:
                        continue
                    a, b = (np.subtract(pos[e], pos[node]) for e in (end_a, end_b))
                    if a @ b > math.cos(math.radians(DELTA_ANGLE)) * np.linalg.norm(a) * np.linalg.norm(b):
                        for j in path_a + path_b:
                            split.setdefault(j, "delta")
    return {i: v for i, v in split.items() if i not in loops}, loops


def end_pieces(cands, chains, rows, two_way):
    """Short ways without a partner between the end of a paired carriageway and another road (indices): one branch
    where a dual carriageway ends like a delta."""
    streets_at = defaultdict(set)
    for w in cands + two_way:
        for n in w["nodes"]:
            streets_at[n].add(street_key(w["tags"]) or f"way/{w['id']}")

    def carriageway(j):
        return rows[j]["share"] >= PAIR_SHARE and rows[j]["class"] in ("A", "B")

    out = set()
    for i, row in enumerate(rows):
        if row["class"] or row["ring"] or not row["street"] or row["length_m"] > SHORT or row["share"] >= PAIR_SHARE:
            continue
        before, after = (any(carriageway(j) for j in side) for side in chains[i])
        if before != after and streets_at[cands[i]["end" if before else "start"]] - {row["street"]}:
            out.add(i)
    return out


def classify(row):
    """Confidence class of a way from its measures (its own dual_carriageway tag is not read).

    A: paired with a partner of the same street, at a plausible distance, and a tagged way next to it (partner or
       before/after on the same street).
    B: paired with a partner of the same street at a plausible distance, nothing tagged next to it.
       Also A: a short piece between two tagged ways of the same street (junction piece): where the street goes on
       through a junction, the tag goes on as well.
    C: one of
       - paired at a plausible distance, but both carriageways have no name or ref;
       - paired with the same street, but very close (< NEAR_DIST, only if the way is longer than SHORT) or far (FAR_DIST to FAR_DIST + 10 m).
    "": not a dual carriageway.
    """
    paired = row["share"] >= PAIR_SHARE
    dist = row["dist_median"]
    context = row["partner_tagged"] or row["tagged_before"] or row["tagged_after"]
    if paired and row["same_street"] and NEAR_DIST <= dist <= FAR_DIST:
        return "A" if context else "B"
    if row["length_m"] <= SHORT and row["tagged_before"] and row["tagged_after"]:
        return "A"
    if paired and row["street"] == "" and row["partner_street"] == "" and NEAR_DIST <= dist <= FAR_DIST:
        return "C"
    if paired and row["same_street"] and (FAR_DIST < dist <= FAR_DIST + 10
                                          or (dist < NEAR_DIST and row["length_m"] > SHORT)):
        return "C"
    return ""


def reason(row):
    """Short German text: why the way is in the list."""
    parts = []
    if row.get("split"):
        parts.append({"island": "die Straße teilt sich um eine Mittelinsel",
                      "delta": "die Straße teilt sich vor einer anderen Straße auf wie ein Flussdelta"}[row["split"]])
    if row.get("end_piece"):
        parts.append("kurzes Endstück einer getrennten Fahrbahn vor einer anderen Straße")
    if row["share"] >= PAIR_SHARE:
        partner = row["partner_street"] or "ohne Namen"
        parts.append(f"Gegenfahrbahn ({partner}) auf {round(row['share'] * 100)} % der Länge links daneben, "
                     f"im Mittel {round(row['dist_median'])} m entfernt")
    if row.get("tram_share", 0) >= 0.5:
        parts.append("dazwischen liegen Straßenbahngleise")
    if row["share"] >= PAIR_SHARE and row["dist_median"] < NEAR_DIST and not row.get("split"):
        parts.append("die Fahrbahnen liegen sehr nah beieinander: vielleicht nur Markierung statt Mittelstreifen")
    if row["share"] >= PAIR_SHARE and row["dist_median"] > FAR_DIST:
        parts.append("die Fahrbahnen liegen weit auseinander: vielleicht zwei getrennte Straßen")
    if row["partner_tagged"]:
        parts.append("die Gegenfahrbahn hat schon `dual_carriageway=yes`")
    if row.get("junction_piece"):
        parts.append("kurzes Stück in einer Kreuzung zwischen zwei Abschnitten derselben getrennten Fahrbahn")
    if row["tagged_before"] and row["tagged_after"]:
        parts.append("die Wege davor und danach haben schon `dual_carriageway=yes`")
    elif row["tagged_before"] or row["tagged_after"]:
        parts.append("der Weg " + ("davor" if row["tagged_before"] else "danach")
                     + " hat schon `dual_carriageway=yes`")
    return "; ".join(parts)


def networks(cands, ren_path):
    rvn = {int(line) for line in open(RVN_IDS) if line.strip() and not line.startswith("#")}
    ren = list(gpd.read_file(ren_path).to_crs(25833).geometry.buffer(25))
    tree = STRtree(ren)
    for c in cands:
        if c["id"] in rvn:
            c["net"] = "rvn"
            continue
        hits = tree.query(c["geom"])
        inside = c["geom"].intersection(shapely.union_all([ren[i] for i in hits])).length if len(hits) else 0
        c["net"] = "ren" if inside / c["geom"].length >= 0.7 else "rest"


def main(pbf, ren_path, out_dir):
    reader = Reader()
    header = osmium.io.Reader(pbf, osmium.osm.osm_entity_bits.NOTHING).header()
    extract = (header.get("osmosis_replication_timestamp") or header.get("timestamp") or "?")[:16]
    reader.apply_file(pbf, locations=True, idx="flex_mem")
    kinds = Counter()
    cands, two_way = [], []
    for w in reader.ways:
        k = kind(w)
        kinds[(k, w["tags"].get("dual_carriageway", ""))] += 1
        if k == "candidate":
            cands.append(w)
        elif k == "two_way":
            two_way.append(w)
    print(f"{len(cands)} one-way roads", file=sys.stderr)
    partners = find_partners(cands, two_way)
    is_tagged = [c["tags"].get("dual_carriageway") == "yes" for c in cands]
    chains = link_chains(cands)
    split, loops = splits(cands, two_way, reader.ways)
    ring = rings(cands, chains, partners) | loops
    tagged_others = [w for w in reader.ways if kind(w) != "candidate" and w["tags"].get("dual_carriageway") == "yes"]
    networks(cands + tagged_others, ren_path)
    false_positives = set()
    if FALSE_POSITIVES.exists():
        with open(FALSE_POSITIVES, encoding="utf-8") as f:
            false_positives = {int(r["way"]) for r in csv.DictReader(f)}

    tram_tree = STRtree(reader.trams)
    rows = []
    for i, c in enumerate(cands):
        found = [p for p in partners[i] if p is not None]
        share = len(found) / len(partners[i])
        top = Counter(p[0] for p in found).most_common()
        partner_keys = Counter(street_key(cands[w]["tags"]) for w, _, _ in found)
        key = street_key(c["tags"])
        row = {
            "way": c["id"],
            "highway": c["tags"]["highway"],
            "street": key,
            "dual_carriageway": c["tags"].get("dual_carriageway", ""),
            "lanes": c["tags"].get("lanes", ""),
            "length_m": round(c["geom"].length, 1),
            "share": round(share, 3),
            "dist_median": round(statistics.median(d for _, d, _ in found), 1) if found else 0.0,
            "partner_ways": " ".join(str(cands[w]["id"]) for w, _ in top[:3]),
            "partner_street": partner_keys.most_common(1)[0][0] if found else "",
            "same_street": bool(found) and key != "" and partner_keys.most_common(1)[0][0] == key,
            "partner_tagged": any(is_tagged[w] for w, _ in top[:3]),
            "tagged_before": any(is_tagged[j] for j in chains[i][0]),
            "tagged_after": any(is_tagged[j] for j in chains[i][1]),
            "ring": i in ring,
            "junction_piece": False,
            "split": split.get(i, ""),
            "end_piece": False,
            "net": c["net"],
            "false_positive": c["id"] in false_positives,
        }
        if found:
            mids = shapely.points([m for _, _, m in found])
            row["tram_share"] = round(len(set(tram_tree.query(mids, predicate="dwithin", distance=TRAM_DIST)[0]))
                                      / len(found), 3)
        else:
            row["tram_share"] = 0.0
        row["class"] = "" if row["ring"] else classify(row)
        rows.append(row)

    # junction pieces between ways of a dual carriageway that are not tagged yet: a short way of the same street
    # between a found (A, B) or tagged way before and one after takes their class
    def found(j):
        return is_tagged[j] or rows[j]["class"] in ("A", "B")

    for i, row in enumerate(rows):
        before, after = chains[i]
        if row["class"] or row["ring"] or row["length_m"] > SHORT:
            continue
        if any(found(j) for j in before) and any(found(j) for j in after):
            near = [j for j in before + after if found(j)]
            row["class"] = "A" if any(is_tagged[j] or rows[j]["class"] == "A" for j in near) else "B"
            row["junction_piece"] = True
    for row in rows:
        if row["split"] and not row["ring"] and row["class"] in ("", "C"):
            row["class"] = "B"
    for i in end_pieces(cands, chains, rows, two_way):
        rows[i]["end_piece"] = True
        rows[i]["class"] = "C"
    for i, row in enumerate(rows):
        if row["length_m"] <= SHORT and row["tagged_before"] and row["tagged_after"] and row["share"] < PAIR_SHARE:
            row["junction_piece"] = True
        row["reason"] = reason(row) if row["class"] else ""

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "ways.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    extra = {c["id"]: {"lonlat": c["lonlat"], "start": c["start"], "end": c["end"], "name": c["tags"].get("name", ""),
                       "ref": c["tags"].get("ref", "")} for c in cands}
    # ways with dual_carriageway=yes that are no one-way carriageway: two-way roads, links, roundabouts, motorways
    others = [{"way": w["id"], "kind": kind(w), "tags": w["tags"], "lonlat": w["lonlat"], "net": w["net"],
               "length_m": round(w["geom"].length, 1), "false_positive": w["id"] in false_positives}
              for w in tagged_others]
    with open(out / "ways.pkl", "wb") as f:
        pickle.dump({"extract": extract, "rows": rows, "ways": extra, "tagged_others": others,
                     "kinds": {f"{k}|{v}": n for (k, v), n in kinds.items()}}, f)
    print(f"extract {extract}: {len(rows)} rows, classes {Counter(r['class'] for r in rows)}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
