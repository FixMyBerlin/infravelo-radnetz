#!/usr/bin/env python3
"""
pruefliste.py
-------------
Reads the TILDA review list "Foto-Befahrung" (Production, region infravelo) and finds the ways it already covers.

The list is saved as GeoJSON into befahrungsbedarf/data/pruefliste_<date>.geojson, either as the download of the
list in TILDA (FeatureCollection, status in tilda_status) or as the answer of the MCP tool review_entries_list
({"featureCollection": ...}, status in status). Both work.

A way counts as covered when at least COVERED_MIN_SHARE of its length lies within COVERED_BUFFER_M of any entry,
whatever its status: "Ungeprüft", "Zu befahren" and "Erledigt / Obsolet" all mean the list knows the place. The
ways are compared on their street side (build.offset_to_side), like the lines of the list.
"""

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

# Lines of the list lie on the street side, the two sides of a street are about one street width apart. The buffer
# stays below that so the other side of the street does not count as covered. Measured on the run of 2026-10-09
# (README, "Abgleich mit der Prüfliste").
COVERED_BUFFER_M = 5
COVERED_MIN_SHARE = 0.5

GLOB = 'pruefliste_*.geojson'
STATUS_LABELS = {'OPEN': 'Ungeprüft', 'PROBLEM': 'Zu befahren', 'OK': 'Erledigt / Obsolet'}


def newest_list(data_dir: Path) -> Path | None:
    """Newest saved review list (the date in the file name sorts)."""
    paths = sorted(path for path in data_dir.glob(GLOB) if not path.name.startswith('pruefliste_wege_'))
    return paths[-1] if paths else None


def load_review_list(path: Path, crs: str) -> gpd.GeoDataFrame:
    """Entries of the review list with entry_id, status and source."""
    data = json.loads(path.read_text())
    collection = data.get('featureCollection', data)
    rows = []
    for feature in collection['features']:
        props = feature.get('properties') or {}
        rows.append({
            'entry_id': props.get('tilda_reviewEntryId', props.get('id', feature.get('id'))),
            'status': props.get('tilda_status', props.get('status')),
            'source': props.get('tilda_source', props.get('source')),
            'geometry': shapely.geometry.shape(feature['geometry']) if feature.get('geometry') else None,
        })
    entries = gpd.GeoDataFrame(pd.DataFrame(rows, columns=['entry_id', 'status', 'source', 'geometry']),
                               geometry='geometry', crs='EPSG:4326')
    return entries[entries.geometry.notna()].to_crs(crs).reset_index(drop=True)


def match_ways(ways: gpd.GeoDataFrame, entries: gpd.GeoDataFrame) -> pd.DataFrame:
    """
    Per way: share of its length near the list (anteil_pruefliste) and the status of the entry that covers most of
    it (pruefliste_status, empty when the way is not covered). Index as ways.
    """
    result = pd.DataFrame({'anteil_pruefliste': 0.0, 'pruefliste_status': None}, index=ways.index)
    if ways.empty or entries.empty:
        return result
    buffers = entries.geometry.buffer(COVERED_BUFFER_M).values
    way_pos, entry_pos = shapely.STRtree(buffers).query(ways.geometry.values, predicate='intersects')
    if len(way_pos) == 0:
        return result
    geoms = ways.geometry.values
    lengths = shapely.length(geoms)
    merged = pd.Series(buffers[entry_pos], index=way_pos).groupby(level=0).agg(shapely.union_all)
    share = shapely.length(shapely.intersection(geoms[merged.index], merged.values)) / lengths[merged.index]
    result.iloc[merged.index, result.columns.get_loc('anteil_pruefliste')] = share.round(2)
    # Status of the entry with the longest overlap
    overlap = shapely.length(shapely.intersection(geoms[way_pos], buffers[entry_pos]))
    pairs = pd.DataFrame({'way': way_pos, 'status': entries['status'].values[entry_pos], 'overlap': overlap})
    best = pairs.sort_values('overlap', ascending=False).drop_duplicates('way').set_index('way')['status']
    covered = result['anteil_pruefliste'].values >= COVERED_MIN_SHARE
    status = pd.Series(best.reindex(range(len(ways))).values, index=ways.index).map(STATUS_LABELS)
    result['pruefliste_status'] = pd.Series([label if is_covered and isinstance(label, str) else None
                                             for label, is_covered in zip(status, covered)],
                                            index=ways.index, dtype=object)
    return result
