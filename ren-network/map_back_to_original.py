#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
map_back_to_original.py
--------------------------------------------------------------------
Back-mapping (Rückmatching): puts datasets B and C of the REN+ from the corrected network onto the uncorrected
network that the customer gets (ren_netz.gpkg).

The processing (processing/execute_processing.sh --netz ren) matches on the network of
processing/scripts/prepare_ren_netz.py, which by default is ren_netz_korrigiert.gpkg without the excluded edges.
Steps 3 and 4 of the processing write B and C on these lines (`*_ren_korrigiert*`); this script, step 5, writes the
delivered B and C (`snapping_converted_bikelanes_ren.fgb`, `aggregated_rvn_final_ren.gpkg`) on the original lines.

The key is `element_nr`. ren_netz.gpkg and ren_netz_korrigiert.gpkg have the same rows with the same `element_nr`,
`von_knoten` and `bis_knoten` (step 3, netzanpassungen/apply_app_result.py, writes both from the same table). So:
- Edges split at virtual nodes, drawn edges (`quelle = neu_gezeichnet`), Detailnetz edges taken in by hand and accepted
  node proposals are rows of both networks under the same `element_nr`. They need no rule of their own.
- Excluded edges (`ausgeschlossen = ja`) are not in the matching network, so B and C have no value for them; the
  report lists them with this reason.
- Only the edges with a position correction (`lage_korrigiert = ja`) have another line. A row of B or C on such an edge
  is projected onto its corrected line; the stretch there (from, to as a share of the line length) is laid on the
  original line in the same share. Its direction stays (`ri` and the run of the line).
- Every other row keeps its geometry unchanged.

Which line a row lies on is taken from the matching network itself (output/ren/ren_netz_details_combined.fgb): an
edge whose line there equals the original (in either direction; G edges are turned) keeps its geometry, so a run with
`--quelle original` passes through unchanged. An edge whose line equals neither network stops the script: the
processing is older than step 3.

After the change of the geometry, `Länge` is computed anew, in C also `tilda_link` and `tilda_link_mapillary` (as in
processing/start_aggregation.py). All other columns stay; the delivered datasets have the same columns as before.

Checks (the script stops with exit code 1 if one fails, after writing the report):
- same rows before and after, also in the written files: B by `sfid`, C by (`element_nr`, `ri`), no duplicates
- a corrected line that runs against its original line stops the script (the share would land mirrored)
- every row lies on its own edge of ren_netz.gpkg (no vertex farther than ON_EDGE_TOLERANCE_M)
- per edge and direction, B covers the original edge in the same share as the corrected one, and the mapped pieces
  do not overlap; C has the same share of the edge length as before
- every edge of ren_netz.gpkg without a value in C is listed with its reason; an edge that is not excluded but
  missing in the matching network, or in it but without a value, is an error

INPUT (paths relative to the repo; `<z>` = `_ren` plus `_<clip>` with --clip, `<zk>` = `_ren_korrigiert[_<clip>]`):
- processing/output/snapping_converted_bikelanes<zk>.fgb (B on the matching network, step 3)
- processing/output/aggregated_rvn_final<zk>.gpkg (C on the matching network, step 4)
- processing/output/ren/ren_netz_details_combined.fgb (matching network, processing/process_radnetz.sh)
- ren-network/output/ren_netz.gpkg, ren-network/output/ren_netz_korrigiert.gpkg (step 3 of ./1_build_ren_netz.sh)

OUTPUT:
- processing/output/snapping_converted_bikelanes<z>.fgb (B, delivered)
- processing/output/aggregated_rvn_final<z>.gpkg (C, delivered; layer named like the file)
- processing/output/rueckmatching<z>.json (counts and check results)
- processing/output/rueckmatching<z>_ohne_wert.csv (edges of ren_netz.gpkg without a value in C, with reason)

Usage (repo root; normally step 5 of processing/execute_processing.sh --netz ren):
    .venv/bin/python ren-network/map_back_to_original.py
    .venv/bin/python ren-network/map_back_to_original.py --clip neukoelln
Test: .venv/bin/python ren-network/test_map_back_to_original.py
"""

import argparse
import json
import logging
import sys
from collections import Counter
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import linemerge, substring

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "processing"))
from helpers.tilda_link_generator import generate_aggregation_tilda_link, generate_tilda_mapillary_link  # noqa: E402

CRS = "EPSG:25833"
NETWORK_LAYER = "ren_netz"
OUTPUT_DIR = ROOT / "processing" / "output"
ORIGINAL_PATH = ROOT / "ren-network" / "output" / "ren_netz.gpkg"
CORRECTED_PATH = ROOT / "ren-network" / "output" / "ren_netz_korrigiert.gpkg"
MATCHING_NETWORK_PATH = OUTPUT_DIR / "ren" / "ren_netz_details_combined.fgb"

# Two lines are the same line up to this Hausdorff distance (metres)
SAME_LINE_TOLERANCE_M = 0.001
# A mapped row lies on its edge when no vertex is farther from it (metres)
ON_EDGE_TOLERANCE_M = 0.01
# Covered share of an edge before and after may differ by this much; overlap up to this share is no overlap
COVERAGE_TOLERANCE = 0.001
# Positions closer than this to the start or end of a closed line may be at either end (metres)
END_TOLERANCE_M = 0.01

REASON_EXCLUDED = "ausgeschlossen (nicht im Matching-Netz)"
REASON_NOT_IN_MATCHING = "nicht im Matching-Netz"
REASON_NO_RESULT = "im Matching-Netz, aber ohne Ergebnis in Datensatz C"
REASON_CLIP = "außerhalb des regionalen Zuschnitts (--clip)"
REASON_LOST = "Fehler: im korrigierten Datensatz C, aber nicht nach dem Rückmatching"

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s", force=True)


def single_line(geometry):
    """The one line of an edge (a MultiLineString with one part, or parts that merge into one), else None."""
    if isinstance(geometry, LineString):
        return geometry
    if isinstance(geometry, MultiLineString):
        merged = geometry.geoms[0] if len(geometry.geoms) == 1 else linemerge(geometry)
        if isinstance(merged, LineString):
            return merged
    return None


def lines_by_element_nr(network):
    """element_nr -> LineString. Edges that are not one line map to None (the checks report them)."""
    return {element_nr: single_line(geometry)
            for element_nr, geometry in zip(network["element_nr"], network.geometry) if isinstance(element_nr, str)}


def same_line(a, b):
    return a is not None and b is not None and a.hausdorff_distance(b) <= SAME_LINE_TOLERANCE_M


def source_lines(matching, original, corrected):
    """element_nr of the matching network -> line its rows lie on, or None when that is the original line.

    Returns (sources, problems); a problem is (element_nr, text). An edge of the matching network that is
    missing in ren_netz.gpkg or equals neither network is a problem."""
    sources, problems = {}, []
    for element_nr, line in matching.items():
        own = original.get(element_nr)
        if own is None:
            problems.append((element_nr, "nicht in ren_netz.gpkg" if element_nr not in original
                             else "Kante in ren_netz.gpkg ist keine einfache Linie"))
        elif same_line(line, own):
            sources[element_nr] = None
        elif same_line(line, corrected.get(element_nr)):
            if runs_against(corrected[element_nr], own):
                problems.append((element_nr, "korrigierte Linie läuft gegen die Linie in ren_netz.gpkg"))
            else:
                sources[element_nr] = corrected[element_nr]
        else:
            problems.append((element_nr, "Linie im Matching-Netz passt weder zu ren_netz.gpkg noch zu "
                                         "ren_netz_korrigiert.gpkg: Prozessierung erneut laufen lassen"))
    return sources, problems


def runs_against(a, b):
    """True when line a runs the other way than line b: its ends lie nearer to the swapped ends of b. Nodes may move
    with a position correction, so this compares both ends together, not one."""
    a0, a1, b0, b1 = (Point(a.coords[0]), Point(a.coords[-1]), Point(b.coords[0]), Point(b.coords[-1]))
    return a0.distance(b1) + a1.distance(b0) < a0.distance(b0) + a1.distance(b1)


def locate(line, piece):
    """Positions (metres) of the start and end of `piece` along `line`; start > end when it runs against the line.

    On a closed line a point at the joint can be 0 or the full length; the pair whose distance matches the piece
    length and that has the middle of the piece between them wins."""
    length = line.length
    start = line.project(Point(piece.coords[0]))
    end = line.project(Point(piece.coords[-1]))
    if not line.is_closed:
        return start, end

    def options(position):
        near_joint = position <= END_TOLERANCE_M or position >= length - END_TOLERANCE_M
        return (0.0, length) if near_joint else (position,)

    middle = line.project(piece.interpolate(0.5, normalized=True))

    def misfit(pair):
        low, high = sorted(pair)
        return abs((high - low) - piece.length) + (0 if low - END_TOLERANCE_M <= middle <= high + END_TOLERANCE_M
                                                   else length)

    pairs = [(s, e) for s in options(start) for e in options(end) if s != e] or [(start, end)]
    start, end = min(pairs, key=misfit)
    if {start, end} == {0.0, length}:
        # the whole loop: the direction comes from two points inside the piece
        forward = (line.project(piece.interpolate(0.25, normalized=True))
                   < line.project(piece.interpolate(0.75, normalized=True)))
        start, end = (0.0, length) if forward else (length, 0.0)
    return start, end


def map_piece(piece, source, target):
    """Lays a line on `source` onto `target` by the share of the length; keeps its direction."""
    start, end = locate(source, piece)
    scale = target.length / source.length
    low, high = sorted((start * scale, end * scale))
    mapped = substring(target, low, high)
    if not isinstance(mapped, LineString):  # zero length: a point
        point = mapped if isinstance(mapped, Point) else target.interpolate(low)
        mapped = LineString([point, point])
    return LineString(list(mapped.coords)[::-1]) if start > end else mapped


def map_geometry(geometry, source, target):
    if isinstance(geometry, MultiLineString):
        return MultiLineString([map_piece(part, source, target) for part in geometry.geoms])
    return map_piece(geometry, source, target)


def map_rows(frame, sources, original, links=False):
    """Copy of `frame` with every row on a corrected edge laid on its original line.

    Returns (frame, number of moved rows, problems). A row whose edge is not in `sources` is a problem and stays
    unchanged (the checks then fail)."""
    frame = frame.copy()
    problems, moved = [], 0
    geometries = list(frame.geometry)
    lengths = list(frame["Länge"]) if "Länge" in frame.columns else None
    for position, (element_nr, geometry) in enumerate(zip(frame["element_nr"], geometries)):
        if element_nr not in sources:
            problems.append((element_nr, "nicht im Matching-Netz"))
            continue
        source = sources[element_nr]
        if source is None:
            continue
        geometries[position] = map_geometry(geometry, source, original[element_nr])
        if lengths is not None:
            lengths[position] = round(float(geometries[position].length), 1)
        moved += 1
    frame = frame.set_geometry(gpd.GeoSeries(geometries, index=frame.index, crs=frame.crs))
    if lengths is not None:
        frame["Länge"] = lengths
    if links and moved:
        refresh_links(frame, sources)
    return frame, moved, problems


def refresh_links(frame, sources):
    """tilda_link and tilda_link_mapillary point to the middle of the geometry: rebuild them on moved rows,
    as processing/start_aggregation.py builds them."""
    moved = frame["element_nr"].map(lambda e: sources.get(e) is not None)
    for index in frame.index[moved]:
        row = frame.loc[index].to_dict()
        geometry = frame.at[index, "geometry"]
        tilda_id = str(row.get("tilda_id") or "")
        if "tilda_link" in frame.columns and tilda_id and tilda_id.lower() not in ("none", "nan"):
            frame.at[index, "tilda_link"] = generate_aggregation_tilda_link(tilda_id, geometry)
        if "tilda_link_mapillary" in frame.columns:
            frame.at[index, "tilda_link_mapillary"] = generate_tilda_mapillary_link(row, geometry)


# ---------------------------------------------------------------- checks --

def compare_keys(before, after, keys, name):
    """Errors when rows got lost, added or duplicated."""
    errors = []
    key_before = list(before[keys].itertuples(index=False, name=None))
    key_after = list(after[keys].itertuples(index=False, name=None))
    if len(key_before) != len(key_after):
        errors.append(f"{name}: {len(key_before)} Zeilen vorher, {len(key_after)} nachher")
    duplicates = [k for k, n in Counter(key_after).items() if n > 1]
    if duplicates:
        errors.append(f"{name}: {len(duplicates)} doppelte Schlüssel {keys}, z. B. {duplicates[:3]}")
    if set(key_before) != set(key_after):
        errors.append(f"{name}: Schlüssel {keys} unterscheiden sich vorher und nachher")
    return errors


def off_edge(frame, original):
    """element_nr of rows with a vertex farther than ON_EDGE_TOLERANCE_M from their own original edge (or without one)."""
    lines = np.array([original.get(e) for e in frame["element_nr"]], dtype=object)
    coords, index = shapely.get_coordinates(np.asarray(frame.geometry.values), return_index=True)
    distance = shapely.distance(shapely.points(coords), lines[index])  # NaN without a line
    worst = np.zeros(len(frame))
    np.maximum.at(worst, index, np.nan_to_num(distance, nan=np.inf))
    missing = np.array([line is None for line in lines], dtype=bool)
    return frame.loc[missing | (worst > ON_EDGE_TOLERANCE_M), "element_nr"].tolist()


def coverage(frame, lines, keys=("element_nr", "ri")):
    """(element_nr, ri) -> covered share of the edge line (sum of the row lengths / line length)."""
    lengths = frame.assign(_l=frame.geometry.length).groupby(list(keys))["_l"].sum()
    return {key: value / lines[key[0]].length for key, value in lengths.items()
            if lines.get(key[0]) is not None and lines[key[0]].length > 0}


def coverage_errors(before, after, before_lines, after_lines, name, moved_edges):
    """Covered share per edge and direction must stay; the mapped pieces of a moved edge must not overlap."""
    errors = []
    share_before = coverage(before, before_lines)
    share_after = coverage(after, after_lines)
    changed = [key for key, share in share_before.items()
               if abs(share_after.get(key, 0.0) - share) > COVERAGE_TOLERANCE]
    if changed:
        errors.append(f"{name}: abgedeckter Anteil geändert bei {len(changed)} Kanten und Richtungen, "
                      f"z. B. {changed[:3]}")
    overlapping = []
    for key, group in after[after["element_nr"].isin(moved_edges)].groupby(["element_nr", "ri"]):
        total = float(group.geometry.length.sum())
        union = float(shapely.union_all(np.asarray(group.geometry.values)).length)
        if total - union > COVERAGE_TOLERANCE * after_lines[key[0]].length:
            overlapping.append(key)
    if overlapping:
        errors.append(f"{name}: Abschnitte überlappen sich auf {len(overlapping)} Kanten, z. B. {overlapping[:3]}")
    return errors


def edges_without_value(original_frame, matching_ids, c_before, c_after, clipped=False):
    """Every edge of ren_netz.gpkg without a value in C (per direction), with its reason."""
    keys_after = set(zip(c_after["element_nr"], c_after["ri"]))
    keys_before = set(zip(c_before["element_nr"], c_before["ri"]))
    directions = sorted(set(c_before["ri"])) or [0, 1]
    rows = []
    empty = pd.Series([None] * len(original_frame), index=original_frame.index)
    for element_nr, excluded, quelle in zip(original_frame["element_nr"], original_frame.get("ausgeschlossen", empty),
                                            original_frame.get("quelle", empty)):
        for ri in directions:
            if (element_nr, ri) in keys_after:
                continue
            if excluded == "ja":
                reason = REASON_EXCLUDED
            elif element_nr not in matching_ids:
                reason = REASON_NOT_IN_MATCHING
            elif (element_nr, ri) in keys_before:
                reason = REASON_LOST
            elif clipped:
                reason = REASON_CLIP
            else:
                reason = REASON_NO_RESULT
            rows.append({"element_nr": element_nr, "ri": ri, "quelle": quelle, "grund": reason})
    return pd.DataFrame(rows, columns=["element_nr", "ri", "quelle", "grund"])


# ------------------------------------------------------------------- run --

def map_back(b, c, original_frame, corrected_frame, matching_frame, clipped=False):
    """Pure back-mapping with checks. Returns (B, C, without-value table, report dict)."""
    original = lines_by_element_nr(original_frame)
    corrected = lines_by_element_nr(corrected_frame)
    matching = lines_by_element_nr(matching_frame)
    sources, problems = source_lines(matching, original, corrected)
    moved_edges = {e for e, source in sources.items() if source is not None}
    # The line each row lies on before: the source for moved edges, the original for the others
    before_lines = {e: (sources[e] if sources.get(e) is not None else original.get(e)) for e in sources}

    b_after, b_moved, b_problems = map_rows(b, sources, original)
    c_after, c_moved, c_problems = map_rows(c, sources, original, links=True)

    errors = [f"Matching-Netz: {e}: {text}" for e, text in problems]
    reported = {e for e, _ in problems}
    errors += [f"Datensatz {name}: Kante {e}: {text}" for name, found in (("B", b_problems), ("C", c_problems))
               for e, text in sorted(set(found)) if e not in reported]
    errors += compare_keys(b, b_after, ["sfid"], "Datensatz B")
    errors += compare_keys(c, c_after, ["element_nr", "ri"], "Datensatz C")
    for name, frame in (("B", b_after), ("C", c_after)):
        off = off_edge(frame, original)
        if off:
            errors.append(f"Datensatz {name}: {len(off)} Zeilen liegen nicht auf ihrer Kante in ren_netz.gpkg, "
                          f"z. B. {sorted(set(off))[:3]}")
    errors += coverage_errors(b, b_after, before_lines, original, "Datensatz B", moved_edges)
    errors += coverage_errors(c, c_after, before_lines, original, "Datensatz C", moved_edges)

    without = edges_without_value(original_frame, set(matching), c, c_after, clipped)
    lost = without[without["grund"].isin([REASON_LOST, REASON_NO_RESULT])]
    if len(lost):
        errors.append(f"Datensatz C: {len(lost)} Kanten und Richtungen ohne Wert, obwohl im Matching-Netz "
                      f"(z. B. {list(zip(lost['element_nr'], lost['ri']))[:3]})")
    missing = without[without["grund"] == REASON_NOT_IN_MATCHING]
    if len(missing):
        errors.append(f"Matching-Netz: {missing['element_nr'].nunique()} Kanten von ren_netz.gpkg fehlen, obwohl nicht "
                      f"ausgeschlossen (z. B. {sorted(set(missing['element_nr']))[:3]}): process_radnetz.sh erneut laufen "
                      f"lassen")

    report = {
        "kanten_ren_netz": int(len(original_frame)),
        "kanten_matching_netz": int(len(matching)),
        "kanten_lage_korrigiert_im_matching": int(len(moved_edges)),
        "kanten_lage_korrigiert": sorted(moved_edges),
        "datensatz_b": {"zeilen_vorher": int(len(b)), "zeilen_nachher": int(len(b_after)),
                        "zeilen_verschoben": int(b_moved), "kanten": int(b["element_nr"].nunique())},
        "datensatz_c": {"zeilen_vorher": int(len(c)), "zeilen_nachher": int(len(c_after)),
                        "zeilen_verschoben": int(c_moved), "kanten": int(c["element_nr"].nunique())},
        "ohne_wert_in_c": {reason: int(n) for reason, n in without["grund"].value_counts().items()},
        "ohne_wert_in_c_kanten": int(without["element_nr"].nunique()),
        "fehler": errors,
    }
    return b_after, c_after, without, report


def suffix(clip=None, corrected=False):
    """File suffix as processing/execute_processing.sh names B and C: _ren[_korrigiert][_<clip>]."""
    return "_ren" + ("_korrigiert" if corrected else "") + (f"_{clip}" if clip else "")


def run(clip=None, output_dir=OUTPUT_DIR, b_in=None, c_in=None, b_out=None, c_out=None,
        original_path=ORIGINAL_PATH, corrected_path=CORRECTED_PATH, matching_path=MATCHING_NETWORK_PATH):
    output_dir = Path(output_dir)
    z, zk = suffix(clip), suffix(clip, corrected=True)
    b_in = Path(b_in or output_dir / f"snapping_converted_bikelanes{zk}.fgb")
    c_in = Path(c_in or output_dir / f"aggregated_rvn_final{zk}.gpkg")
    b_out = Path(b_out or output_dir / f"snapping_converted_bikelanes{z}.fgb")
    c_out = Path(c_out or output_dir / f"aggregated_rvn_final{z}.gpkg")
    report_path = output_dir / f"rueckmatching{z}.json"
    without_path = output_dir / f"rueckmatching{z}_ohne_wert.csv"

    def read(path, layer=None):
        frame = gpd.read_file(path, layer=layer)
        return frame.to_crs(CRS) if frame.crs is None or frame.crs.to_epsg() != 25833 else frame

    original_frame = read(original_path, NETWORK_LAYER)
    corrected_frame = read(corrected_path, NETWORK_LAYER)
    matching_frame = read(matching_path)
    b, c = read(b_in), read(c_in)
    logging.info(f"Eingabe: B {len(b)} Zeilen ({b_in.name}), C {len(c)} Zeilen ({c_in.name}), "
                 f"Matching-Netz {len(matching_frame)} Kanten, ren_netz.gpkg {len(original_frame)} Kanten")

    b_after, c_after, without, report = map_back(b, c, original_frame, corrected_frame, matching_frame,
                                                 clipped=bool(clip))
    report.update({"eingabe_b": str(b_in), "eingabe_c": str(c_in), "ausgabe_b": str(b_out),
                   "ausgabe_c": str(c_out)})

    without.to_csv(without_path, index=False)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    logging.info(f"Lage korrigiert im Matching-Netz: {report['kanten_lage_korrigiert_im_matching']} Kanten; "
                 f"verschoben: B {report['datensatz_b']['zeilen_verschoben']} Zeilen, "
                 f"C {report['datensatz_c']['zeilen_verschoben']} Zeilen")
    logging.info(f"Ohne Wert in C: {report['ohne_wert_in_c_kanten']} Kanten "
                 f"({report['ohne_wert_in_c']}): {without_path}")
    if report["fehler"]:
        for error in report["fehler"]:
            logging.error(error)
        logging.error(f"Rückmatching fehlgeschlagen, B und C nicht geschrieben. Bericht: {report_path}")
        raise SystemExit(1)

    b_out.unlink(missing_ok=True)
    b_after.to_file(b_out, driver="FlatGeobuf", layer=b_out.stem)
    c_out.unlink(missing_ok=True)  # replace the whole GeoPackage, no old layers stay
    c_after.to_file(c_out, driver="GPKG", layer=c_out.stem)
    # The written files must hold exactly the rows of the input
    written = compare_keys(b, gpd.read_file(b_out, columns=["sfid"]), ["sfid"], "Datensatz B (Datei)")
    written += compare_keys(c, gpd.read_file(c_out, columns=["element_nr", "ri"]), ["element_nr", "ri"],
                            "Datensatz C (Datei)")
    if written:
        for error in written:
            logging.error(error)
        b_out.unlink(missing_ok=True)
        c_out.unlink(missing_ok=True)
        report["fehler"] = written
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        logging.error(f"Rückmatching fehlgeschlagen, B und C gelöscht. Bericht: {report_path}")
        raise SystemExit(1)
    logging.info(f"Alle Prüfungen bestanden. Geschrieben: {b_out} ({len(b_after)}), {c_out} ({len(c_after)}), "
                 f"Bericht {report_path}")
    return b_after, c_after, without, report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clip", choices=["neukoelln", "norden", "sueden"], help="regional run of the processing")
    parser.add_argument("--b-eingabe", type=Path,
                        help="default: processing/output/snapping_converted_bikelanes<zk>.fgb")
    parser.add_argument("--c-eingabe", type=Path, help="default: processing/output/aggregated_rvn_final<zk>.gpkg")
    parser.add_argument("--b-ausgabe", type=Path, help="default: processing/output/snapping_converted_bikelanes<z>.fgb")
    parser.add_argument("--c-ausgabe", type=Path, help="default: processing/output/aggregated_rvn_final<z>.gpkg")
    parser.add_argument("--original", type=Path, default=ORIGINAL_PATH)
    parser.add_argument("--korrigiert", type=Path, default=CORRECTED_PATH)
    parser.add_argument("--matching-netz", type=Path, default=MATCHING_NETWORK_PATH)
    args = parser.parse_args()
    run(args.clip, OUTPUT_DIR, args.b_eingabe, args.c_eingabe, args.b_ausgabe, args.c_ausgabe,
        args.original, args.korrigiert, args.matching_netz)


if __name__ == "__main__":
    main()
