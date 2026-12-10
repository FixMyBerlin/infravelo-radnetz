#!/usr/bin/env python3
"""
pruefliste.py
-------------
Reads the TILDA review list "Foto-Befahrung" (Production, region infravelo) and finds the ways it already covers.

download_pruefliste.py saves the list as befahrungsbedarf/data/pruefliste.geojson, the answer of the MCP tool
review_entries_list ({"featureCollection": ...}, status in status). The download of the list in the TILDA UI
(FeatureCollection, status in tilda_status) works as well.

A way counts as covered when at least COVERED_MIN_SHARE of its length lies within COVERED_BUFFER_M of any entry,
whatever its status: "Ungeprüft", "Zu befahren" and "Erledigt / Obsolet" all mean the list knows the place. The
ways are compared on their street side (build.offset_to_side), like the lines of the list.

Converted centerline tracks: cycle tracks mapped on the street centerline (cycleway:right=track) are derived ways
in TILDA (id like way/123/cycleway/right) with the centerline geometry and an offset to their street side; the line
of the list lies on that side. When a mapper draws such a track as its own way, the derived way disappears and the
new way lies a few metres beside the line, so it is no longer covered. match_converted finds these ways: a
separately drawn way of a side-path class that runs along an entry, where the current export has no derived way on
that street side any more. Such a way is no new place to photograph.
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

LIST_PATH = Path(__file__).resolve().parent / 'data' / 'pruefliste.geojson'

# A drawn track lies up to a sidewalk width beyond the line of the list and the derived way on its street side
CONVERTED_BUFFER_M = 10
CONVERTED_MIN_SHARE = 0.5
# Side-path categories a derived centerline way can turn into when it is drawn as its own way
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
    return CATEGORY_CLASSES.get(category) if isinstance(category, str) else None


def share_near(geometries, lines) -> tuple:
    """Per geometry the length share within CONVERTED_BUFFER_M of the lines and the position of the closest line."""
    share = pd.Series(0.0, index=range(len(geometries)))
    best = pd.Series(-1, index=range(len(geometries)))
    if len(lines) == 0 or len(geometries) == 0:
        return share, best
    buffers = shapely.buffer(lines, CONVERTED_BUFFER_M)
    way_pos, line_pos = shapely.STRtree(buffers).query(geometries, predicate='intersects')
    if len(way_pos) == 0:
        return share, best
    merged = pd.Series(buffers[line_pos], index=way_pos).groupby(level=0).agg(shapely.union_all)
    share[merged.index] = shapely.length(shapely.intersection(geometries[merged.index], merged.values)) / \
        shapely.length(geometries[merged.index])
    overlap = shapely.length(shapely.intersection(geometries[way_pos], buffers[line_pos]))
    pairs = pd.DataFrame({'way': way_pos, 'line': line_pos, 'overlap': overlap})
    best[:] = pairs.sort_values('overlap', ascending=False).drop_duplicates('way').set_index('way')['line'] \
        .reindex(range(len(geometries))).fillna(-1).astype(int).values
    return share, best


def match_converted(ways: gpd.GeoDataFrame, derived: gpd.GeoDataFrame, entries: gpd.GeoDataFrame) -> pd.Series:
    """
    Per way the reason why it is a converted centerline track of an entry (see module docstring), else None.
    ways: candidate ways on their street side, with id and category. derived: the derived ways of the current
    export on their street side. Index as ways.
    """
    result = pd.Series([None] * len(ways), index=ways.index, dtype=object)
    drawn = (ways['id'].str.count('/') == 1) & ways['category'].map(category_class).notna()
    with_streets = entries[entries['osm_ids'].map(lambda value: isinstance(value, str) and value != '')]
    if not drawn.any() or with_streets.empty:
        return result
    candidates = ways[drawn]
    geoms = candidates.geometry.values
    entry_share, entry_best = share_near(geoms, with_streets.geometry.values)
    derived_share, _ = share_near(geoms, derived.geometry.values)
    for pos in range(len(candidates)):
        if entry_share[pos] < CONVERTED_MIN_SHARE or derived_share[pos] >= CONVERTED_MIN_SHARE:
            continue
        entry = with_streets.iloc[entry_best[pos]]
        status = STATUS_LABELS.get(entry['status'], entry['status'])
        result[candidates.index[pos]] = (
            f"Separat gezeichnet ({candidates['category'].iloc[pos]}) neben Eintrag {entry['entry_id']} ({status}); "
            f"an dieser Straßenseite gibt es keinen abgeleiteten Mittellinien-Radweg mehr")
    return result
