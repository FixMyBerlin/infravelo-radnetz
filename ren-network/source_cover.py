#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
source_cover.py  (part of step 1, used by merge_networks.py)
--------------------------------------------------------------------
Measures along each edge which source lines lie on it, by geometry only (the element_nr plays no part), cuts edges
where the class of the Radverkehrsnetz changes, and checks the result. The customer network decides: the class of an
edge (Radvorrangnetz or Radergänzungsnetz) that came with the Radverkehrsnetz is that of the WFS lines on it, metre by
metre. An edge of another source keeps no class even where a WFS line lies over it (a tunnel under the street of the
Radverkehrsnetz, a crossing street at a junction): the line has its own edge, and source_report lists a line without
one. Radschnellverbindungen lie on
top of it: an edge carries `radschnellverbindungen` in `netz_quellen` only where a Radschnellverbindung line lies.

Measuring (sample_states): every SAMPLE_STEP_M along the edge, the source lines within COVER_TOL_M that run parallel
(angle at most COVER_MAX_ANGLE_DEG, so crossing streets at junctions do not count) are looked up; of those, all within
NEAREST_SLACK_M of the nearest count. An edge that came with the Radverkehrsnetz (in netz_quellen) also takes the class
of a line within OFFSET_TOL_M where none lies within COVER_TOL_M: its geometry is then not that of the Radverkehrsnetz
(a decision „Zusammenlegen“ of the app kept another line); such samples count as `versatz` in the report. Runs of equal
class shorter than MIN_RUN_M are noise at junctions and go to their neighbours, and so does a stretch of another class
at an end of the edge (shorter than END_ALLOWANCE_M) whose WFS line is not mostly on the edge: the edge runs along the
crossing street for some metres before it turns.

Cutting (split_at_source_changes, before the numbering in auto_nodes.py): an edge whose class runs differ is cut
between them, at the end of a source line there when one lies within SPLIT_SNAP_M (the WFS cuts its lines exactly where
the class changes). The cut points have no official node; auto_nodes makes a node proposal there, because the pieces
differ in their class and are never joined again. The pieces are numbered as the edge would be without the cut
(auto_nodes.PRESPLIT_COLUMN): all new where a node splits it anyway, else the longest piece keeps the number. Only the
class is set here; the Radschnellverbindung follows after the numbering.

Setting (set_source_attributes, after all merges of step 1): each edge gets the class of its longest run and
`radschnellverbindungen` in netz_quellen when a Radschnellverbindung line lies on at least RSV_MIN_SHARE of it (within
RSV_KEEP_TOL_M for an edge with the Radverkehrsnetz or one that came with a Radschnellverbindung, else within
COVER_TOL_M): the Radschnellverbindungen are matched on top of the Radverkehrsnetz. They do not cut edges: they are
often drawn beside the street (5 to 12 m, on the Y-Trasse up to 23 m for some metres).

Checking (source_report, at the end of step 1): rows for edges with the Radverkehrsnetz whose class differs from the WFS lines on them over more
than MIN_RUN_M (apart from the ends that step 1 lays onto their node, up to END_ALLOWANCE_M), edges whose
Radschnellverbindung does not fit, edges whose class holds only through OFFSET_TOL_M, and WFS lines that no edge of
their class covers over more than MIN_RUN_M. Empty when the network maps the Radverkehrsnetz exactly.

Tolerance from the data (Berlin, 2026-12-20, WFS against ren_netz.gpkg of 2026-12-17): of 2,379.7 km Radverkehrsnetz,
2,376.6 km lie within 1 cm of an edge, 2,378.9 km within 3 m, 2,379.5 km within 30 m. Radschnellverbindungen: 139.4 of
142.7 km within 1 cm, 141.6 km within 3 m; the rest are lines drawn 5 to 12 m beside the street.
"""

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiLineString
from shapely.ops import substring

from helpers.radverkehrsnetz import RVN_ERGAENZUNG, RVN_VORRANG

COVER_TOL_M = 3.0
COVER_MAX_ANGLE_DEG = 30.0
NEAREST_SLACK_M = 0.5
SAMPLE_STEP_M = 2.0
# Direction of a line at a sample: over this distance before and after it
BEARING_M = 1.0
# Shorter runs of one class are noise at junctions (with 6 m, 22 more edges were cut, mostly 6 to 8 m before a node).
# The shortest class change in the WFS: Päwesiner Weg 31560027_31560015.02, a Radvorrangnetz piece of 10.4 m before
# 266 m Radergänzungsnetz; sampled every SAMPLE_STEP_M that is 5 samples, 9.9 m.
MIN_RUN_M = 9.0
SPLIT_SNAP_M = 4.0
# A piece shorter than this is not cut off (it stays with its neighbour)
MIN_PIECE_M = 1.0
# An edge with the Radverkehrsnetz whose geometry another line gives (app decision) keeps the class of a WFS line this
# far away, like auto_nodes.PARALLEL_TOL_M for lines of one street
OFFSET_TOL_M = 15.0
# Radschnellverbindungen: an edge has one when a Radschnellverbindung line lies within RSV_KEEP_TOL_M (edges with the
# Radverkehrsnetz or that came with one; rsv_tolerance) or COVER_TOL_M (other edges) on at least RSV_MIN_SHARE of it
RSV_KEEP_TOL_M = 15.0
RSV_MIN_SHARE = 0.5
# Step 1 lays line ends up to auto_nodes.JUNCTION_TOL_M (20 m) onto their node; such an end is no Radverkehrsnetz line
END_ALLOWANCE_M = 22.0
# A short stretch of another class at an end of an edge counts only when a WFS line of that class lies on the edge for
# at least this share of its own length (_drop_junction_overlaps)
OWN_LINE_SHARE = 0.5

RVN = "radverkehrsnetz"
RSV = "radschnellverbindungen"
CLASS_CODE = {RVN_VORRANG: "V", RVN_ERGAENZUNG: "E"}
CODE_CLASS = {code: value for value, code in CLASS_CODE.items()}


class SourceLines:
    """The lines of the Radverkehrsnetz (with class) and of the Radschnellverbindungen, as LineStrings with an index."""

    def __init__(self, rvn_geometries, rvn_classes, rsv_geometries):
        rvn = [(g, CLASS_CODE.get(c)) for geom, c in zip(rvn_geometries, rvn_classes) for g in _lines(geom)]
        self.rvn_geoms = np.array([g for g, _ in rvn], dtype=object)
        self.rvn_codes = np.array([c or "" for _, c in rvn], dtype=object)
        self.rsv_geoms = np.array([g for geom in rsv_geometries for g in _lines(geom)], dtype=object)
        self.rvn_tree = shapely.STRtree(self.rvn_geoms)
        self.rsv_tree = shapely.STRtree(self.rsv_geoms)
        ends = [shapely.get_point(g, i) for g in self.rvn_geoms for i in (0, -1)]
        self.ends = np.array(ends, dtype=object)
        self.ends_tree = shapely.STRtree(self.ends)

    @classmethod
    def from_sources(cls, sources):
        """From the source rows of merge_networks.load_sources (columns netz, radverkehrsnetz, geometry)."""
        rvn = sources[sources["netz"] == RVN]
        rsv = sources[sources["netz"] == RSV]
        return cls(list(rvn.geometry), list(rvn["radverkehrsnetz"]), list(rsv.geometry))


def _lines(geometry):
    if geometry is None or geometry.is_empty:
        return []
    if geometry.geom_type == "LineString":
        return [geometry]
    return [g for g in getattr(geometry, "geoms", []) if g.geom_type == "LineString"]


def _sources(value):
    return set(str(value or "").split(";")) - {""}


def _bearing(geoms, stations):
    lengths = shapely.length(geoms)
    a = shapely.line_interpolate_point(geoms, np.clip(stations - BEARING_M, 0, lengths))
    b = shapely.line_interpolate_point(geoms, np.clip(stations + BEARING_M, 0, lengths))
    return np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a))


def _parallel_near(points, bearings, geoms, tree, tolerance, nearest_only=True):
    """Pairs (sample, line) of lines within `tolerance` running parallel; with `nearest_only` only those within
    NEAREST_SLACK_M of the nearest. Returns two index arrays."""
    if len(geoms) == 0 or len(points) == 0:
        return np.array([], dtype=int), np.array([], dtype=int)
    si, li = tree.query(points, predicate="dwithin", distance=tolerance)
    if len(si) == 0:
        return si, li
    distance = shapely.distance(points[si], geoms[li])
    station = shapely.line_locate_point(geoms[li], points[si])
    diff = np.abs((bearings[si] - _bearing(geoms[li], station) + np.pi) % np.pi)
    diff = np.minimum(diff, np.pi - diff)
    ok = diff <= np.radians(COVER_MAX_ANGLE_DEG)
    si, li, distance = si[ok], li[ok], distance[ok]
    if not nearest_only:
        return si, li
    nearest = pd.Series(distance).groupby(si).transform("min").to_numpy()
    keep = distance <= nearest + NEAREST_SLACK_M
    return si[keep], li[keep]


def _samples(line, step=SAMPLE_STEP_M):
    count = max(1, int(np.ceil(line.length / step)))
    stations = (np.arange(count) + 0.5) * (line.length / count)
    geoms = np.full(count, line, dtype=object)
    return stations, shapely.line_interpolate_point(geoms, stations), _bearing(geoms, stations), line.length / count


def _codes(points, bearings, lines, tolerance):
    classes = [set() for _ in range(len(points))]
    for s, l in zip(*_parallel_near(points, bearings, lines.rvn_geoms, lines.rvn_tree, tolerance)):
        if lines.rvn_codes[l]:
            classes[s].add(lines.rvn_codes[l])
    # 'V', 'E', 'VE' (both lie there; never in the WFS of 2026-12-20) or ''
    return np.array(["".join(sorted(c, reverse=True)) for c in classes], dtype=object)


def rsv_tolerance(sources):
    """How far a Radschnellverbindung line may lie from an edge with these sources (set) to count on it."""
    return RSV_KEEP_TOL_M if sources & {RVN, RSV} else COVER_TOL_M


def sample_states(line, lines, had_rvn, rsv_within):
    """Every SAMPLE_STEP_M along a LineString: stations (m), class codes ('', 'V', 'E', 'VE'), whether the class comes
    from a line beyond COVER_TOL_M (only with `had_rvn`), whether a Radschnellverbindung lies within `rsv_within` (m;
    not looked up with None), and the step."""
    stations, points, bearings, step = _samples(line)
    codes = _codes(points, bearings, lines, COVER_TOL_M)
    offset = np.zeros(len(codes), dtype=bool)
    if had_rvn and (codes == "").any():
        missing = np.flatnonzero(codes == "")
        far = _codes(points[missing], bearings[missing], lines, OFFSET_TOL_M)
        codes[missing] = far
        offset[missing] = far != ""
    _drop_junction_overlaps(line, codes, points, bearings, lines, step)
    rsv = np.zeros(len(codes), dtype=bool)
    if rsv_within is not None:
        s, _ = _parallel_near(points, bearings, lines.rsv_geoms, lines.rsv_tree, rsv_within)
        rsv[s] = True
    return stations, codes, offset, rsv, step


def _drop_junction_overlaps(line, codes, points, bearings, lines, step):
    """Gives a stretch at an end of the edge, shorter than END_ALLOWANCE_M and of another class than the rest, the class
    of the rest when it has no class (the end laid onto its node: Zeppelinpark 27570001_28560007.02, 18 m from the WFS
    line that starts 10 m before the node) or when none of the WFS lines of its class lies on the edge for at least
    OWN_LINE_SHARE of its own length (the edge runs along the crossing street for some metres before it turns). On a
    stretch where lines of both classes lie ('VE'), only the lines of the class the rest of the edge does not have
    count: a Radergänzungsnetz edge whose last 17 m run along a Radvorrangnetz line to the shared node stays one edge
    (42530041_42530048.01). A short line of its own stays (Päwesiner Weg: 10.4 m). Changes `codes` in place."""
    found = runs(list(codes), step)
    if len(found) < 2:
        return
    corridor = None
    for position in (0, len(found) - 1):
        start, end, code = found[position]
        neighbour = found[1 if position == 0 else -2][2]
        if code == neighbour or (end - start) * step >= END_ALLOWANCE_M:
            continue
        if code == "":
            codes[start:end] = neighbour
            continue
        si, li = _parallel_near(points[start:end], bearings[start:end], lines.rvn_geoms, lines.rvn_tree, COVER_TOL_M)
        # Lines of a class the rest of the edge does not have: on a stretch 'VE' next to 'E', only the 'V' lines
        own = sorted({l for l in li if lines.rvn_codes[l] and lines.rvn_codes[l] in code
                      and (len(code) == 1 or lines.rvn_codes[l] not in neighbour)})
        if corridor is None:
            corridor = line.buffer(COVER_TOL_M)
        if not any(lines.rvn_geoms[l].intersection(corridor).length >= OWN_LINE_SHARE * lines.rvn_geoms[l].length
                   for l in own):
            codes[start:end] = neighbour


def runs(states, step):
    """Runs [start index, end index (exclusive), state] of equal state; runs shorter than MIN_RUN_M go to a neighbour
    (to both when the neighbours have the same state, else to the longer one)."""
    result = []
    for i, state in enumerate(states):
        if result and result[-1][2] == state:
            result[-1][1] = i + 1
        else:
            result.append([i, i + 1, state])
    while len(result) > 1:
        lengths = [(r[1] - r[0]) * step for r in result]
        shortest = min(range(len(result)), key=lambda i: lengths[i])
        if lengths[shortest] >= MIN_RUN_M:
            break
        left = shortest - 1 if shortest > 0 else None
        right = shortest + 1 if shortest < len(result) - 1 else None
        if left is not None and right is not None and result[left][2] == result[right][2]:
            result[left][1] = result[right][1]
            del result[shortest:right + 1]
            continue
        target = left if right is None or (left is not None and lengths[left] >= lengths[right]) else right
        if target == left:
            result[left][1] = result[shortest][1]
        else:
            result[right][0] = result[shortest][0]
        del result[shortest]
    return result


def _cut_station(line, station, lines):
    """The station of the cut near `station`: where a Radverkehrsnetz line ends within SPLIT_SNAP_M, else `station`."""
    point = line.interpolate(station)
    best = None
    for index in lines.ends_tree.query(point, predicate="dwithin", distance=SPLIT_SNAP_M):
        at = line.project(lines.ends[index])
        if abs(at - station) <= SPLIT_SNAP_M and lines.ends[index].distance(line) <= COVER_TOL_M:
            if best is None or abs(at - station) < abs(best - station):
                best = at
    return station if best is None else best


def line_runs(line, lines, had_rvn):
    """[(from m, to m, class code)] along a LineString, cut where the class changes."""
    stations, codes, _, _, step = sample_states(line, lines, had_rvn, None)
    found = runs(list(codes), step)
    result, previous_end = [], 0.0
    for position, (_, end, code) in enumerate(found):
        to = line.length if position == len(found) - 1 else _cut_station(
            line, (stations[end - 1] + stations[end]) / 2, lines)
        if to - previous_end >= MIN_PIECE_M or not result:
            result.append([previous_end, to, code])
        else:
            result[-1][1] = to
        previous_end = to
    result[-1][1] = line.length
    return [tuple(r) for r in result]


def class_value(code):
    """Class of a code: 'V' Radvorrangnetz, 'E' Radergänzungsnetz, '' none. Both at once ('VE') never occurs in the WFS
    (2026-12-20); if it does, Radvorrangnetz is kept and the report lists the edge."""
    if "V" in code:
        return RVN_VORRANG
    if "E" in code:
        return RVN_ERGAENZUNG
    return None


def measure(row, lines):
    """Class (value of the longest run over all parts; None for an edge that did not come with the Radverkehrsnetz)
    and whether a Radschnellverbindung stays, for one edge row."""
    sources = _sources(row.get("netz_quellen"))
    metres, rsv_m, total = {}, 0.0, 0.0
    for part in _lines(row["geometry"]):
        _, codes, _, rsv, step = sample_states(part, lines, RVN in sources, rsv_tolerance(sources))
        for start, end, code in runs(list(codes), step):
            metres[code] = metres.get(code, 0.0) + (end - start) * step
        rsv_m += rsv.sum() * step
        total += len(codes) * step
    code = max(metres, key=metres.get) if metres and RVN in sources else ""
    return class_value(code), bool(total and rsv_m / total >= RSV_MIN_SHARE)


def with_state(row, value, rsv):
    """The row with class `value` and radverkehrsnetz / radschnellverbindungen in netz_quellen exactly as measured;
    the other sources stay."""
    sources = _sources(row.get("netz_quellen")) - {RVN, RSV}
    partial = _sources(row.get("netz_quellen_teilweise")) - {RVN, RSV}
    if value:
        sources.add(RVN)
    if rsv:
        sources.add(RSV)
    return {**row, "radverkehrsnetz": value, "netz_quellen": ";".join(sorted(sources)) or None,
            "netz_quellen_teilweise": ";".join(sorted(partial & sources)) or None}


def _value(value):
    return None if value is None or (not isinstance(value, str) and pd.isna(value)) else value


def set_source_attributes(network, lines):
    """Class and Radschnellverbindung of every edge from the lines on it (measure), without cutting. Returns
    (network, number of edges whose class or sources changed)."""
    rows, changed = [], 0
    for row in network.to_dict("records"):
        new = with_state(row, *measure(row, lines))
        if (_value(new["radverkehrsnetz"]), new["netz_quellen"]) != (_value(row.get("radverkehrsnetz")),
                                                                     _value(row.get("netz_quellen"))):
            changed += 1
        rows.append(new)
    return network.__class__(rows, geometry="geometry", crs=network.crs), changed


def split_at_source_changes(network, lines, mark_column=None):
    """Every edge cut where the class of the Radverkehrsnetz lines on it changes (see module docstring); each piece
    gets its class (measure). Radschnellverbindung in netz_quellen stays as it came: set_source_attributes sets it
    after the numbering, so it does not keep two lines apart that auto_nodes joins at a point where only they meet.
    Returns (network with one row per piece, number of edges cut). The pieces keep the element_nr of their edge; with
    `mark_column`, they carry one id there (the one the edge has, else a new one), so auto_nodes numbers them as that
    edge would be numbered (auto_nodes.presplit_families)."""
    rows, cut = [], 0
    for index, row in enumerate(network.to_dict("records")):
        sources = _sources(row.get("netz_quellen"))
        had_rvn = RVN in sources
        pieces = []  # (piece, family id of the pieces of a part that is cut)
        for part_index, part in enumerate(_lines(row["geometry"]) if had_rvn else []):
            found = line_runs(part, lines, had_rvn)
            for start, end, _ in found:
                piece = part if (start <= 0 and end >= part.length) else substring(part, start, end)
                pieces.append((piece, f"klasse:{index}:{part_index}" if len(found) > 1 else None))
        if len(pieces) > 1 and len({measure({**row, "geometry": p}, lines)[0] for p, _ in pieces}) > 1:
            cut += 1
            for piece, family in pieces:
                piece_row = {**row, "geometry": MultiLineString([piece])}
                if mark_column and family and not isinstance(row.get(mark_column), str):
                    piece_row[mark_column] = family
                rows.append(with_state(piece_row, measure(piece_row, lines)[0], RSV in sources))
        else:
            rows.append(with_state(row, measure(row, lines)[0], RSV in sources))
    return network.__class__(rows, geometry="geometry", crs=network.crs), cut


REPORT_COLUMNS = ["art", "element_nr", "strassenname", "laenge_m", "radverkehrsnetz", "radschnellverbindung",
                  "vorrang_m", "ergaenzung_m", "ohne_rvn_m", "versatz_m", "rsv_anteil", "x", "y"]


def _end_trimmed(codes, offset, step, own):
    """Metres of samples whose class is not `own`, and of samples whose class comes from beyond COVER_TOL_M, leaving
    out such stretches at the edge ends up to END_ALLOWANCE_M (ends laid onto their node)."""
    keep = np.ones(len(codes), dtype=bool)
    limit = int(END_ALLOWANCE_M // step)
    for order in (range(len(codes)), range(len(codes) - 1, -1, -1)):
        for count, i in enumerate(order):
            if count >= limit or own == "" or not (codes[i] == "" or offset[i]):
                break
            keep[i] = False
    return float(((codes != own) & keep).sum() * step), float((offset & keep).sum() * step)


def source_report(network, lines):
    """Rows (REPORT_COLUMNS) where the network does not map the sources; see the module docstring. Changes nothing."""
    rows = []
    for row in network.to_dict("records"):
        sources = _sources(row.get("netz_quellen"))
        value = _value(row.get("radverkehrsnetz"))
        own = CLASS_CODE.get(value, "")
        metres = {"V": 0.0, "E": 0.0, "": 0.0}
        wrong = offset_m = rsv_m = total = 0.0
        for part in _lines(row["geometry"]):
            _, codes, offset, rsv, step = sample_states(part, lines, RVN in sources, rsv_tolerance(sources))
            codes = np.where(codes == "VE", "V", codes)
            for code in metres:
                metres[code] += float((codes == code).sum() * step)
            wrong_part, offset_part = _end_trimmed(codes, offset, step, own)
            wrong += wrong_part
            offset_m += offset_part
            rsv_m += float(rsv.sum() * step)
            total += len(codes) * step
        rsv_share = rsv_m / total if total else 0.0
        kinds = []
        if RVN in sources and wrong > MIN_RUN_M:
            kinds.append("klasse")
        if offset_m > MIN_RUN_M:
            kinds.append("versatz")
        if (RSV in sources and rsv_share < RSV_MIN_SHARE) or (RSV not in sources and rsv_share >= RSV_MIN_SHARE
                                                              and total > MIN_RUN_M):
            kinds.append("radschnellverbindung")
        if kinds:
            point = row["geometry"].representative_point()
            rows.append({"art": ";".join(kinds), "element_nr": row.get("element_nr"),
                         "strassenname": row.get("strassenname"), "laenge_m": round(total, 1),
                         "radverkehrsnetz": value, "radschnellverbindung": "ja" if RSV in sources else "nein",
                         "vorrang_m": round(metres["V"], 1), "ergaenzung_m": round(metres["E"], 1),
                         "ohne_rvn_m": round(metres[""], 1), "versatz_m": round(offset_m, 1),
                         "rsv_anteil": round(rsv_share, 2), "x": round(point.x, 1), "y": round(point.y, 1)})
    rows += _uncovered_source_lines(network, lines)
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)


def _uncovered_source_lines(network, lines):
    """Radverkehrsnetz lines that no edge of their class covers (within OFFSET_TOL_M, parallel) over more than
    MIN_RUN_M, apart from END_ALLOWANCE_M at their ends."""
    edges = [(part, CLASS_CODE.get(_value(row.get("radverkehrsnetz")), ""))
             for row in network.to_dict("records") for part in _lines(row["geometry"])]
    geoms = np.array([g for g, _ in edges], dtype=object)
    codes = np.array([c for _, c in edges], dtype=object)
    tree = shapely.STRtree(geoms)
    rows = []
    for line, code in zip(lines.rvn_geoms, lines.rvn_codes):
        stations, points, bearings, step = _samples(line)
        covered = np.zeros(len(points), dtype=bool)
        si, ei = _parallel_near(points, bearings, geoms, tree, OFFSET_TOL_M, nearest_only=False)
        covered[si[codes[ei] == code]] = True
        inner = (stations > END_ALLOWANCE_M) & (stations < line.length - END_ALLOWANCE_M)
        missing = float((~covered & inner).sum() * step)
        if missing > MIN_RUN_M:
            point = line.interpolate(stations[np.flatnonzero(~covered & inner)[0]])
            rows.append({"art": "rvn_linie_ohne_kante", "radverkehrsnetz": CODE_CLASS.get(code),
                         "laenge_m": round(line.length, 1), "ohne_rvn_m": round(missing, 1),
                         "x": round(point.x, 1), "y": round(point.y, 1)})
    return rows
