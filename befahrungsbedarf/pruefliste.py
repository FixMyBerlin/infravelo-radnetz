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

Converted centerline tracks: cycle tracks mapped on the street centerline (cycleway:right=track) are derived ways
in TILDA (id like way/123/cycleway/right) with the centerline geometry and an offset to their street side. When a
mapper draws such a track as its own way, the derived way disappears and the new way lies a few metres beside the
line of the list, so it is no longer covered. match_converted finds these ways: a separately drawn way that runs
along a derived way of an earlier upload (data/pruefliste_wege_<date>.geojson, moved to its street side by the
caller) which is gone from the current export, whose street is in an entry of the list, and whose category is of
the same class. Such a way is no new place to photograph.
"""

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

# Lines of the list lie on the street side, the two sides of a street are about one street width apart. The buffer
# stays below that so the other side of the street does not count as covered; it finds all uploaded ways again
# (README, "Abgleich mit der Prüfliste").
COVERED_BUFFER_M = 5
COVERED_MIN_SHARE = 0.5

GLOB = 'pruefliste_*.geojson'
UPLOAD_WAYS_GLOB = 'pruefliste_wege_*.geojson'

# A drawn track lies up to a sidewalk width beyond the derived way on its street side
CONVERTED_BUFFER_M = 10
CONVERTED_MIN_SHARE = 0.5
# Categories that stand for the same kind of way; others must match exactly
CATEGORY_CLASSES = {
    'cycleway_adjoining': 'Radweg im Seitenraum',
    'cycleway_adjoiningOrIsolated': 'Radweg im Seitenraum',
    'footAndCyclewaySegregated_adjoining': 'Radweg im Seitenraum',
    'footAndCyclewaySegregated_adjoiningOrIsolated': 'Radweg im Seitenraum',
    'footAndCyclewayShared_adjoining': 'Radweg im Seitenraum',
    'footAndCyclewayShared_adjoiningOrIsolated': 'Radweg im Seitenraum',
    'footwayBicycleYes_adjoining': 'Gehweg, Rad frei',
    'footwayBicycleYes_adjoiningOrIsolated': 'Gehweg, Rad frei',
}
STATUS_LABELS = {'OPEN': 'Ungeprüft', 'PROBLEM': 'Zu befahren', 'OK': 'Erledigt / Obsolet'}


def newest_list(data_dir: Path) -> Path | None:
    """Newest saved review list (the date in the file name sorts)."""
    paths = sorted(set(data_dir.glob(GLOB)) - set(data_dir.glob(UPLOAD_WAYS_GLOB)))
    return paths[-1] if paths else None


def load_review_list(path: Path, crs: str) -> gpd.GeoDataFrame:
    """Entries of the review list with entry_id, status, source and osm_ids (";"-separated street ways)."""
    data = json.loads(path.read_text())
    collection = data.get('featureCollection', data)
    rows = []
    for feature in collection['features']:
        props = feature.get('properties') or {}
        rows.append({
            'entry_id': props.get('tilda_reviewEntryId', props.get('id', feature.get('id'))),
            'status': props.get('tilda_status', props.get('status')),
            'source': props.get('tilda_source', props.get('source')),
            'osm_ids': (props.get('data') or {}).get('osm_ids', props.get('osm_ids')),
            'geometry': shapely.geometry.shape(feature['geometry']) if feature.get('geometry') else None,
        })
    entries = gpd.GeoDataFrame(pd.DataFrame(rows, columns=['entry_id', 'status', 'source', 'osm_ids', 'geometry']),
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


def category_class(category) -> str | None:
    if not isinstance(category, str):
        return None
    return CATEGORY_CLASSES.get(category, category)


def load_upload_ways(data_dir: Path, crs: str) -> gpd.GeoDataFrame:
    """Ways of earlier uploads to the list (data/pruefliste_wege_<date>.geojson), newest first per id."""
    paths = sorted(data_dir.glob(UPLOAD_WAYS_GLOB), reverse=True)
    if not paths:
        return gpd.GeoDataFrame(columns=['id', 'osm_id', 'category', 'offset', 'geometry'], geometry='geometry',
                                crs=crs)
    frames = [gpd.read_file(path, columns=['id', 'osm_id', 'category', 'offset']).to_crs(crs) for path in paths]
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=crs).drop_duplicates('id')


def match_converted(ways: gpd.GeoDataFrame, upload_ways: gpd.GeoDataFrame, entries: gpd.GeoDataFrame,
                    current_ids: set) -> pd.Series:
    """
    Per way the reason why it is a converted centerline track of an entry (see module docstring), else None.
    ways: candidate ways on their street side, with id and category. upload_ways: on their street side.
    current_ids: ids of all ways in the current export. Index as ways.
    """
    result = pd.Series([None] * len(ways), index=ways.index, dtype=object)
    entries_by_osm_id = {}
    for entry_id, status, osm_ids in zip(entries['entry_id'], entries['status'], entries['osm_ids']):
        # Entries drawn by hand have no osm_ids
        for osm_id in (osm_ids if isinstance(osm_ids, str) else '').split(';'):
            if osm_id.strip().isdigit():
                label = f'{entry_id} ({STATUS_LABELS.get(status, status)})'
                entries_by_osm_id.setdefault(int(osm_id), []).append(label)
    derived = upload_ways[(upload_ways['id'].str.count('/') == 3) & ~upload_ways['id'].isin(current_ids)]
    derived = derived[derived['osm_id'].astype(int).isin(entries_by_osm_id)].reset_index(drop=True)
    drawn = ways['id'].str.count('/') == 1
    if derived.empty or not drawn.any():
        return result
    candidates = ways[drawn]
    geoms = candidates.geometry.values
    buffers = derived.geometry.buffer(CONVERTED_BUFFER_M).values
    way_pos, ref_pos = shapely.STRtree(buffers).query(geoms, predicate='intersects')
    if len(way_pos) == 0:
        return result
    merged = pd.Series(buffers[ref_pos], index=way_pos).groupby(level=0).agg(shapely.union_all)
    share = shapely.length(shapely.intersection(geoms[merged.index], merged.values)) / shapely.length(
        geoms[merged.index])
    overlap = shapely.length(shapely.intersection(geoms[way_pos], buffers[ref_pos]))
    best = (pd.DataFrame({'way': way_pos, 'ref': ref_pos, 'overlap': overlap})
            .sort_values('overlap', ascending=False).drop_duplicates('way').set_index('way')['ref'])
    for pos, way_share in zip(merged.index, share):
        ref = derived.iloc[best[pos]]
        category = candidates['category'].iloc[pos]
        if way_share < CONVERTED_MIN_SHARE or category_class(category) is None:
            continue
        if category_class(category) != category_class(ref['category']):
            continue
        result[candidates.index[pos]] = (
            f"Separat gezeichnet ({category}), vorher abgeleitet aus der Mittellinie als {ref['id']} "
            f"({ref['category']}), Eintrag {', '.join(entries_by_osm_id[int(ref['osm_id'])])}")
    return result
