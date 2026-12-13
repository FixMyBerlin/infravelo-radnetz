#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_district_extensions.py
--------------------------------------------------------------------
Builds data/Berlin Bezirke Zusatzflächen.gpkg from data/Berlin Bezirke.gpkg: the ring of RING_M around Berlin,
split onto the districts. A point of the ring belongs to the district whose part of the Berlin boundary is nearest
(Voronoi split of points along the outer boundary). The file holds only these areas outside Berlin, one per
district with an outer boundary (columns gem and name), not the districts themselves: inside Berlin the official
file applies, so no inner boundary is stored twice.

Together with the official districts the areas do not overlap, cover Berlin plus the ring without gaps, and every
district plus its area is one contiguous area (exclaves such as Steinstücken stay with their district).

The file is checked in; run this script only when data/Berlin Bezirke.gpkg or RING_M changes.
processing/helpers/district_assignment.py reads it for edges and nodes outside the official district boundary
(ren-network/merge_networks.py, processing/start_aggregation.py, knotenpunkte/build_knotenpunkte.py,
netzanpassungen/apply_app_result.py).

Usage (repo root):
    .venv/bin/python data/build_district_extensions.py
"""

import logging
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import MultiPoint

ROOT = Path(__file__).resolve().parent.parent
DISTRICTS_PATH = ROOT / "data" / "Berlin Bezirke.gpkg"
EXTENSIONS_PATH = ROOT / "data" / "Berlin Bezirke Zusatzflächen.gpkg"
EXTENSIONS_LAYER = "bezirke_zusatzflaechen"
RING_M = 10_000
# Spacing of the sample points along the outer boundary; finer than any boundary detail that matters here
SAMPLE_M = 20
# A district's part of the outer boundary: its boundary within this distance of the Berlin boundary
BOUNDARY_TOLERANCE_M = 0.5
GRID_M = 0.001


def outer_boundary_points(districts, berlin):
    """Sample points along the Berlin boundary, each labelled with the district it belongs to."""
    berlin_boundary = berlin.boundary.buffer(BOUNDARY_TOLERANCE_M)
    coords, labels = [], []
    seen = set()
    for index, geometry in districts.geometry.items():
        part = geometry.boundary.intersection(berlin_boundary)
        for line in getattr(part, "geoms", [part]):
            if line.is_empty or line.geom_type not in ("LineString", "LinearRing"):
                continue
            dense = shapely.segmentize(line, SAMPLE_M)
            for xy in dense.coords:
                key = (round(xy[0], 2), round(xy[1], 2))
                if key in seen:  # shared corner points of two districts: first one wins
                    continue
                seen.add(key)
                coords.append(xy)
                labels.append(index)
    return coords, labels


def split_ring(districts, berlin, ring):
    """The ring split onto the districts by nearest outer boundary: Series index -> polygon."""
    coords, labels = outer_boundary_points(districts, berlin)
    cells = shapely.voronoi_polygons(MultiPoint(coords), extend_to=ring.envelope.buffer(RING_M), ordered=True)
    cells = gpd.GeoSeries(list(cells.geoms), crs=districts.crs)
    parts = gpd.GeoDataFrame({"district": labels}, geometry=cells).dissolve("district").geometry
    return parts.intersection(ring)


def make_contiguous(districts, parts):
    """Pieces of a ring part that do not touch their district go to the neighbouring district with the longest
    shared border, so every extended district stays one area."""
    pieces = []
    for index, geometry in parts.items():
        for polygon in getattr(geometry, "geoms", [geometry]):
            if not polygon.is_empty and polygon.area > 0:
                pieces.append({"district": index, "geometry": polygon})
    pieces = gpd.GeoDataFrame(pieces, crs=districts.crs)
    touch = districts.geometry.buffer(BOUNDARY_TOLERANCE_M)
    attached = pieces.apply(lambda row: row.geometry.intersects(touch[row.district]), axis=1)
    for position in pieces.index[~attached]:
        piece = pieces.geometry[position]
        others = pieces[attached & (pieces.index != position)]
        shared = others.geometry.buffer(BOUNDARY_TOLERANCE_M).intersection(piece.boundary).length
        if shared.max() > 0:
            pieces.at[position, "district"] = others.loc[shared.idxmax(), "district"]
            logging.info(f"Ring piece of {piece.area / 1e6:.3f} km² moved to district index "
                         f"{pieces.at[position, 'district']}")
    return pieces.dissolve("district").geometry.reindex(districts.index)


def build(districts, ring_m=RING_M):
    """The ring areas as a GeoDataFrame with the columns of the districts, one row per district that borders the ring."""
    berlin = shapely.set_precision(districts.union_all(), GRID_M)
    ring = berlin.buffer(ring_m).difference(berlin)
    parts = make_contiguous(districts, split_ring(districts, berlin, ring))
    # The text columns of each district (number, name, delivery: processing/helpers/bezirke.py) come along
    extensions = districts.drop(columns=districts.geometry.name).copy()
    extensions["geometry"] = [None if part is None else shapely.set_precision(part, GRID_M) for part in parts]
    extensions = gpd.GeoDataFrame(extensions, geometry="geometry", crs=districts.crs)
    return extensions[extensions.geometry.notna() & ~extensions.geometry.is_empty].reset_index(drop=True)


def check(districts, extensions, ring_m=RING_M):
    """Stops when the areas overlap each other or Berlin, leave gaps, or a district plus its area falls apart."""
    berlin = districts.union_all()
    target = berlin.buffer(ring_m).area - berlin.area
    covered = extensions.union_all().area
    errors = []
    if abs(covered - target) > 1e-6 * target:
        errors.append(f"ring covered {covered / 1e6:.3f} km² instead of {target / 1e6:.3f} km²")
    if extensions.area.sum() - covered > 1.0:
        errors.append(f"areas overlap by {extensions.area.sum() - covered:.1f} m²")
    if extensions.intersection(berlin).area.sum() > 1.0:
        errors.append("areas reach into Berlin")
    by_gem = dict(zip(extensions["gem"], extensions.geometry))
    for gem, geometry in zip(districts["gem"], districts.geometry):
        if gem not in by_gem:
            continue
        whole = shapely.union(shapely.set_precision(geometry, GRID_M), by_gem[gem]).buffer(GRID_M)
        count = len(getattr(whole, "geoms", [whole]))
        if count > 1:
            errors.append(f"district {gem} with its area has {count} parts")
    if errors:
        raise SystemExit("District extensions invalid: " + "; ".join(errors))


def main():
    logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    districts = gpd.read_file(DISTRICTS_PATH)
    extensions = build(districts)
    check(districts, extensions)
    EXTENSIONS_PATH.unlink(missing_ok=True)
    extensions.to_file(EXTENSIONS_PATH, driver="GPKG", layer=EXTENSIONS_LAYER)
    areas = pd.Series(extensions.area.values / 1e6, index=extensions["gem"]).round(1).to_dict()
    logging.info(f"Written: {EXTENSIONS_PATH} (ring {RING_M} m), km² per district: {areas}")


if __name__ == "__main__":
    main()
