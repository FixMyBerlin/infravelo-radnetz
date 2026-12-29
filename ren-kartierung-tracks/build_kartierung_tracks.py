#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_kartierung_tracks.py
--------------------------------------------------------------------
Extrahiert aus den TILDA-Bikelanes die Radwege im Seitenraum, die in OSM an der
Straßen-Mittellinie erfasst sind (z. B. cycleway:right=track) und entlang des
REN+-Netzes liegen. Ergebnis ist die Liste für den TILDA-Datensatz
"infravelo-ren-kartierung-tracks" und für den Editor, in dem diese Radwege
separat nachgezeichnet werden.

TILDA leitet für solche Radwege eine eigene Geometrie aus der Straße ab
("Transformierte Geometrie" im Inspektor). Erkennbar sind sie am Attribut
'prefix' (cycleway bzw. sidewalk). Die Geometrie liegt auf der Mittellinie und
wird hier um das Attribut 'offset' (halbe Straßenbreite, + links / - rechts)
zur Seite versetzt, so wie es der TILDA-Kartenstil visuell macht.

Ablauf:
1. Bikelanes auf transformierte Geometrien mit Track-Kategorie filtern
2. Auf Wege entlang des Netzes filtern (Puffer, Mindestanteil im Puffer)
3. Nach Verbundenheit gruppieren (gemeinsame Endpunkte der Mittellinien)
4. Geometrie versetzen und vereinfachen
5. Bearbeitungsstand und Editor-Link ergänzen, GeoJSON und Kennzahlen schreiben

INPUT:
- processing/data-raw-tilda/bikelanes.fgb (TILDA-Export "bikelanes", data/download_tilda.sh processing)
- ../ren-network/output/ren_netz_korrigiert.gpkg (Layer: ren_netz; step 3, netzanpassungen/apply_app_result.py;
  the corrected network the Mapper works on)

OUTPUT:
- output/kartierung_tracks.geojson (alle Attribute, zur Vorschau)
- output/kartierung_tracks_pruefliste.geojson (schlanke Fassung; Quelle des TILDA-Datensatzes)
- output/kartierung_tracks_stats.json
"""

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR.parent / 'bearbeitungsstand'))
sys.path.append(str(BASE_DIR.parent / 'processing'))

from helpers.traffic_signs import has_pflicht_sign  # noqa: E402
from load_status import STATUS_DONE, add_status  # noqa: E402

BIKELANES_PATH = BASE_DIR.parent / 'processing' / 'data-raw-tilda' / 'bikelanes.fgb'
NETWORK_PATH = BASE_DIR.parent / 'ren-network' / 'output' / 'ren_netz_korrigiert.gpkg'
OUTPUT_DIR = BASE_DIR / 'output'

CRS_METRIC = 'EPSG:25833'
CRS_OUTPUT = 'EPSG:4326'

# An der Mittellinie erfasste Radwege im Seitenraum (cycleway:*=track)
TRACK_CATEGORIES = {
    'cycleway_adjoining',
    'footAndCyclewaySegregated_adjoining',
    'footAndCyclewayShared_adjoining',
}
# An der Mittellinie erfasste Gehwege (sidewalk:*:bicycle=yes), nur mit Verkehrszeichen
SIDEWALK_CATEGORIES = {
    'footwayBicycleYes_adjoining',
    'footAndCyclewayShared_adjoining',
}

# Busspur mit Radfreigabe schlägt unbeschilderten Radweg (wie im Abgleich 2025):
# Liegt auf derselben Seite desselben OSM-Wegs eine Busspur mit Radfreigabe und
# hat der Radweg kein Z 237, 240 oder 241, muss er nicht nachgezeichnet werden.
BUS_LANE_PREFIX = 'sharedBusLane'
BUS_LANE_LOSER_PREFIXES = ('cycleway_adjoining', 'footAndCyclewayShared', 'footAndCyclewaySegregated')

# Attribute der schlanken Fassung (Prüfliste und TILDA-Datensatz)
REVIEW_PROPERTIES = ['name', 'category', 'side', 'traffic_sign', 'width', 'group',
                     'bearbeitungsstand', 'erledigt_von', 'erledigt_am']

# iD-Variante, mit der die Wege bearbeitet werden: Maske des Kartierungsnetzes
# und die Wege dieses Datensatzes als Datenebenen, Voreinstellung "track"
EDITOR_URL = (
    'https://radnetz-mapping.netlify.app/'
    '#disable_features=address_points,building_parts,indoor,boundaries,water,pistes,aerialways,power'
    '&notes=tilda&map={zoom}/{lat:.5f}/{lon:.5f}&background=Berlin-2026'
    '&data_layers=https://tilda-geo.de/api/uploads/infravelo-ren-netz-kartierung-mask.pmtiles'
    '%7CMaske%7Cff26d4%7C%7Co'
    '%3Bhttps://tilda-geo.de/api/uploads/infravelo-ren-kartierung-tracks.pmtiles'
    '%7CTrack%7Cffc400%7C%7C%7Ctrack'
    '&readonly_features=points,buildings,landuse,rail,past_future,others'
    '&id={way_ids}'
)
EDITOR_ZOOM = 19

logging.basicConfig(stream=sys.stdout, level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')


def filter_centerline_tracks(bikelanes: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Behält nur transformierte Geometrien, die einen Radweg im Seitenraum beschreiben."""
    has_traffic_sign = bikelanes['traffic_sign'].notna() & (bikelanes['traffic_sign'] != 'none')
    is_track = (bikelanes['prefix'] == 'cycleway') & bikelanes['category'].isin(TRACK_CATEGORIES)
    is_signed_sidewalk = (
        (bikelanes['prefix'] == 'sidewalk')
        & bikelanes['category'].isin(SIDEWALK_CATEGORIES)
        & has_traffic_sign
    )
    tracks = bikelanes[is_track | is_signed_sidewalk].copy()
    # Die Seite steht nur in der id, z. B. way/4068011/cycleway/left
    tracks['side'] = tracks['id'].str.split('/').str[-1]

    bus_lanes = bikelanes[bikelanes['category'].fillna('').str.startswith(BUS_LANE_PREFIX)]
    bus_sides = set(zip(bus_lanes['osm_id'], bus_lanes['id'].str.split('/').str[-1]))
    signs = zip(tracks['traffic_sign'], tracks['traffic_sign_forward'], tracks['traffic_sign_backward'])
    unsigned = pd.Series([not has_pflicht_sign(*values) for values in signs], index=tracks.index)
    beside_bus_lane = (
        tracks['category'].str.startswith(BUS_LANE_LOSER_PREFIXES) & unsigned
        & pd.Series(list(zip(tracks['osm_id'], tracks['side'])), index=tracks.index).isin(bus_sides)
    )
    logging.info(f"{beside_bus_lane.sum()} unbeschilderte Radwege neben einer Busspur mit Radfreigabe entfallen")
    tracks = tracks[~beside_bus_lane]
    # Sind auf einer Seite Radweg und Gehweg erfasst, reicht eine Linie: beide werden
    # in einem Schritt bearbeitet. 'cycleway' sortiert vor 'sidewalk' und bleibt.
    tracks = tracks.sort_values('prefix').drop_duplicates(['osm_id', 'side'])
    logging.info(f"{len(tracks)} transformierte Track-Geometrien in ganz Berlin")
    return tracks


def filter_along_network(tracks: gpd.GeoDataFrame, network: gpd.GeoDataFrame,
                         buffer_m: float, min_share: float) -> gpd.GeoDataFrame:
    """Behält Wege, die zu mindestens min_share ihrer Länge im Puffer um das Netz liegen."""
    network_buffer = network.geometry.buffer(buffer_m).union_all()
    shapely.prepare(network_buffer)
    candidates = tracks[tracks.intersects(network_buffer)]
    share = candidates.geometry.intersection(network_buffer).length / candidates.length
    along = candidates[share >= min_share].copy()
    logging.info(f"{len(along)} davon entlang des Netzes "
                 f"(Puffer {buffer_m} m, Mindestanteil {min_share})")
    return along


def assign_groups(tracks: gpd.GeoDataFrame) -> pd.Series:
    """
    Gruppiert Wege mit gleichem Straßennamen, die über gemeinsame Endpunkte der
    Mittellinie zusammenhängen. Linke und rechte Seite derselben Straße landen so in
    derselben Gruppe. Ohne den Straßennamen würden ganze Straßenzüge über Kreuzungen
    hinweg zu Gruppen von vielen Kilometern zusammenwachsen.
    Die Gruppen sind nach Länge absteigend nummeriert.
    """
    parent: dict = {}

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    endpoints = []
    for geometry, name in zip(tracks.geometry, tracks['name'].fillna('')):
        start, end = geometry.coords[0], geometry.coords[-1]
        # Auf Dezimeter runden, damit identische OSM-Knoten sicher zusammenfallen
        nodes = ((name, round(start[0], 1), round(start[1], 1)),
                 (name, round(end[0], 1), round(end[1], 1)))
        for node in nodes:
            parent.setdefault(node, node)
        parent[find(nodes[0])] = find(nodes[1])
        endpoints.append(nodes[0])

    roots = pd.Series([find(node) for node in endpoints], index=tracks.index)
    length_per_root = tracks.length.groupby(roots).sum().sort_values(ascending=False)
    group_number = {root: number for number, root in enumerate(length_per_root.index, start=1)}
    return roots.map(group_number)


def offset_geometry(geometry, offset: float, side: str, simplify_m: float):
    """
    Versetzt die Mittellinie um offset (+ links / - rechts in OSM-Richtung) und vereinfacht sie.
    Linke Seiten werden umgedreht, damit die Linie in Fahrtrichtung (Rechtsverkehr) läuft.
    Schlägt das Versetzen fehl (z. B. bei engen Schleifen), bleibt die Mittellinie erhalten.
    """
    moved = shapely.simplify(geometry, simplify_m).offset_curve(offset, join_style='mitre')
    if moved.is_empty or moved.geom_type != 'LineString':
        moved = geometry
    moved = shapely.simplify(moved, simplify_m)
    return moved.reverse() if side == 'left' else moved


def editor_url(members: gpd.GeoDataFrame) -> str:
    """Link in den Editor: Karte auf der Mitte des längsten Wegs, alle Wege der Gruppe ausgewählt."""
    longest = max(members.geometry, key=lambda geometry: geometry.length)
    center = longest.interpolate(0.5, normalized=True)
    way_ids = ','.join(f"w{osm_id}" for osm_id in sorted(members['osm_id'].unique()))
    return EDITOR_URL.format(zoom=EDITOR_ZOOM, lat=center.y, lon=center.x, way_ids=way_ids)


def write_stats(tracks: gpd.GeoDataFrame, length_km: pd.Series, path: Path, data_updated_at: str):
    """Schreibt Kennzahlen zu Anzahl und Länge je Kategorie sowie zu den Gruppen."""
    per_category = (
        pd.DataFrame({'category': tracks['category'], 'km': length_km})
        .groupby('category')['km'].agg(['size', 'sum'])
    )
    km_per_group = length_km.groupby(tracks['group']).sum()
    stats = {
        'erstellt_am': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'tilda_export_vom': data_updated_at,
        'wege': len(tracks),
        'km': round(float(length_km.sum()), 1),
        'gruppen': int(tracks['group'].nunique()),
        'laengste_gruppe_km': round(float(km_per_group.max()), 1),
        'gruppen_median_km': round(float(km_per_group.median()), 2),
        'kategorien': {
            category: {'wege': int(row['size']), 'km': round(float(row['sum']), 1)}
            for category, row in per_category.iterrows()
        },
    }
    path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    logging.info(json.dumps(stats, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--buffer', type=float, default=25,
                        help='Puffer um das Netz in Metern (Standard: 25)')
    parser.add_argument('--min-share', type=float, default=0.5,
                        help='Mindestanteil der Weglänge im Puffer (Standard: 0.5)')
    parser.add_argument('--simplify', type=float, default=1.0,
                        help='Toleranz der Vereinfachung in Metern (Standard: 1.0)')
    args = parser.parse_args()

    logging.info(f"Lade {BIKELANES_PATH.name} und {NETWORK_PATH.name}")
    bikelanes = gpd.read_file(BIKELANES_PATH).to_crs(CRS_METRIC)
    network = gpd.read_file(NETWORK_PATH).to_crs(CRS_METRIC)
    # Kartierungs-Netz: Kanten, die 2025 schon bearbeitet wurden oder in der App ausgeschlossen sind, entfallen
    network = network[(network['bearbeitet_2025'] != 'ja') & (network['ausgeschlossen'] != 'ja')]

    tracks = filter_centerline_tracks(bikelanes)
    tracks = filter_along_network(tracks, network, args.buffer, args.min_share)
    tracks['group'] = assign_groups(tracks)
    # Länge der Mittellinie, vor dem Versetzen
    length_km = tracks.length / 1000

    tracks['geometry'] = [
        offset_geometry(geometry, offset, side, args.simplify)
        for geometry, offset, side in zip(tracks.geometry, tracks['offset'], tracks['side'])
    ]
    tracks = tracks.sort_values(['group', 'id']).to_crs(CRS_OUTPUT)
    tracks['geometry'] = shapely.set_precision(tracks.geometry.values, 0.000001)
    # Spalten ohne Werte weglassen, damit das GeoJSON schlank bleibt
    tracks = tracks.dropna(axis='columns', how='all')
    # Im Editor als erledigt markierte Wege
    status_fetched_at = add_status(tracks, 'id', 'track')
    logging.info(f"Bearbeitungsstand vom {status_fetched_at}: "
                 f"{length_km[tracks['bearbeitungsstand'] == STATUS_DONE].sum():.1f} von {length_km.sum():.1f} km erledigt")

    # Datum der TILDA-Datei; über den Symlink hinweg das der eigentlichen Datei
    data_updated_at = datetime.fromtimestamp(BIKELANES_PATH.stat().st_mtime).strftime('%Y-%m-%d')
    OUTPUT_DIR.mkdir(exist_ok=True)
    # Link in den Editor je Weg; TILDA zeigt Attribute mit der Endung _markdown als Link an
    tracks['editor_markdown'] = [
        f"[Im Editor öffnen]({editor_url(tracks.iloc[[position]])})" for position in range(len(tracks))
    ]
    geojson_path = OUTPUT_DIR / 'kartierung_tracks.geojson'
    tracks.to_file(geojson_path, driver='GeoJSON')
    logging.info(f"GeoJSON geschrieben: {geojson_path}")

    # Schlanke Fassung für die TILDA-Prüfliste und den TILDA-Datensatz; id ist der Schlüssel für den Abgleich
    review_path = OUTPUT_DIR / 'kartierung_tracks_pruefliste.geojson'
    tracks[['id', *REVIEW_PROPERTIES, 'editor_markdown', 'geometry']].to_file(review_path, driver='GeoJSON')
    logging.info(f"Prüfliste geschrieben: {review_path}")

    write_stats(tracks, length_km, OUTPUT_DIR / 'kartierung_tracks_stats.json', data_updated_at)


if __name__ == '__main__':
    main()
