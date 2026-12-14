#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
assignment_output.py
--------------------------------------------------------------------
Gemeinsame Ausgabe von Ersterfassung (assign_accounts.py) und Update
(update_assignment.py): die beiden eingecheckten Tabellen der Zuteilung,
Bearbeitungsstand, Statistik, Editor-Links und die drei Dateien in output/.
"""

import logging
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR.parent / 'bearbeitungsstand'))
sys.path.append(str(BASE_DIR.parent / 'processing'))

from load_status import STATUS_DONE, add_status  # noqa: E402
from helpers import bezirke  # noqa: E402

OUTPUT_DIR = BASE_DIR / 'output'
CRS_METRIC = 'EPSG:25833'
CRS_OUTPUT = 'EPSG:4326'

# Eingecheckte Zuteilung: je Kante der Account, je Planungsraum der Account (daraus die Gebiete).
# Anfangs- und Endpunkt (CRS_METRIC) nur für Kanten ohne element_nr, um sie wiederzufinden.
ASSIGNMENT_PATH = BASE_DIR / 'assignment.csv'
PLR_ASSIGNMENT_PATH = BASE_DIR / 'assignment_plr.csv'
# vorgaenger_lfd_nr: Kante, aus der diese entstand: bei einem neuen Stand des Radverkehrsnetzes durch Teilung
# (netzstaende/kanten.csv) oder in der App geteilt oder umbenannt (update_assignment.py, Vergleich mit der letzten
# Ausgabe); ihre Erledigt-Markierung gilt auch für diese
ASSIGNMENT_COLUMNS = ['lfd_nr', 'element_nr', 'account', 'plr_id', 'aufgenommen',
                      'anfang_x', 'anfang_y', 'ende_x', 'ende_y', 'vorgaenger_lfd_nr']

# Link in den Mapping-Editor: Maske des Kartierungsnetzes und die Zuteilung,
# gefiltert auf den Account der Kante bzw. des Gebiets
EDITOR_URL = (
    'https://radnetz-mapping.netlify.app/'
    '#disable_features=address_points,building_parts,indoor,boundaries,water,pistes,aerialways,power'
    '&notes=tilda&map={zoom}/{lat:.5f}/{lon:.5f}&background=Berlin-2026'
    '&data_layers=https://tilda-geo.de/api/uploads/infravelo-ren-netz-kartierung-mask.pmtiles'
    '%7CMaske%7Cff26d4%7C%7Co'
    '%3Bhttps://tilda-geo.de/api/uploads/infravelo-ren-netz-zuteilung-netz.pmtiles'
    '%7CZuteilung+Netz%7Cc800ff%7Caccount%3D{account}%7C%7Cmapping'
    '&readonly_features=points,buildings,landuse,rail,past_future,others'
)
EDITOR_ZOOM_EDGE = 19
EDITOR_ZOOM_AREA = 15

NETWORK_COLUMNS = ['lfd_nr', 'element_nr', 'strassenname', 'radverkehrsnetz', 'netz_quellen', 'routen_fernradweg',
                   'nur_radfernweg', 'hauptverkehrsstrasse',
                   'laenge_m', 'reihenfolge', 'bezirk', 'abgabe', 'plr_id', 'plr_name', 'account', 'bearbeitungsstand',
                   'erledigt_von', 'erledigt_am', 'editor_markdown', 'geometry']


# The area "Umland (außerhalb Berlins)" (one account, ring areas of several districts) belongs to one delivery as a
# whole: Abgabe 2, the earlier one (12 of its 29 km lie beside districts of Abgabe 2, 2026-12-13)
UMLAND_ABGABE_NR = 2


def abgabe(bezirk: str) -> str:
    """Delivery (Abgabe) of an area, by its `bezirk` ('08 - Neukölln'), from data/Berlin Bezirke.gpkg
    (processing/helpers/bezirke.py); the Umland belongs to UMLAND_ABGABE_NR. The edges get the value of their area."""
    number = bezirk.split(' - ', 1)[0]
    return bezirke.abgaben()[bezirke.abgabe_nr(number) if number.isdigit() else UMLAND_ABGABE_NR]


# Delivery 1 is the Radvorrangnetz, in every district. An edge of the Radvorrangnetz belongs to it and to the
# delivery of its area, so its `abgabe` lists both, joined by ";" (map filter kind "list"). Areas keep one delivery.
ABGABE_RVN = 'Abgabe 1: Radvorrangnetz'


# Networks of the Senate: an edge in none of them (not even in part) is in the network only for a tourist route
# (Radfernweg): taken from the Detailnetz or drawn in the app. Mapillary uses other age limits for these.
SENATSNETZE = {'radverkehrsnetz', 'hauptstrassennetz', 'radschnellverbindungen'}


def nur_radfernweg(netz_quellen, netz_quellen_teilweise, routen_fernradweg) -> str:
    """'ja' if the edge is on a tourist route and in none of SENATSNETZE, else 'nein'."""
    quellen = {item.strip() for value in (netz_quellen, netz_quellen_teilweise)
               if isinstance(value, str) for item in value.split(';')}
    return 'ja' if isinstance(routen_fernradweg, str) and routen_fernradweg and not quellen & SENATSNETZE else 'nein'


def abgabe_der_netzkante(bezirk: str, radverkehrsnetz: str) -> str:
    """`abgabe` of an edge in the Zuteilung: the delivery of its area, for the Radvorrangnetz led by ABGABE_RVN."""
    area = abgabe(bezirk)
    return f'{ABGABE_RVN}; {area}' if radverkehrsnetz == 'Radvorrangnetz' else area


def endpoints(geometries) -> list:
    """Je Geometrie (anfang_x, anfang_y, ende_x, ende_y): erste und letzte Koordinate."""
    coordinates = [shapely.get_coordinates(geometry) for geometry in geometries]
    return [(*points[0], *points[-1]) for points in coordinates]


def assignment_rows(edges: gpd.GeoDataFrame, added_on: str) -> pd.DataFrame:
    """Zeilen für assignment.csv aus Kanten (CRS_METRIC) mit lfd_nr, element_nr, account und plr_id."""
    rows = edges[['lfd_nr', 'element_nr', 'account', 'plr_id']].copy()
    rows['vorgaenger_lfd_nr'] = edges['vorgaenger_lfd_nr'] if 'vorgaenger_lfd_nr' in edges.columns else pd.NA
    rows['aufgenommen'] = added_on
    without_number = rows['element_nr'].isna()
    endpoint_columns = ['anfang_x', 'anfang_y', 'ende_x', 'ende_y']
    rows[endpoint_columns] = pd.DataFrame(endpoints(edges.geometry[without_number]), columns=endpoint_columns,
                                          index=rows.index[without_number], dtype=float).round(1)
    return rows[ASSIGNMENT_COLUMNS]


def read_assignment() -> tuple:
    """Rückgabe: assignment.csv als Tabelle und je plr_id der Account aus assignment_plr.csv."""
    if not ASSIGNMENT_PATH.exists() or not PLR_ASSIGNMENT_PATH.exists():
        raise SystemExit(f"Fehlt: {ASSIGNMENT_PATH.name} oder {PLR_ASSIGNMENT_PATH.name}.")
    assignment = pd.read_csv(ASSIGNMENT_PATH, dtype={'element_nr': str, 'plr_id': str, 'aufgenommen': str,
                                                     'vorgaenger_lfd_nr': 'Int64'})
    if 'vorgaenger_lfd_nr' not in assignment.columns:
        assignment['vorgaenger_lfd_nr'] = pd.array([pd.NA] * len(assignment), dtype='Int64')
    plr_account = pd.read_csv(PLR_ASSIGNMENT_PATH, dtype=str).set_index('plr_id')['account']
    return assignment, plr_account


def write_assignment(assignment: pd.DataFrame, plr_account: pd.Series):
    assignment[ASSIGNMENT_COLUMNS].sort_values('lfd_nr').to_csv(ASSIGNMENT_PATH, index=False)
    plr_account.rename_axis('plr_id').rename('account').sort_index().to_csv(PLR_ASSIGNMENT_PATH)


def editor_markdown(features: gpd.GeoDataFrame, zoom: int) -> list:
    """Markdown-Link in den Editor je Feature; TILDA zeigt Attribute mit der Endung _markdown als Link an."""
    points = features.geometry.representative_point().to_crs(CRS_OUTPUT)
    return [
        f"[Im Editor öffnen]({EDITOR_URL.format(zoom=zoom, lat=point.y, lon=point.x, account=account)})"
        for point, account in zip(points, features['account'])
    ]


def write_outputs(network: gpd.GeoDataFrame, areas: gpd.GeoDataFrame, simplify_m: float, predecessor_of: dict = None):
    """
    network: Kanten (CRS_METRIC) mit lfd_nr, account, bezirk, reihenfolge, plr_id,
    plr_name und den Netzattributen. areas: ein Gebiet je Bezirk und Account (CRS_METRIC).
    predecessor_of: lfd_nr -> vorgaenger_lfd_nr aus assignment.csv, für Ketten von Vorgängern (load_status.add_status).
    Liest den Bearbeitungsstand aus dem Editor und schreibt output/.
    """
    network = network.copy()
    network['km'] = network.length / 1000
    network['nur_radfernweg'] = [nur_radfernweg(*values) for values in zip(
        network['netz_quellen'], network['netz_quellen_teilweise'], network['routen_fernradweg'])]
    network['abgabe'] = [abgabe_der_netzkante(b, r) for b, r in zip(network['bezirk'], network['radverkehrsnetz'])]
    status_fetched_at = add_status(network, 'lfd_nr', 'mapping', predecessor_column='vorgaenger_lfd_nr',
                                   predecessor_of=predecessor_of)
    network['km_erledigt'] = network['km'].where(network['bearbeitungsstand'] == STATUS_DONE, 0)

    # Statistik je Bezirk und Account
    grouped = network.groupby(['reihenfolge', 'bezirk', 'account'])
    stats = grouped.agg(km=('km', 'sum'), kanten=('km', 'size'), plr=('plr_id', 'nunique'),
                        km_erledigt=('km_erledigt', 'sum'))
    stats['erledigt_prozent'] = stats['km_erledigt'] / stats['km'] * 100
    for column, values in (('radverkehrsnetz', None), ('hauptverkehrsstrasse', ['ja'])):
        shares = network.pivot_table(index=['reihenfolge', 'bezirk', 'account'], columns=column,
                                     values='km', aggfunc='sum', fill_value=0)
        if values:
            shares = shares[values]
        stats = stats.join(shares.add_prefix('km_' if not values else 'km_hauptverkehrsstrasse_'))
    district_mean = stats.groupby(level='bezirk')['km'].transform('mean')
    stats['abweichung_prozent'] = (stats['km'] / district_mean - 1) * 100
    stats = stats.round(1).reset_index()

    OUTPUT_DIR.mkdir(exist_ok=True)
    stats.to_csv(OUTPUT_DIR / 'zuteilung_statistik.csv', index=False)

    areas = areas[['bezirk', 'account', 'geometry']].merge(stats, on=['bezirk', 'account'])
    areas.insert(1, 'abgabe', areas['bezirk'].map(abgabe))
    areas['editor_markdown'] = editor_markdown(areas, EDITOR_ZOOM_AREA)
    areas.sort_values(['reihenfolge', 'account']).to_crs(CRS_OUTPUT).to_file(
        OUTPUT_DIR / 'zuteilung_gebiete.geojson', driver='GeoJSON', COORDINATE_PRECISION=6)

    network['geometry'] = shapely.simplify(network.geometry.values, simplify_m)
    network['editor_markdown'] = editor_markdown(network, EDITOR_ZOOM_EDGE)
    network[NETWORK_COLUMNS].sort_values(['reihenfolge', 'account', 'lfd_nr']).to_crs(CRS_OUTPUT).to_file(
        OUTPUT_DIR / 'zuteilung_netz.geojson', driver='GeoJSON', COORDINATE_PRECISION=6)

    summary = stats.groupby(['reihenfolge', 'bezirk']).agg(
        km=('km', 'sum'), min_km=('km', 'min'), max_km=('km', 'max'),
        max_abweichung_prozent=('abweichung_prozent', lambda values: values.abs().max()))
    logging.info(f"Zuteilung je Bezirk:\n{summary.round(1).to_string()}")
    logging.info(f"Bearbeitungsstand vom {status_fetched_at}: {network['km_erledigt'].sum():.1f} von "
                 f"{network['km'].sum():.1f} km erledigt")
    logging.info(f"Ausgabe geschrieben nach {OUTPUT_DIR}")
    return status_fetched_at
