#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py
--------
Ermittelt die OSM-Wege (TILDA) entlang des REN+-Netzes, für die neue Fotos
aufgenommen werden müssen (Befahrungsbedarf).

Eingabe:
- ren-network/output/ren_netz_korrigiert.gpkg  (step 3, netzanpassungen/apply_app_result.py; the corrected network
  the Mapper works on)
- processing/data-raw-tilda/: bikelanes.fgb, roads.fgb, roadsPathClasses.fgb, tilda_export.json  (TILDA-Export der
  Prozessierung, data/download_tilda.sh processing; derselbe Export, aus dem Datensatz B entsteht)
- processing/output/snapping_converted_bikelanes_ren_korrigiert.fgb  (Datensatz B auf dem korrigierten Netz): Bedarf
  haben nur Wege, die B verwendet (tilda_ids)
- mapillary-abdeckung/data/mapillary_sequenzen.fgb  (Fotostand aus dem gemeinsamen Drive, data/download_inputs.py;
  Abdeckung je Weg mit mapillary-abdeckung/coverage.py, ersetzt das TILDA-Attribut mapillary_coverage)
- befahrungsbedarf/data/pruefliste.geojson  (Prüfliste „Foto-Befahrung“, download_pruefliste.py)

Ausgabe (befahrungsbedarf/output/):
- strecken.geojson           Ergebnis: Wege mit Befahrungsbedarf, zu Strecken verbunden (merge_lines.py)
- strecken_entfernt.geojson  Strecken, die nach dem Verbinden entfallen, mit Grund
- wege_mit_bedarf.geojson    einzelne Wege mit Befahrungsbedarf
- wege_alle.geojson          alle Wege am Netz inkl. Klassifizierung
- wege_nicht_in_datensatz_b.geojson  Wege mit fehlenden Fotos, die B nicht verwendet (QA, kein Bedarf)
- statistik.json            Kilometer je Klasse und Datenstände
- strecken_fehlen_in_foto_befahrung.geojson  Strecken aus Wegen mit Bedarf, die die Prüfliste „Foto-Befahrung“
  noch nicht kennt: zum Hochladen, mit nachtrag und nachtrag_grund (nur mit gespeicherter Prüfliste)
- strecken_fehlen_in_foto_befahrung_entfernt.geojson  entfallene Strecken davon, mit Grund
- wege_ignoriert_foto_befahrung.geojson  Wege mit Bedarf, die nicht in die Liste kommen, weil sie separat gezeichnete
  Mittellinien-Radwege an einer Stelle der Prüfliste sind, mit Grund in pruefliste_ignoriert

Abgleich mit der Prüfliste: befahrungsbedarf/data/pruefliste.geojson (pruefliste.py), oder --pruefliste. Ohne
gespeicherte Prüfliste entfällt der Abgleich.

Zusätzlich wird der Abschnitt "Stand des letzten Laufs" in der README.md aktualisiert.

Verwendung:
    python befahrungsbedarf/build.py
    python befahrungsbedarf/build.py --pruefliste <download aus der TILDA-Oberfläche>.geojson
"""

import argparse
import json
import logging
import sys
from datetime import date, datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pruefliste
import shapely
from merge_lines import BRIDGE_MAX_M, MAX_ANGLE_DEG, MAX_GAP_M, MAX_LATERAL_M, merge_lines
from merge_lines import MIN_LENGTH_M as MIN_LINE_LENGTH_M

sys.path.append(str(Path(__file__).resolve().parent.parent / 'processing'))
sys.path.append(str(Path(__file__).resolve().parent.parent / 'mapillary-abdeckung'))
import coverage  # noqa: E402
from helpers import netz_aenderung  # noqa: E402

logging.basicConfig(stream=sys.stdout, level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / 'data'
EXPORT_DIR = BASE_DIR.parent / 'processing' / 'data-raw-tilda'
DATASET_B_PATH = BASE_DIR.parent / 'processing' / 'output' / 'snapping_converted_bikelanes_ren_korrigiert.fgb'
# B und der Export gehören zum selben Lauf, wenn fast alle Weg-IDs aus B im Export stehen
DATASET_B_MIN_FOUND = 0.999
GRUND_NOT_IN_B = 'nicht in Datensatz B'
NETWORK_PATH = BASE_DIR.parent / 'ren-network' / 'output' / 'ren_netz_korrigiert.gpkg'
OUTPUT_DIR = BASE_DIR / 'output'

CRS = 'EPSG:25833'

# Ein Weg liegt "am Netz", wenn mindestens MIN_SHARE seiner Länge im Puffer um
# die Netzkanten liegt. Der Puffer hängt von der Straßenklasse der Kante ab
# (Attribut strassenklasse): Er deckt rund 95 % der Radwege im Seitenraum
# ab, gemessen am Abstand der TILDA-Radwege zur Netzkante je Klasse.
BUFFER_M_BY_CLASS = {'0': 22, 'I': 22, 'II': 20, 'III': 15, 'IV': 12, 'V': 10}
BUFFER_M_DEFAULT = 10  # Kanten ohne Straßenklasse, meist eigenständige Wege
MIN_SHARE = 0.5
# Kürzere Wege entfallen: Sie machen die Hälfte der Wege, aber kaum Länge aus.
MIN_LENGTH_M = 20

# --- Regel: Busspur mit Radfreigabe schlägt unbeschilderten Radweg -----------
# Wie im Abgleich 2025 (processing/map-matching/config/default.toml): Liegt
# neben einem Radweg ohne Z 237, 240 oder 241 eine Busspur mit Radfreigabe für
# dieselbe Fahrtrichtung, wird die Busspur erfasst und der Radweg nicht befahren.
BUS_LANE_PREFIX = 'sharedBusLane'
BUS_LANE_LOSER_PREFIXES = ('cycleway_adjoining', 'cycleway_isolated', 'footAndCyclewayShared',
                           'footAndCyclewaySegregated')
BUS_LANE_LOSER_SIGNS = ('237', '240', '241')
# Die Busspur liegt in TILDA auf der Straßen-Mittellinie; der Radweg liegt in
# Fahrtrichtung rechts davon, höchstens so weit entfernt
BUS_LANE_MAX_DISTANCE_M = 20
BUS_LANE_MAX_ANGLE_DEG = 30
BUS_LANE_SAMPLE_M = 5
# Anteil des Radwegs, neben dem die Busspur verlaufen muss
BUS_LANE_MIN_SHARE = 0.8

# --- Regel: Wege zwischen zwei Richtungsfahrbahnen entfallen ------------------
# Bei getrennten Richtungsfahrbahnen liegt die Radinfrastruktur außen. Ein Weg
# ohne Radinfrastruktur (z.B. Gehweg auf dem Mittelstreifen) entfällt, wenn er
# zwischen zwei gegenläufigen Einbahn-Fahrbahnen liegt, die für ihre linke Seite
# ausdrücklich keine Radinfrastruktur angeben (bikelane_left).
MEDIAN_ONEWAY_VALUES = ('yes', 'yes_dual_carriageway')
MEDIAN_NO_BIKELANE = 'data_no'
MEDIAN_MAX_DISTANCE_M = 50
MEDIAN_MAX_ANGLE_DEG = 30
MEDIAN_SAMPLE_M = 5
MEDIAN_MIN_SHARE = 0.8

# --- Regel: Strecken quer zum Netz entfallen ---------------------------------
# Eine Strecke läuft an einer Stelle "entlang" des Netzes, wenn sie dort höchstens
# so weit von der Richtung einer Netzkante in deren Puffer abweicht. Liegt
# weniger als ALONG_MIN_SHARE der Strecke entlang des Netzes, quert sie es nur.
ALONG_MAX_ANGLE_DEG = 60
ALONG_SAMPLE_M = 5
ALONG_MIN_SHARE = 0.5
# Auf ihre Straßenseite versetzte Wege liegen etwas weiter von der Kante als ihr Puffer
ALONG_EXTRA_BUFFER_M = 10

# --- Regel: Kurze Strecken ohne Radinfrastruktur entfallen -------------------
# Strecken nur aus Wegen ohne Radinfrastruktur-Kategorie (Gehwege, Pfade,
# Treppen, Zufahrten) bleiben erst ab dieser Länge; kürzere sind meist
# Verbindungsstücke, auf denen keine Radinfrastruktur zu erwarten ist.
MIN_LINE_LENGTH_WITHOUT_BIKE_INFRA_M = 100

# Vereinfachung der Ausgabegeometrie (Douglas-Peucker, in Metern)
SIMPLIFY_M = 1.0


README_PATH = BASE_DIR / 'README.md'
README_START = '<!-- stand:start -->'
README_END = '<!-- stand:end -->'

# Reihenfolge = Priorität beim Entfernen doppelter IDs zwischen den Layern
LAYERS = ['bikelanes', 'roads', 'roadsPathClasses']

# --- Regeln: Ist der Weg auf den Kfz-Befahrungsfotos (2025) sichtbar? ---------
# Befahren wurden öffentliche Straßen, keine Zufahrten/Wirtschaftswege und
# keine Privatstraßen. Führungen auf der Fahrbahn sind sichtbar, Führungen im
# Seitenraum nur unsicher (parkende Fahrzeuge), eigenständige Wege gar nicht.

# roads: Straßenklassen ohne Kfz-Befahrung (Präfix-Vergleich)
ROADS_NOT_DRIVEN_PREFIXES = ('service', 'pedestrian', 'track')

# roadsPathClasses: Querungen liegen auf der Fahrbahn
PATHS_ON_CARRIAGEWAY = {'footway_crossing', 'cycleway_crossing', 'footway_cycleway_crossing'}

# bikelanes: Kategorien auf der Fahrbahn
BIKELANES_ON_CARRIAGEWAY_PREFIXES = (
    'cyclewayOnHighway', 'sharedBusLane', 'sharedMotorVehicleLane', 'bicycleRoad', 'crossing',
)
# bikelanes: eigenständige Führungen abseits der Fahrbahn
BIKELANES_ISOLATED = {'pedestrianAreaBicycleYes'}
BIKELANES_ISOLATED_SUFFIX = '_isolated'

NETWORK_COLUMNS = ['element_nr', 'radverkehrsnetz', 'strassenklasse', 'bezirksnummer', 'strassenname']
WAY_COLUMNS = ['id', 'osm_id', 'quelle', 'road', 'category', 'name', 'lifecycle', 'operator_type',
               'traffic_sign', 'offset', 'mapillary_coverage', 'geometry']


def load_network() -> gpd.GeoDataFrame:
    """Lädt das Netz und legt die Pufferbreite je Kante fest."""
    network = gpd.read_file(NETWORK_PATH).to_crs(CRS)
    # Kartierungs-Netz: Kanten, die 2025 schon bearbeitet wurden, entfallen
    network = network[network['bearbeitet_2025'] != 'ja'].reset_index(drop=True)
    network['puffer_m'] = network['strassenklasse'].map(BUFFER_M_BY_CLASS).fillna(BUFFER_M_DEFAULT)
    logging.info(f'Netz: {len(network)} Kanten, {network.length.sum() / 1000:.0f} km')
    return network


def load_ways() -> gpd.GeoDataFrame:
    """Lädt die drei TILDA-Layer in ein gemeinsames Schema."""
    frames = []
    for layer in LAYERS:
        path = EXPORT_DIR / f'{layer}.fgb'
        logging.info(f'Lade {path.name}')
        gdf = gpd.read_file(path).to_crs(CRS)
        gdf['quelle'] = layer
        for column in WAY_COLUMNS:
            if column not in gdf.columns:
                gdf[column] = None
        frames.append(gdf[WAY_COLUMNS])
    ways = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=CRS)
    # Eigenständige Wege stehen in mehreren Layern; der erste Layer gewinnt.
    ways = ways.drop_duplicates(subset='id', keep='first').reset_index(drop=True)
    logging.info(f'{len(ways)} TILDA-Wege geladen')
    return ways


def add_mapillary_coverage(ways: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Mapillary-Abdeckung je Weg aus dem Fotostand, Fotos ab coverage.SINCE."""
    ways = ways.copy()
    ways['mapillary_coverage'] = coverage.coverage(ways, coverage.load_sequences())['mapillary_coverage']
    logging.info(f"Mapillary-Abdeckung: {ways['mapillary_coverage'].value_counts().astype(int).rename(str).to_dict()}")
    return ways


def dataset_b_ids(network: gpd.GeoDataFrame, export_ids: set) -> set:
    """
    TILDA-Weg-IDs, die Datensatz B auf den Kanten des Kartierungsnetzes verwendet (tilda_ids, nicht die
    Kandidaten des Matchings). Bricht ab, wenn B nicht zum geladenen Export passt.
    """
    if not DATASET_B_PATH.exists():
        sys.exit(f'{DATASET_B_PATH} fehlt: zuerst processing/2_process_tilda.sh')
    b = gpd.read_file(DATASET_B_PATH, columns=['element_nr', 'tilda_id', 'tilda_ids'], ignore_geometry=True)
    b = b[b['element_nr'].isin(set(network['element_nr']))]
    ids = set(b['tilda_id'].dropna())
    for value in b['tilda_ids'].dropna():
        ids.update(part for part in str(value).split(';') if part)
    found = len(ids & export_ids) / max(len(ids), 1)
    logging.info(f'Datensatz B: {len(ids)} Weg-IDs auf dem Kartierungsnetz, {found:.2%} im TILDA-Export')
    if found < DATASET_B_MIN_FOUND:
        sys.exit(f'Datensatz B passt nicht zum TILDA-Export in {EXPORT_DIR} (nur {found:.2%} der IDs gefunden): '
                 'processing/2_process_tilda.sh neu laufen lassen')
    return ids


def restrict_to_dataset_b(ways: gpd.GeoDataFrame, b_ids: set) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Bedarf nur für Wege, die B verwendet. Gibt die Wege und die Wege mit Bedarf außerhalb von B (QA) zurück."""
    ways = ways.copy()
    outside = (ways['bedarf'] == 'ja') & ~ways['id'].isin(b_ids)
    not_in_b = ways[outside].copy()
    ways.loc[outside, ['bedarf', 'prioritaet', 'grund']] = ['nein', None, GRUND_NOT_IN_B]
    logging.info(f"{outside.sum()} Wege mit fehlenden Fotos nicht in Datensatz B "
                 f"({not_in_b['laenge_m'].sum() / 1000:.1f} km), ohne Bedarf")
    return ways, not_in_b


def select_ways_along_network(ways: gpd.GeoDataFrame, network: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Behält Wege, die zu mindestens MIN_SHARE im Puffer um das Netz liegen."""
    buffers = gpd.GeoDataFrame(geometry=network.buffer(network['puffer_m']).values, crs=CRS)
    pairs = gpd.sjoin(ways[['geometry']], buffers, predicate='intersects')
    # Je Weg die berührten Puffer vereinigen und den Längenanteil darin messen
    merged = (
        pd.Series(buffers.geometry.values[pairs['index_right'].values], index=pairs.index)
        .groupby(level=0)
        .agg(shapely.union_all)
    )
    candidates = ways.loc[merged.index].copy()
    inside = shapely.length(shapely.intersection(candidates.geometry.values, merged.values))
    candidates['anteil_am_netz'] = (inside / candidates.length).round(2)
    selected = candidates[
        (candidates['anteil_am_netz'] >= MIN_SHARE) & (candidates.length >= MIN_LENGTH_M)
    ].copy()
    logging.info(f'{len(selected)} Wege am Netz '
                 f'(Anteil im Puffer >= {MIN_SHARE}, Länge >= {MIN_LENGTH_M} m)')
    return selected


def add_network_attributes(ways: gpd.GeoDataFrame, network: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Übernimmt die Attribute der Netzkante, die dem Wegmittelpunkt am nächsten liegt."""
    midpoints = gpd.GeoDataFrame(geometry=ways.geometry.interpolate(0.5, normalized=True), crs=CRS)
    nearest = gpd.sjoin_nearest(midpoints, network[NETWORK_COLUMNS + ['geometry']], how='left')
    nearest = nearest[~nearest.index.duplicated(keep='first')]
    return ways.join(nearest[NETWORK_COLUMNS])


def classify_car_imagery(row) -> str:
    """ja / unsicher / nein: Sichtbarkeit auf den Kfz-Befahrungsfotos."""
    road = row['road'] or ''
    if row['operator_type'] == 'private':
        return 'nein'

    if row['quelle'] == 'roads':
        return 'nein' if road.startswith(ROADS_NOT_DRIVEN_PREFIXES) else 'ja'

    if row['quelle'] == 'roadsPathClasses':
        return 'ja' if road in PATHS_ON_CARRIAGEWAY else 'nein'

    category = row['category'] or ''
    if category in BIKELANES_ISOLATED or category.endswith(BIKELANES_ISOLATED_SUFFIX):
        return 'nein'
    if category.startswith(BIKELANES_ON_CARRIAGEWAY_PREFIXES):
        return 'nein' if road.startswith(ROADS_NOT_DRIVEN_PREFIXES) else 'ja'
    return 'unsicher'


def classify_need(row) -> pd.Series:
    """
    Befahrungsbedarf und Priorität.
    Kein Bedarf: auf Kfz-Fotos sichtbar oder Mapillary-Panoramen vorhanden.
    Priorität 1: gar keine Fotos, 2: nur unsichere Kfz-Fotos, 3: nur Mapillary-Fotos ohne Panorama.
    """
    car = row['kfz_bild']
    mapillary = row['mapillary_coverage']
    if car == 'ja':
        return pd.Series(['nein', None, 'Kfz-Befahrung 2025'])
    if mapillary == 'pano':
        return pd.Series(['nein', None, 'Mapillary-Panoramen'])
    if mapillary == 'regular':
        return pd.Series(['ja', 3, 'nur Mapillary-Fotos ohne Panorama'])
    if car == 'unsicher':
        return pd.Series(['ja', 2, 'Seitenraum, Sichtbarkeit auf Kfz-Fotos unsicher'])
    return pd.Series(['ja', 1, 'keine Fotos'])


def side_of_way(way_id: str) -> str | None:
    """Seite eines an der Mittellinie erfassten Wegs (way/123/cycleway/left), sonst None."""
    side = way_id.rsplit('/', 1)[-1]
    return side if side in ('left', 'right') else None


def has_traffic_sign(value, signs) -> bool:
    """Prüft, ob ein OSM-traffic_sign-Wert (z.B. "DE:237,1022-10") eines der Zeichen enthält."""
    tokens = [token.strip().removeprefix('DE:') for token in str(value or '').replace(';', ',').split(',')]
    return any(token == sign or token.startswith((f'{sign}.', f'{sign}[')) for token in tokens for sign in signs)


def _bearings(line, distances):
    """Richtung der Linie (Grad) an den Positionen distances."""
    ahead = shapely.get_coordinates(shapely.line_interpolate_point(line, np.minimum(distances + 1, line.length)))
    behind = shapely.get_coordinates(shapely.line_interpolate_point(line, np.maximum(distances - 1, 0)))
    return np.degrees(np.arctan2(ahead[:, 1] - behind[:, 1], ahead[:, 0] - behind[:, 0]))


def find_ways_beside_bus_lane(ways: gpd.GeoDataFrame) -> pd.Series:
    """
    Markiert unbeschilderte Radwege, neben denen eine Busspur mit Radfreigabe
    für dieselbe Fahrtrichtung verläuft.
    """
    category = ways['category'].fillna('')
    side = ways['id'].map(side_of_way)
    bus = ways[category.str.startswith(BUS_LANE_PREFIX)]
    # Busspur in Fahrtrichtung drehen: links erfasste Spuren laufen gegen die OSM-Richtung
    bus_lines = [geom.reverse() if side[index] == 'left' else geom for index, geom in bus.geometry.items()]
    bus_tree = shapely.STRtree(bus_lines)
    bus_sides = set(zip(bus['osm_id'], side[bus.index]))

    unsigned = ~ways['traffic_sign'].map(lambda value: has_traffic_sign(value, BUS_LANE_LOSER_SIGNS))
    candidates = ways[category.str.startswith(BUS_LANE_LOSER_PREFIXES) & unsigned]
    beside = pd.Series(False, index=ways.index)
    for index, geom in candidates.geometry.items():
        if pd.notna(side[index]):
            # An der Mittellinie erfasst: dieselbe Straße und Seite wie die Busspur
            beside[index] = (ways.at[index, 'osm_id'], side[index]) in bus_sides
            continue
        distances = np.arange(BUS_LANE_SAMPLE_M / 2, geom.length, BUS_LANE_SAMPLE_M)
        points = shapely.line_interpolate_point(geom, distances)
        way_bearings = _bearings(geom, distances)
        covered = np.zeros(len(points), dtype=bool)
        for bus_index in bus_tree.query(geom, predicate='dwithin', distance=BUS_LANE_MAX_DISTANCE_M):
            line = bus_lines[bus_index]
            along = shapely.line_locate_point(line, points)
            foot = shapely.get_coordinates(shapely.line_interpolate_point(line, along))
            bus_bearings = np.radians(_bearings(line, along))
            offset = shapely.get_coordinates(points) - foot
            # Kreuzprodukt < 0: Punkt liegt in Fahrtrichtung rechts der Busspur
            right = np.cos(bus_bearings) * offset[:, 1] - np.sin(bus_bearings) * offset[:, 0] < 0
            near = np.hypot(offset[:, 0], offset[:, 1]) <= BUS_LANE_MAX_DISTANCE_M
            # Stirnseitig hinter dem Ende der Busspur zählt nicht als daneben
            abreast = (along > 0) & (along < line.length)
            angle = np.abs((way_bearings - np.degrees(bus_bearings) + 90) % 180 - 90)
            covered |= right & near & abreast & (angle <= BUS_LANE_MAX_ANGLE_DEG)
        beside[index] = covered.mean() >= BUS_LANE_MIN_SHARE
    logging.info(f'{beside.sum()} unbeschilderte Radwege neben einer Busspur mit Radfreigabe '
                 f'({len(bus)} Busspur-Wege am Netz)')
    return beside


def find_ways_between_carriageways(ways: gpd.GeoDataFrame) -> pd.Series:
    """Markiert Wege ohne Radinfrastruktur zwischen zwei Richtungsfahrbahnen (siehe MEDIAN_*)."""
    roads = gpd.read_file(EXPORT_DIR / 'roads.fgb', columns=['oneway', 'bikelane_left']).to_crs(CRS)
    roads = roads[roads['oneway'].isin(MEDIAN_ONEWAY_VALUES) & (roads['bikelane_left'] == MEDIAN_NO_BIKELANE)]
    carriageways = roads.geometry.values
    tree = shapely.STRtree(carriageways)

    candidates = ways[ways['category'].isna() & ways['id'].map(side_of_way).isna()]
    between = pd.Series(False, index=ways.index)
    for index, geom in candidates.geometry.items():
        distances = np.arange(MEDIAN_SAMPLE_M / 2, geom.length, MEDIAN_SAMPLE_M)
        points = shapely.line_interpolate_point(geom, distances)
        way_bearings = np.radians(_bearings(geom, distances))
        # Links einer Fahrbahn in Wegrichtung und links einer Fahrbahn in Gegenrichtung
        left_of = {True: np.zeros(len(points), dtype=bool), False: np.zeros(len(points), dtype=bool)}
        for road_index in tree.query(geom, predicate='dwithin', distance=MEDIAN_MAX_DISTANCE_M):
            line = carriageways[road_index]
            along = shapely.line_locate_point(line, points)
            foot = shapely.get_coordinates(shapely.line_interpolate_point(line, along))
            road_bearings = np.radians(_bearings(line, along))
            offset = shapely.get_coordinates(points) - foot
            # Kreuzprodukt > 0: Punkt liegt in Fahrtrichtung links der Fahrbahn
            left = np.cos(road_bearings) * offset[:, 1] - np.sin(road_bearings) * offset[:, 0] > 0
            near = np.hypot(offset[:, 0], offset[:, 1]) <= MEDIAN_MAX_DISTANCE_M
            abreast = (along > 0) & (along < line.length)
            turn = np.cos(road_bearings - way_bearings)
            parallel = np.abs(turn) >= np.cos(np.radians(MEDIAN_MAX_ANGLE_DEG))
            beside = left & near & abreast & parallel
            left_of[True] |= beside & (turn > 0)
            left_of[False] |= beside & (turn < 0)
        between[index] = (left_of[True] & left_of[False]).mean() >= MEDIAN_MIN_SHARE
    logging.info(f'{between.sum()} Wege ohne Radinfrastruktur zwischen zwei Richtungsfahrbahnen')
    return between


def offset_to_side(ways: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Versetzt an der Mittellinie erfasste Wege um 'offset' (+ links / - rechts in
    OSM-Richtung) auf ihre Straßenseite. Linke Seiten werden umgedreht und laufen
    dann in Fahrtrichtung. So bleibt sichtbar, ob eine oder beide Seiten zu befahren sind.
    """
    ways = ways.copy()
    side = ways['id'].map(side_of_way)
    for index in ways.index[side.notna() & ways['offset'].notna()]:
        geom = ways.geometry[index]
        moved = shapely.simplify(geom, SIMPLIFY_M).offset_curve(float(ways.at[index, 'offset']), join_style='mitre')
        # Schlägt das Versetzen fehl (z.B. bei engen Schleifen), bleibt die Mittellinie
        if moved.is_empty or moved.geom_type != 'LineString':
            moved = geom
        ways.at[index, 'geometry'] = moved.reverse() if side[index] == 'left' else moved
    return ways


def share_along_network(lines: gpd.GeoDataFrame, network: gpd.GeoDataFrame) -> np.ndarray:
    """Anteil je Strecke, der in Richtung einer nahen Netzkante verläuft (siehe ALONG_*)."""
    # Die Positionen entlang einer Kante brauchen einfache Linien
    parts = gpd.GeoSeries(shapely.line_merge(network.geometry.values), index=network.index).explode()
    edges = parts.values
    buffers = network.loc[parts.index, 'puffer_m'].to_numpy() + ALONG_EXTRA_BUFFER_M
    tree = shapely.STRtree(edges)
    shares = []
    for geom in lines.geometry:
        distances = np.arange(ALONG_SAMPLE_M / 2, geom.length, ALONG_SAMPLE_M)
        points = shapely.line_interpolate_point(geom, distances)
        bearings = _bearings(geom, distances)
        near_network = np.zeros(len(points), dtype=bool)
        along = np.zeros(len(points), dtype=bool)
        for edge_index in tree.query(geom, predicate='dwithin', distance=buffers.max()):
            edge = edges[edge_index]
            position = shapely.line_locate_point(edge, points)
            near = shapely.distance(points, edge) <= buffers[edge_index]
            angle = np.abs((bearings - _bearings(edge, position) + 90) % 180 - 90)
            near_network |= near
            along |= near & (angle <= ALONG_MAX_ANGLE_DEG)
        shares.append(along.sum() / near_network.sum() if near_network.any() else 1.0)
    return np.array(shares)


def km_by(ways: gpd.GeoDataFrame, column: str) -> dict:
    grouped = ways.groupby(ways[column].astype('object').fillna('keine'))['laenge_m'].sum() / 1000
    return {str(key): round(value, 1) for key, value in grouped.items()}


def read_json(path: Path):
    return json.loads(path.read_text()) if path.exists() else None


def mapillary_window(meta: dict | None) -> dict:
    """Zeitraum der berücksichtigten Mapillary-Fotos: ab dem Stichtag bis zum jüngsten Foto des Fotostands."""
    return {'von': coverage.SINCE, 'bis': (meta or {}).get('juengstes_foto')}


def update_readme(statistik: dict):
    """Schreibt Datenstände und Kennzahlen des Laufs in die README.md."""
    stand = statistik['datenstand']
    fotos = stand['mapillary_fotos'] or {'von': 'unbekannt', 'bis': 'unbekannt'}
    tilda = (stand['tilda_export'] or {}).get('bikelanes', 'unbekannt')
    bedarf = statistik['befahrungsbedarf']
    strecken = statistik['strecken']
    prio = bedarf['km_je_prioritaet']
    lines = [
        '| | |',
        '|---|---|',
        f"| Lauf | {statistik['erstellt'][:10]} |",
        f"| Mapillary-Fotos berücksichtigt | **{fotos['von']}** bis {fotos['bis']} |",
        f"| Mapillary-Fotostand | {stand['mapillary'] or 'unbekannt'} |",
        f"| TILDA-Export | {tilda} |",
        f"| Netz | {statistik['netz_km']} km |",
        f"| Wege am Netz | {statistik['wege_am_netz']['anzahl']} Wege, {statistik['wege_am_netz']['km']} km |",
        f"| Befahrungsbedarf | {bedarf['anzahl']} Wege, {bedarf['km']} km |",
        f"| davon Priorität 1 / 2 / 3 | {prio.get('1', 0)} / {prio.get('2', 0)} / {prio.get('3', 0)} km |",
        f"| Wegen Busspur mit Radfreigabe entfallen | {bedarf['entfallen_wegen_busspur']['anzahl']} Wege, {bedarf['entfallen_wegen_busspur']['km']} km |",
        f"| Zwischen zwei Richtungsfahrbahnen entfallen | {bedarf['entfallen_zwischen_richtungsfahrbahnen']['anzahl']} Wege, {bedarf['entfallen_zwischen_richtungsfahrbahnen']['km']} km |",
        f"| Nicht in Datensatz B, ohne Bedarf | {statistik['nicht_in_datensatz_b']['anzahl']} Wege, "
        f"{statistik['nicht_in_datensatz_b']['km']} km |",
        f"| Strecken zum Befahren | {strecken['anzahl']} Strecken, {strecken['km']} km, Median {strecken['median_m']} m |",
        f"| davon über Wege ohne Bedarf verbunden | {strecken['mit_bruecke']['anzahl']} Strecken, {strecken['mit_bruecke']['km_ohne_bedarf']} km ohne Bedarf |",
        f"| Strecken unter {MIN_LINE_LENGTH_M} m entfernt | {strecken['entfernt']['kurz']['anzahl']} Strecken, {strecken['entfernt']['kurz']['km']} km |",
        f"| Strecken ohne Radinfrastruktur unter {MIN_LINE_LENGTH_WITHOUT_BIKE_INFRA_M} m entfernt | {strecken['entfernt']['ohne_radinfra_kurz']['anzahl']} Strecken, {strecken['entfernt']['ohne_radinfra_kurz']['km']} km |",
        f"| Strecken quer zum Netz entfernt | {strecken['entfernt']['quer']['anzahl']} Strecken, {strecken['entfernt']['quer']['km']} km |",
    ]
    readme = README_PATH.read_text()
    start = readme.index(README_START) + len(README_START)
    end = readme.index(README_END)
    README_PATH.write_text(readme[:start] + '\n' + '\n'.join(lines) + '\n' + readme[end:])


GRUND_BUS_LANE = 'Busspur mit Radfreigabe'
GRUND_BETWEEN_CARRIAGEWAYS = 'zwischen Richtungsfahrbahnen'


def classify_ways(ways: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Setzt kfz_bild, bedarf, prioritaet und grund je Weg, inkl. Busspur- und Mittelstreifen-Regel."""
    ways = ways.copy()
    ways['laenge_m'] = ways.length.round(1)
    ways['kfz_bild'] = ways.apply(classify_car_imagery, axis=1)
    ways[['bedarf', 'prioritaet', 'grund']] = ways.apply(classify_need, axis=1)
    beside_bus_lane = find_ways_beside_bus_lane(ways) & (ways['bedarf'] == 'ja')
    ways.loc[beside_bus_lane, ['bedarf', 'prioritaet', 'grund']] = ['nein', None, GRUND_BUS_LANE]
    between_carriageways = find_ways_between_carriageways(ways) & (ways['bedarf'] == 'ja')
    ways.loc[between_carriageways, ['bedarf', 'prioritaet', 'grund']] = ['nein', None, GRUND_BETWEEN_CARRIAGEWAYS]
    ways['prioritaet'] = ways['prioritaet'].astype('Int64')
    return ways


def build_lines(ways: gpd.GeoDataFrame, network: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Verbindet die klassifizierten Wege zu Strecken; gibt die Strecken und die entfallenen Strecken zurück."""
    needed = ways[ways['bedarf'] == 'ja']
    # Kurze Wege ohne Bedarf dürfen Lücken zwischen Wegen mit Bedarf schließen
    bridges = ways[(ways['bedarf'] == 'nein') & ~ways['grund'].isin([GRUND_BUS_LANE, GRUND_BETWEEN_CARRIAGEWAYS])
                   & (ways['laenge_m'] <= BRIDGE_MAX_M)]
    lines = merge_lines(offset_to_side(pd.concat([needed.assign(bruecke=False), bridges.assign(bruecke=True)])),
                        SIMPLIFY_M)
    lines['grund'] = None
    lines.loc[share_along_network(lines, network) < ALONG_MIN_SHARE, 'grund'] = 'quer zum Netz'
    lines.loc[lines['ohne_radinfra'] & (lines['laenge_m'] < MIN_LINE_LENGTH_WITHOUT_BIKE_INFRA_M), 'grund'] = (
        f'ohne Radinfrastruktur und kürzer als {MIN_LINE_LENGTH_WITHOUT_BIKE_INFRA_M} m')
    lines.loc[lines['laenge_m'] < MIN_LINE_LENGTH_M, 'grund'] = f'kürzer als {MIN_LINE_LENGTH_M} m'
    lines = lines.drop(columns='ohne_radinfra')
    removed_lines = lines[lines['grund'].notna()].reset_index(drop=True)
    lines = lines[lines['grund'].isna()].drop(columns='grund').reset_index(drop=True)
    return lines, removed_lines


# --- Abgleich mit der Prüfliste „Foto-Befahrung“ -----------------------------
# nachtrag_grund der Kandidaten aus der Netzkante, die der Streckenmitte am nächsten
# liegt: erst ihre Herkunft (Spalte quelle), dann was der Netzstand geändert hat
# (netz_aenderung aus netzstaende/kanten.csv, processing/helpers/netz_aenderung.py).
# Die Prüfliste bietet Properties mit wenigen, sich wiederholenden Werten als Filter an.
NACHTRAG_GRUND_BY_QUELLE = {
    'detailnetz_radfernweg': 'Radfernweg/Radroute',
    'detailnetz_manuell': 'Radroute, manuell ergänzt',
    'neu_gezeichnet': 'Radroute, neu gezeichnet',
}
NACHTRAG_GRUND_BY_NETZ_AENDERUNG = {
    netz_aenderung.NEU: 'Neu im Radverkehrsnetz',
    netz_aenderung.KLASSE_GEAENDERT: 'Netzklasse geändert',
}
# Weg an einer Kante, die schon im Netz war: z. B. neu in OSM, oder seine Fotos sind aus dem Zeitfenster gefallen
NACHTRAG_GRUND_DEFAULT = 'bestehendes Netz'
CANDIDATE_OUTPUTS = ['strecken_fehlen_in_foto_befahrung', 'strecken_fehlen_in_foto_befahrung_entfernt']
IGNORED_OUTPUT = 'wege_ignoriert_foto_befahrung'
NOT_IN_B_OUTPUT = 'wege_nicht_in_datensatz_b'
NOT_IN_B_COLUMNS = ['id', 'osm_id', 'quelle', 'name', 'category', 'road', 'laenge_m', 'prioritaet', 'grund',
                    'element_nr', 'geometry']
IGNORED_COLUMNS = ['id', 'osm_id', 'name', 'category', 'laenge_m', 'prioritaet', 'pruefliste_ignoriert', 'geometry']


def nachtrag_grund(lines: gpd.GeoDataFrame, network: gpd.GeoDataFrame) -> pd.Series:
    """nachtrag_grund je Strecke aus der Netzkante, die der Streckenmitte am nächsten liegt."""
    grund = network['quelle'].map(NACHTRAG_GRUND_BY_QUELLE)
    grund = grund.fillna(netz_aenderung.bestimme(network).map(NACHTRAG_GRUND_BY_NETZ_AENDERUNG))
    grund = grund.fillna(NACHTRAG_GRUND_DEFAULT)
    midpoints = gpd.GeoDataFrame(geometry=lines.geometry.interpolate(0.5, normalized=True), crs=CRS)
    nearest = gpd.sjoin_nearest(midpoints, gpd.GeoDataFrame({'grund': grund}, geometry=network.geometry, crs=CRS),
                                how='left')
    return nearest[~nearest.index.duplicated(keep='first')]['grund']


def compare_with_review_list(ways: gpd.GeoDataFrame, network: gpd.GeoDataFrame, entries: gpd.GeoDataFrame,
                             nachtrag: str, all_ways: gpd.GeoDataFrame) -> tuple:
    """
    Markiert je Weg, ob die Prüfliste ihn kennt (anteil_pruefliste, pruefliste_status), und verbindet die Wege mit
    Bedarf, die sie nicht kennt, zu Strecken für die Liste. Gibt Wege, diese Strecken und die entfallenen zurück.
    all_ways: alle Wege des Exports, für die abgeleiteten Wege der Straßen in der Liste.
    """
    on_side = offset_to_side(ways)
    ways = ways.join(pruefliste.match_ways(on_side, entries))
    open_ways = ways['pruefliste_status'].isna() & (ways['bedarf'] == 'ja')
    derived = all_ways[all_ways['id'].map(side_of_way).notna()]
    ways['pruefliste_ignoriert'] = pruefliste.match_converted(
        on_side[open_ways], offset_to_side(derived), entries).reindex(ways.index)
    logging.info(f"{ways['pruefliste_ignoriert'].notna().sum()} Wege ignoriert: separat gezeichnete "
                 f"Mittellinien-Radwege, deren Stelle die Prüfliste schon kennt")
    unknown = ways['pruefliste_status'].isna() & ways['pruefliste_ignoriert'].isna()
    candidates = ways[unknown | (ways['bedarf'] == 'nein')]
    logging.info(f"Prüfliste kennt {(~unknown & (ways['bedarf'] == 'ja')).sum()} Wege mit Bedarf, "
                 f"{(unknown & (ways['bedarf'] == 'ja')).sum()} nicht")
    if not (candidates['bedarf'] == 'ja').any():
        empty = gpd.GeoDataFrame(geometry=[], crs=CRS)
        return ways, empty, empty
    lines, removed_lines = build_lines(candidates, network)
    lines['nachtrag'] = nachtrag
    lines['nachtrag_grund'] = nachtrag_grund(lines, network) if not lines.empty else None
    return ways, lines, removed_lines


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--pruefliste', type=Path, default=pruefliste.LIST_PATH,
                        help='gespeicherte Prüfliste „Foto-Befahrung“ (Standard: data/pruefliste.geojson)')
    parser.add_argument('--nachtrag', default=date.today().isoformat(),
                        help='Wert für nachtrag in den Strecken für die Liste, Datum des Nachtrags (Standard: heute)')
    return parser.parse_args()


def main():
    args = parse_args()
    OUTPUT_DIR.mkdir(exist_ok=True)
    # Strecken mit Befahrungsbedarf eines früheren Laufs dürfen nicht stehen bleiben und noch einmal hochgeladen werden
    for name in CANDIDATE_OUTPUTS + [IGNORED_OUTPUT, NOT_IN_B_OUTPUT]:
        (OUTPUT_DIR / f'{name}.geojson').unlink(missing_ok=True)

    network = load_network()

    all_ways = load_ways()
    b_ids = dataset_b_ids(network, set(all_ways['id']))
    ways = add_mapillary_coverage(select_ways_along_network(all_ways, network))
    # Klassifiziert wird mit allen Wegen am Netz, weil die Busspur- und Mittelstreifen-Regel Nachbarwege brauchen
    ways, not_in_b = restrict_to_dataset_b(classify_ways(add_network_attributes(ways, network)), b_ids)
    beside_bus_lane = ways['grund'] == GRUND_BUS_LANE
    between_carriageways = ways['grund'] == GRUND_BETWEEN_CARRIAGEWAYS
    needed = ways[ways['bedarf'] == 'ja']
    lines, removed_lines = build_lines(ways, network)
    removed = {key: removed_lines[removed_lines['grund'].str.startswith(key)] for key in ('kürzer', 'quer', 'ohne')}
    with_bridge = lines[lines['prioritaet_stats'].str.contains('ohne Bedarf')]
    mapillary_meta = read_json(coverage.mapillary_path().with_suffix('.json'))

    candidates = removed_candidates = None
    review_list_meta = None
    if args.pruefliste.exists():
        entries = pruefliste.load_review_list(args.pruefliste, CRS)
        review_list_meta = read_json(args.pruefliste.with_suffix('.json'))
        logging.info(f'Prüfliste: {len(entries)} Einträge aus {args.pruefliste.name}')
        ways, candidates, removed_candidates = compare_with_review_list(ways, network, entries, args.nachtrag,
                                                                        all_ways)
    else:
        logging.warning(f'Keine Prüfliste {args.pruefliste}: kein Abgleich mit der Prüfliste „Foto-Befahrung“')

    statistik = {
        'erstellt': datetime.now().isoformat(timespec='seconds'),
        'parameter': {'buffer_m_by_class': BUFFER_M_BY_CLASS, 'buffer_m_default': BUFFER_M_DEFAULT,
                      'min_length_m': MIN_LENGTH_M, 'simplify_m': SIMPLIFY_M,
                      'strecken': {'max_gap_m': MAX_GAP_M, 'max_angle_deg': MAX_ANGLE_DEG,
                                   'max_lateral_m': MAX_LATERAL_M, 'min_length_m': MIN_LINE_LENGTH_M,
                                   'bridge_max_m': BRIDGE_MAX_M, 'along_max_angle_deg': ALONG_MAX_ANGLE_DEG,
                                   'along_min_share': ALONG_MIN_SHARE}},
        'datenstand': {
            'tilda_export': read_json(EXPORT_DIR / 'tilda_export.json'),
            'mapillary': (mapillary_meta or {}).get('stand'),
            'mapillary_fotos': mapillary_window(mapillary_meta),
        },
        'netz_km': round(network.length.sum() / 1000, 1),
        'wege_am_netz': {'anzahl': len(ways), 'km': round(ways['laenge_m'].sum() / 1000, 1)},
        'befahrungsbedarf': {
            'anzahl': len(needed),
            'km': round(needed['laenge_m'].sum() / 1000, 1),
            'entfallen_wegen_busspur': {'anzahl': int(beside_bus_lane.sum()),
                                        'km': round(ways.loc[beside_bus_lane, 'laenge_m'].sum() / 1000, 1)},
            'entfallen_zwischen_richtungsfahrbahnen': {
                'anzahl': int(between_carriageways.sum()),
                'km': round(ways.loc[between_carriageways, 'laenge_m'].sum() / 1000, 1)},
            'km_je_prioritaet': km_by(needed, 'prioritaet'),
            'km_je_quelle': km_by(needed, 'quelle'),
            'km_je_road': km_by(needed, 'road'),
            'km_je_radverkehrsnetz': km_by(needed, 'radverkehrsnetz'),
        },
        'strecken': {
            'anzahl': len(lines),
            'km': round(lines['laenge_m'].sum() / 1000, 1),
            'median_m': round(lines['laenge_m'].median()),
            'km_je_prioritaet': km_by(lines, 'prioritaet'),
            'mit_bruecke': {
                'anzahl': len(with_bridge),
                'km_ohne_bedarf': round(with_bridge['prioritaet_stats'].str.extract(r'([\d,]+) km ohne Bedarf')[0]
                                        .str.replace(',', '.').astype(float).sum(), 1),
            },
            'entfernt': {
                'kurz': {'anzahl': len(removed['kürzer']), 'km': round(removed['kürzer']['laenge_m'].sum() / 1000, 1)},
                'quer': {'anzahl': len(removed['quer']), 'km': round(removed['quer']['laenge_m'].sum() / 1000, 1)},
                'ohne_radinfra_kurz': {'anzahl': len(removed['ohne']),
                                       'km': round(removed['ohne']['laenge_m'].sum() / 1000, 1)},
            },
        },
        'nicht_in_datensatz_b': {'anzahl': len(not_in_b), 'km': round(not_in_b['laenge_m'].sum() / 1000, 1)},
        'pruefliste': None if candidates is None else {
            'datei': args.pruefliste.name,
            'geladen': (review_list_meta or {}).get('geladen'),
            'wege_mit_bedarf_bekannt': int((needed['id'].isin(ways.loc[ways['pruefliste_status'].notna(), 'id'])).sum()),
            'strecken_fehlen_in_foto_befahrung': {'anzahl': len(candidates),
                           'km': round(candidates['laenge_m'].sum() / 1000, 1) if len(candidates) else 0,
                           'km_je_grund': km_by(candidates, 'nachtrag_grund') if len(candidates) else {}},
            'ignoriert': {'anzahl': int(ways['pruefliste_ignoriert'].notna().sum()),
                          'km': round(ways.loc[ways['pruefliste_ignoriert'].notna(), 'laenge_m'].sum() / 1000, 1)},
        },
        'km_je_kfz_bild': km_by(ways, 'kfz_bild'),
        'km_je_mapillary_coverage': km_by(ways, 'mapillary_coverage'),
    }
    (OUTPUT_DIR / 'statistik.json').write_text(json.dumps(statistik, indent=2, ensure_ascii=False))
    update_readme(statistik)

    outputs = [('wege_alle', ways), ('wege_mit_bedarf', ways[ways['bedarf'] == 'ja'])]
    for name, gdf in outputs:
        gdf = gdf.set_geometry(gdf.geometry.simplify(SIMPLIFY_M)).to_crs('EPSG:4326')
        path = OUTPUT_DIR / f'{name}.geojson'
        gdf.to_file(path, driver='GeoJSON', COORDINATE_PRECISION=6)
        logging.info(f'{path.name}: {len(gdf)} Features')

    # Strecken sind schon vereinfacht
    for name, gdf in [('strecken', lines), ('strecken_entfernt', removed_lines)]:
        path = OUTPUT_DIR / f'{name}.geojson'
        gdf.to_crs('EPSG:4326').to_file(path, driver='GeoJSON', COORDINATE_PRECISION=6)
        logging.info(f'{path.name}: {len(gdf)} Features')

    if candidates is not None and len(candidates):
        for name, gdf in zip(CANDIDATE_OUTPUTS, [candidates, removed_candidates]):
            path = OUTPUT_DIR / f'{name}.geojson'
            gdf.to_crs('EPSG:4326').to_file(path, driver='GeoJSON', COORDINATE_PRECISION=6)
            logging.info(f'{path.name}: {len(gdf)} Features')
        logging.info(json.dumps(statistik['pruefliste'], indent=2, ensure_ascii=False))
    if candidates is not None and ways['pruefliste_ignoriert'].notna().any():
        ignored = ways[ways['pruefliste_ignoriert'].notna()][IGNORED_COLUMNS]
        path = OUTPUT_DIR / f'{IGNORED_OUTPUT}.geojson'
        ignored.to_crs('EPSG:4326').to_file(path, driver='GeoJSON', COORDINATE_PRECISION=6)
        logging.info(f'{path.name}: {len(ignored)} Features')

    if len(not_in_b):
        path = OUTPUT_DIR / f'{NOT_IN_B_OUTPUT}.geojson'
        not_in_b[NOT_IN_B_COLUMNS].to_crs('EPSG:4326').to_file(path, driver='GeoJSON', COORDINATE_PRECISION=6)
        logging.info(f'{path.name}: {len(not_in_b)} Features')

    logging.info(json.dumps(statistik['strecken'], indent=2, ensure_ascii=False))
    logging.info(json.dumps(statistik['befahrungsbedarf'], indent=2, ensure_ascii=False))
    print(upload_hint(candidates, statistik))


def upload_hint(candidates, statistik: dict) -> str:
    """Meldung am Ende: ob der Prüfliste „Foto-Befahrung“ Strecken mit Befahrungsbedarf fehlen, mit Datenständen."""
    stand = statistik['datenstand']
    sources = (f"Prüfliste „Foto-Befahrung“ geladen {(statistik['pruefliste'] or {}).get('geladen') or 'unbekannt'}, "
               f"Mapillary-Fotostand {stand['mapillary']}, "
               f"TILDA-Export {(stand['tilda_export'] or {}).get('geladen', '?')}")
    if candidates is None:
        return (f'⚠️  Kein Abgleich mit der Prüfliste „Foto-Befahrung“ (befahrungsbedarf/download_pruefliste.py). '
                f'{sources}')
    if not len(candidates):
        return f'✅ Die Prüfliste „Foto-Befahrung“ kennt alle Wege mit Befahrungsbedarf. {sources}'
    return (f"📋 {len(candidates)} Strecken mit Befahrungsbedarf ({candidates['laenge_m'].sum() / 1000:.1f} km) "
            f"fehlen in der Prüfliste „Foto-Befahrung“: befahrungsbedarf/output/{CANDIDATE_OUTPUTS[0]}.geojson "
            f"ansehen und hochladen (befahrungsbedarf/README.md). {sources}. Frisch hochgeladene Einträge kennt der "
            f"Abgleich erst nach download_pruefliste.py --neu.")

if __name__ == '__main__':
    main()
