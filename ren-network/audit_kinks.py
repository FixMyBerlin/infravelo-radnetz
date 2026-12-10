#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_kinks.py
--------------------------------------------------------------------
Finds sharp kinks in the REN+ network that the pipeline made and that the source data does not have, and writes
them as a review list. Nothing is changed.

A kink is a vertex of an edge with an interior angle (180° = straight on) of
- less than HOOK_ANGLE_DEG within HOOK_REACH_M of an edge end, with both neighbouring segments at least MIN_HOOK_M long
  ("haken_am_ende"; shorter hooks, e.g. the 0.5 m foot of a T-split, cannot be seen on the map), or
- less than SPIKE_ANGLE_DEG anywhere ("spitze").
A kink counts only if no source line (Radverkehrsnetz, Hauptstraßennetz, Radschnellverbindungen, Touristisches
Radnetz, Detailnetz) has a vertex within SOURCE_VERTEX_M of it with an angle at most SOURCE_ANGLE_SLACK_DEG larger:
a real street corner is in the sources too.

Typical cause (Berlin-Buch, Alt-Buch 53670001_53670002.02): the Radverkehrsnetz still has node 53670001 at its old
place, 10 m from the Detailnetz node. Step 1 (auto_nodes.snap_ends_to_named_nodes, up to NAMED_NODE_TOL_M or at
junctions JUNCTION_TOL_M) moves the end onto the node with auto_nodes.end_at: it cuts the line at the projection of
the node and adds the node as the new end vertex. The vertices next to it stay, so the line makes a hook.

The column ursache says in which step the kink appears:
- schritt1: already in ren_netz_roh.gpkg (step 1, merge_networks.py)
- schritt3: only in ren_netz_korrigiert.gpkg (step 3, apply_app_result.py: app entries, splits, ends on nodes);
  kv_eintrag names the nearest app entry within KV_ENTRY_M, if a KV read is given with --kv.

INPUT:
- ren-network/output/ren_netz_roh.gpkg, ren-network/output/ren_netz_korrigiert.gpkg
- data/netzquellen/*.gpkg, data/Berlin Straßenabschnitte Detailnetz.fgb
- optional: --kv <file>.json (netzanpassungen/kv_entries.py berlin --out <file>.json)

OUTPUT:
- ren-network/output/knicke.csv      (one row per kink)
- ren-network/output/knicke.geojson  (kink points and their edges, WGS84)

    .venv/bin/python ren-network/audit_kinks.py [--kv kv.json]
"""

import argparse
import json
import logging
import math
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "ren-network" / "output"
ROH_PATH = OUTPUT_DIR / "ren_netz_roh.gpkg"
KORRIGIERT_PATH = OUTPUT_DIR / "ren_netz_korrigiert.gpkg"
sys.path.append(str(ROOT / "data"))
from download_inputs import radverkehrsnetz_path  # noqa: E402

SOURCE_PATHS = [radverkehrsnetz_path()] + [ROOT / "data" / "netzquellen" / f"{name}.gpkg"
                                           for name in ("hauptstrassennetz", "radschnellverbindungen", "touristisches_radnetz")]
DETAILNETZ_PATH = ROOT / "data" / "Berlin Straßenabschnitte Detailnetz.fgb"
CSV_PATH = OUTPUT_DIR / "knicke.csv"
GEOJSON_PATH = OUTPUT_DIR / "knicke.geojson"

CRS = 25833
# A vertex this close to an edge end (along the line) with an interior angle below HOOK_ANGLE_DEG is a hook
HOOK_REACH_M = 30.0
HOOK_ANGLE_DEG = 120.0
MIN_HOOK_M = 2.0
# Anywhere on the edge
SPIKE_ANGLE_DEG = 45.0
# The same corner in a source: a source vertex this close with an angle at most this much larger
SOURCE_VERTEX_M = 1.5
SOURCE_ANGLE_SLACK_DEG = 25.0
# The same kink in ren_netz_roh: a kink vertex this close
SAME_KINK_M = 0.5
KV_ENTRY_M = 30.0
# Vertices closer than this are one (zero-length segments have no direction)
MIN_SEGMENT_M = 0.05


def _parts(geometry):
    if geometry is None or geometry.is_empty:
        return []
    return list(geometry.geoms) if geometry.geom_type == "MultiLineString" else [geometry]


def _clean_coords(line):
    coords = np.asarray(line.coords)[:, :2]
    keep = [0]
    for i in range(1, len(coords)):
        if np.hypot(*(coords[i] - coords[keep[-1]])) > MIN_SEGMENT_M:
            keep.append(i)
    return coords[keep]


def vertex_angles(line):
    """(x, y, interior angle in degrees, distance along the line to the nearer end, length of the shorter
    neighbouring segment) for every inner vertex of `line`."""
    coords = _clean_coords(line)
    if len(coords) < 3:
        return []
    seg = np.hypot(*np.diff(coords, axis=0).T)
    station = np.concatenate([[0], np.cumsum(seg)])
    total = station[-1]
    result = []
    for i in range(1, len(coords) - 1):
        a, b = coords[i - 1] - coords[i], coords[i + 1] - coords[i]
        cos = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))
        angle = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        result.append((coords[i][0], coords[i][1], angle, min(station[i], total - station[i]),
                       min(seg[i - 1], seg[i])))
    return result


def find_kinks(network):
    """One row per kink vertex of `network` (GeoDataFrame with element_nr)."""
    rows = []
    for label, row in network.iterrows():
        for part in _parts(row.geometry):
            for x, y, angle, to_end, short_seg in vertex_angles(part):
                if angle < SPIKE_ANGLE_DEG:
                    art = "spitze"
                elif angle < HOOK_ANGLE_DEG and to_end <= HOOK_REACH_M and short_seg >= MIN_HOOK_M:
                    art = "haken_am_ende"
                else:
                    continue
                rows.append({"label": label, "element_nr": row["element_nr"], "art": art,
                             "winkel_grad": round(angle, 1),
                             "abstand_zum_ende_m": round(to_end, 1), "kurzes_segment_m": round(short_seg, 1),
                             "x": x, "y": y})
    return pd.DataFrame(rows)


def source_corners():
    """Every inner vertex of every source line: (STRtree of points, array of angles)."""
    points, angles = [], []
    paths = SOURCE_PATHS + [DETAILNETZ_PATH]
    for path in paths:
        if not path.exists():
            logging.warning(f"Source missing: {path}")
            continue
        frame = gpd.read_file(path).to_crs(CRS)
        for geometry in frame.geometry:
            for part in _parts(geometry):
                for x, y, angle, _, _ in vertex_angles(part):
                    points.append(shapely.Point(x, y))
                    angles.append(angle)
    logging.info(f"Source vertices: {len(points)}")
    return shapely.STRtree(points), np.asarray(angles)


def in_sources(kinks, tree, angles):
    """True where a source has the same corner (vertex within SOURCE_VERTEX_M, angle at most SOURCE_ANGLE_SLACK_DEG
    larger)."""
    flags = []
    for x, y, angle in zip(kinks["x"], kinks["y"], kinks["winkel_grad"]):
        near = tree.query(shapely.Point(x, y), predicate="dwithin", distance=SOURCE_VERTEX_M)
        flags.append(bool(len(near)) and bool((angles[near] <= angle + SOURCE_ANGLE_SLACK_DEG).any()))
    return np.asarray(flags, dtype=bool)


def kv_points(path):
    """(STRtree, list of (id, kind, created_by, created_at)) of all coordinates of the KV entries in `path`."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    points, meta = [], []

    def walk(value, info):
        if isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value):
            if 5 < value[0] < 20 and 45 < value[1] < 60:
                points.append(shapely.Point(value))
                meta.append(info)
        elif isinstance(value, list):
            for item in value:
                walk(item, info)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item, info)

    for entry in data.get("entries", []):
        entry_data = entry.get("data") or {}
        info = (entry.get("id"), entry_data.get("kind"), (entry.get("created_by") or {}).get("display_name"),
                entry.get("created_at"))
        walk(entry_data, info)
    projected = gpd.GeoSeries(points, crs=4326).to_crs(CRS).to_list()
    return shapely.STRtree(projected), projected, meta


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[3])
    parser.add_argument("--kv", help="KV read of the app (kv_entries.py --out), to name the nearest app entry")
    args = parser.parse_args()

    roh = gpd.read_file(ROH_PATH).to_crs(CRS)
    korrigiert = gpd.read_file(KORRIGIERT_PATH).to_crs(CRS)
    tree, angles = source_corners()

    kinks = find_kinks(korrigiert)
    raw_kinks = find_kinks(roh)
    logging.info(f"Kink vertices: {len(kinks)} in ren_netz_korrigiert, {len(raw_kinks)} in ren_netz_roh")
    original = in_sources(kinks, tree, angles)
    logging.info(f"Of these in the sources (real corners, left out): {int(original.sum())}")
    kinks = kinks[~original].reset_index(drop=True)

    raw_tree = shapely.STRtree([shapely.Point(x, y) for x, y in zip(raw_kinks["x"], raw_kinks["y"])])
    def in_raw(x, y):
        return len(raw_tree.query(shapely.Point(x, y), predicate="dwithin", distance=SAME_KINK_M)) > 0

    kinks["ursache"] = ["schritt1" if in_raw(x, y) else "schritt3" for x, y in zip(kinks["x"], kinks["y"])]

    kinks["kv_eintrag"] = None
    kinks["kv_art"] = None
    kinks["kv_erstellt_von"] = None
    kinks["kv_erstellt_am"] = None
    if args.kv:
        kv_tree, kv_geoms, kv_meta = kv_points(args.kv)
        for i, (x, y) in enumerate(zip(kinks["x"], kinks["y"])):
            near = kv_tree.query_nearest(shapely.Point(x, y), max_distance=KV_ENTRY_M)
            if len(near):
                entry_id, kind, who, when = kv_meta[int(near[0])]
                columns = ["kv_eintrag", "kv_art", "kv_erstellt_von", "kv_erstellt_am"]
                kinks.loc[i, columns] = [entry_id, kind, who, when]

    columns = ["element_nr", "strassenname", "quelle", "lage_korrigiert", "laenge_m"]
    attrs = korrigiert[[c for c in columns if c in korrigiert.columns]]
    kinks = kinks.join(attrs.drop(columns="element_nr"), on="label")
    points = gpd.GeoSeries([shapely.Point(x, y) for x, y in zip(kinks["x"], kinks["y"])], crs=CRS).to_crs(4326)
    kinks["lng"] = points.x.round(7)
    kinks["lat"] = points.y.round(7)
    kinks["tilda"] = [f"https://tilda-geo.de/regionen/infravelo?map=20/{lat}/{lng}" for lat, lng in
                      zip(kinks["lat"], kinks["lng"])]
    kinks = kinks.sort_values(["ursache", "winkel_grad"]).reset_index(drop=True)
    kinks.insert(0, "id", [f"knick-{i + 1:04d}" for i in range(len(kinks))])

    out_columns = ["id", "element_nr", "strassenname", "art", "ursache", "winkel_grad", "abstand_zum_ende_m",
                   "kurzes_segment_m", "quelle", "lage_korrigiert", "kv_eintrag", "kv_art", "kv_erstellt_von",
                   "kv_erstellt_am", "lng", "lat", "tilda"]
    out_columns = [c for c in out_columns if c in kinks.columns]
    kinks[out_columns].to_csv(CSV_PATH, index=False)

    point_frame = gpd.GeoDataFrame(kinks[out_columns].assign(objekt="knick"), geometry=points.to_list(), crs=4326)
    edges = korrigiert.loc[sorted(set(kinks["label"]))]
    edge_frame = gpd.GeoDataFrame({"element_nr": edges["element_nr"].to_list(), "objekt": "kante"},
                                  geometry=edges.geometry.to_list(), crs=CRS).to_crs(4326)
    pd.concat([point_frame, edge_frame], ignore_index=True).to_file(GEOJSON_PATH, driver="GeoJSON")

    logging.info(f"Kinks made by the pipeline: {len(kinks)} at {kinks['element_nr'].nunique()} edges "
                 f"{kinks.groupby(['ursache', 'art']).size().to_dict()}")
    logging.info(f"Written: {CSV_PATH}, {GEOJSON_PATH}")


if __name__ == "__main__":
    main()
