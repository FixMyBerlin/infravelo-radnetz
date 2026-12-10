#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_parallel_edges.py
--------------------------------------------------------------------
Finds edges of the finished REN+ network that map the same way twice: two edges (not excluded) that lie on
each other. It changes nothing and only warns; the exit code is 0 unless the network cannot be read.

A pair is a hit when
- the two lines are at most DUPLICATE_DISTANCE_M apart everywhere (Hausdorff distance), or
- at least MIN_SHARE of the shorter edge, and at least MIN_OVERLAP_M, lies within OVERLAP_DISTANCE_M of the other, or
- the edges come from different source networks (no source of `netz_quellen` in common), both are at least
  CORRIDOR_MIN_LENGTH_M long, and each lies to at least MIN_SHARE within CORRIDOR_DISTANCE_M of the other: the same
  path drawn twice by two sources, e.g. a Radschnellverbindung line up to 23 m beside the Radverkehrsnetz edge
  (Neukölln, 50490012_0218.01). Two carriageways of one street mostly share their sources and stay out.
The rule is the same as in the queue „Parallele Kanten“ of the app (infravelo-apps, netzanpassungen/src/network/
parallel.ts), where a person decides each pair.

`ursache` names the likely cause from `quelle` of both edges:
- gezeichnet_auf_vorhandener_kante: an edge drawn in the app (new_edge, step 3) lies on an edge that is already
  in the network. Fix: delete the drawn edge in the app, or assign the route to the existing edge.
- detailnetz_doppelt_aufgenommen: the same stretch of a Detailnetz edge was taken in twice (step 2/3), e.g. by
  two route assignments with slightly different ends.
- detailnetz_auf_vorhandener_kante: a Detailnetz stretch was taken in (step 2/3) where a REN+ edge already lies.
- quellnetze_ueberlappend: both edges come from step 1. Two source networks (Radverkehrsnetz, Hauptstraßennetz,
  Radschnellverbindungen) cover the same street with a different cut into edges, step 1 did not merge them,
  and step 3 cut the longer one at the nodes of the shorter one into identical pieces.

INPUT:  ren-network/output/ren_netz.gpkg (step 3)
OUTPUT: ren-network/output/parallele_kanten.csv (one row per pair, empty when there is none)

    .venv/bin/python netzanpassungen/check_parallel_edges.py
    .venv/bin/python netzanpassungen/check_parallel_edges.py --netz <file>.gpkg --out <file>.csv
"""

import argparse
import logging
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ROOT = Path(__file__).resolve().parent.parent
NETWORK_PATH = ROOT / "ren-network" / "output" / "ren_netz.gpkg"
CSV_PATH = ROOT / "ren-network" / "output" / "parallele_kanten.csv"

DUPLICATE_DISTANCE_M = 5.0
OVERLAP_DISTANCE_M = 12.0
MIN_SHARE = 0.8
MIN_OVERLAP_M = 20.0
CORRIDOR_DISTANCE_M = 25.0
CORRIDOR_MIN_LENGTH_M = 30.0
END_NODE_TOLERANCE_M = 1.0

EDGE_COLUMNS = ["lfd_nr", "element_nr", "quelle", "netz_quellen", "radverkehrsnetz", "routen_fernradweg", "eintrag_ids"]


def cause(quelle_a, quelle_b):
    """Likely cause of a pair from the `quelle` of both edges."""
    sources = {str(quelle_a), str(quelle_b)}
    if "neu_gezeichnet" in sources:
        return "gezeichnet_auf_vorhandener_kante"
    detail = [value.startswith("detailnetz") for value in (str(quelle_a), str(quelle_b))]
    if all(detail):
        return "detailnetz_doppelt_aufgenommen"
    if any(detail):
        return "detailnetz_auf_vorhandener_kante"
    return "quellnetze_ueberlappend"


def end_points(geometry):
    """First and last point of a (multi)line."""
    lines = list(geometry.geoms) if geometry.geom_type == "MultiLineString" else [geometry]
    return shapely.Point(lines[0].coords[0]), shapely.Point(lines[-1].coords[-1])


def same_end_nodes(a, b):
    """True when both ends of a meet both ends of b (either direction)."""
    a1, a2 = end_points(a)
    b1, b2 = end_points(b)
    tolerance = END_NODE_TOLERANCE_M
    return ((a1.distance(b1) <= tolerance and a2.distance(b2) <= tolerance)
            or (a1.distance(b2) <= tolerance and a2.distance(b1) <= tolerance))


def different_sources(quellen_a, quellen_b):
    """True when both edges name their source networks (`netz_quellen`) and have none in common."""
    def sources(value):
        return {part.strip() for part in str(value or "").split(";") if part.strip() and str(value) != "nan"}
    a, b = sources(quellen_a), sources(quellen_b)
    return bool(a) and bool(b) and not (a & b)


def find_pairs(network):
    """Pairs of edges lying on each other, as a table (empty when there is none)."""
    network = network.reset_index(drop=True)
    if "ausgeschlossen" in network.columns:
        network = network[network["ausgeschlossen"] != "ja"].reset_index(drop=True)
    geometries = network.geometry.values
    lengths = shapely.length(geometries)
    buffers = shapely.buffer(geometries, OVERLAP_DISTANCE_M)
    corridors = shapely.buffer(geometries, CORRIDOR_DISTANCE_M)
    sources = network["netz_quellen"].tolist() if "netz_quellen" in network.columns else [None] * len(network)
    left, right = shapely.STRtree(corridors).query(geometries, predicate="intersects")
    keep = left < right
    left, right = left[keep], right[keep]

    rows = []
    for a, b in zip(left, right):
        hausdorff = shapely.hausdorff_distance(geometries[a], geometries[b])
        on_b = shapely.length(shapely.intersection(geometries[a], buffers[b]))
        on_a = shapely.length(shapely.intersection(geometries[b], buffers[a]))
        shorter, overlap = (a, on_b) if lengths[a] <= lengths[b] else (b, on_a)
        share = overlap / lengths[shorter] if lengths[shorter] > 0 else 0.0
        near = share >= MIN_SHARE and overlap >= MIN_OVERLAP_M
        corridor = (min(lengths[a], lengths[b]) >= CORRIDOR_MIN_LENGTH_M and different_sources(sources[a], sources[b])
                    and shapely.length(shapely.intersection(geometries[a], corridors[b])) >= MIN_SHARE * lengths[a]
                    and shapely.length(shapely.intersection(geometries[b], corridors[a])) >= MIN_SHARE * lengths[b])
        if hausdorff > DUPLICATE_DISTANCE_M and not near and not corridor:
            continue
        middle = shapely.intersection(geometries[shorter], buffers[a if shorter == b else b])
        point = gpd.GeoSeries([middle.interpolate(0.5, normalized=True) if not middle.is_empty
                               else geometries[shorter].interpolate(0.5, normalized=True)],
                              crs=network.crs).to_crs("EPSG:4326").iloc[0]
        edge_a, edge_b = network.iloc[a], network.iloc[b]
        rows.append({
            "ursache": cause(edge_a.get("quelle"), edge_b.get("quelle")),
            **{f"{column}_a": edge_a.get(column) for column in EDGE_COLUMNS},
            **{f"{column}_b": edge_b.get(column) for column in EDGE_COLUMNS},
            "laenge_a_m": round(float(lengths[a]), 1),
            "laenge_b_m": round(float(lengths[b]), 1),
            "ueberlappung_m": round(float(overlap), 1),
            "anteil_kuerzere": round(float(share), 2),
            "abstand_max_m": round(float(hausdorff), 1),
            "gleiche_endknoten": "ja" if same_end_nodes(geometries[a], geometries[b]) else "nein",
            "lat": round(point.y, 6),
            "lng": round(point.x, 6),
        })
    columns = (["ursache"] + [f"{column}_a" for column in EDGE_COLUMNS] + [f"{column}_b" for column in EDGE_COLUMNS]
               + ["laenge_a_m", "laenge_b_m", "ueberlappung_m", "anteil_kuerzere", "abstand_max_m",
                  "gleiche_endknoten", "lat", "lng"])
    return pd.DataFrame(rows, columns=columns).sort_values(["ursache", "ueberlappung_m"], ascending=[True, False])


def run(network_path=NETWORK_PATH, csv_path=CSV_PATH):
    """Checks the network, writes the CSV and logs a warning per cause. Returns the table."""
    pairs = find_pairs(gpd.read_file(network_path))
    pairs.to_csv(csv_path, index=False)
    if pairs.empty:
        logging.info(f"No parallel or duplicate edges in {Path(network_path).name}")
        return pairs
    for name, group in pairs.groupby("ursache"):
        logging.warning(f"{name}: {len(group)} pairs, {group['ueberlappung_m'].sum() / 1000:.1f} km")
    logging.warning(f"{len(pairs)} pairs of parallel or duplicate edges in {Path(network_path).name}, "
                    f"see {csv_path}")
    return pairs


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--netz", type=Path, default=NETWORK_PATH)
    parser.add_argument("--out", type=Path, default=CSV_PATH)
    args = parser.parse_args()
    run(args.netz, args.out)


if __name__ == "__main__":
    sys.exit(main())
