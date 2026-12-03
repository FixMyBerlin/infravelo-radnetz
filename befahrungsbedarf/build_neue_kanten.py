#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_neue_kanten.py
--------------------
Befahrungsbedarf nur für die Netzkanten, die ins Netz gekommen sind, seit die
TILDA-Prüfliste „Foto-Befahrung“ gebaut wurde (z. B. Radfernwege und
Radrouten), damit sie als Nachtrag in diese Liste kommen.

Die Grundlage der Prüfliste sind die Wege, die sie schon kennt:
befahrungsbedarf/data/pruefliste_wege_<datum>.geojson, eine Datei je Upload
oder Nachtrag (wege_alle.geojson des Laufs für den Upload, neue_kanten_wege.geojson
eines Nachtrags). build.py überschreibt output/wege_alle.geojson bei jedem Lauf;
deshalb liegt die Grundlage in data/.

Eine Kante gilt als neu, wenn weniger als NEW_EDGE_MAX_SHARE ihrer Länge im
NEW_EDGE_BUFFER_M-Puffer um die Wege der Grundlage liegt. Wege der Grundlage
bleiben draußen, damit keine Strecke doppelt in die Prüfliste kommt.

Wege an den neuen Kanten: wie in build.py über den Puffer, dazu die Wege, die
Datensatz B (processing/output/snapping_converted_bikelanes_ren.fgb, tilda_ids)
diesen Kanten zuordnet. Klassifizierung und Strecken wie in build.py.

Eingabe:
- wie build.py (Netz, befahrungsbedarf/data/)
- befahrungsbedarf/data/pruefliste_wege_*.geojson: Grundlage der Prüfliste (--basis wählt andere Dateien)
- processing/output/snapping_converted_bikelanes_ren.fgb (Datensatz B)

Ausgabe (befahrungsbedarf/output/):
- neue_kanten.geojson          die neuen Kanten
- neue_kanten_strecken.geojson Strecken zum Befahren, mit nachtrag und nachtrag_grund
- neue_kanten_wege.geojson     alle Wege an den neuen Kanten inkl. Klassifizierung

Verwendung:
    python befahrungsbedarf/build_neue_kanten.py
    python befahrungsbedarf/build_neue_kanten.py --nachtrag 2026-12-04  # Datum für nachtrag, Standard heute
"""

import argparse
import logging
from datetime import date
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio
import shapely

from build import (CRS, DATA_DIR, MIN_LENGTH_M, OUTPUT_DIR, SIMPLIFY_M, add_network_attributes, build_lines, classify_ways,
                   load_network, load_ways, select_ways_along_network)

BASIS_GLOB = 'pruefliste_wege_*.geojson'
OUTPUT_NAMES = ['neue_kanten', 'neue_kanten_strecken', 'neue_kanten_strecken_entfernt', 'neue_kanten_wege']
DATENSATZ_B_PATH = Path(__file__).resolve().parent.parent / 'processing' / 'output' / 'snapping_converted_bikelanes_ren.fgb'

# Eine Kante ist neu, wenn weniger als dieser Anteil ihrer Länge nahe an Wegen der Grundlage liegt
NEW_EDGE_BUFFER_M = 15
NEW_EDGE_MAX_SHARE = 0.5

# nachtrag_grund je Herkunft der Kante (Spalte quelle des Netzes). Die Prüfliste bietet
# Properties mit wenigen, sich wiederholenden Werten als Filter an; Einträge ohne
# nachtrag stammen aus dem ursprünglichen Upload.
NACHTRAG_GRUND = {
    'detailnetz_radfernweg': 'Radfernweg/Radroute',
    'detailnetz_manuell': 'Radroute, manuell ergänzt',
    'neu_gezeichnet': 'Radroute, neu gezeichnet',
}
NACHTRAG_GRUND_DEFAULT = 'sonstige Netzänderung'


def find_new_edges(network: gpd.GeoDataFrame, old_ways: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Kanten, die zu weniger als NEW_EDGE_MAX_SHARE nahe an Wegen der Grundlage liegen."""
    buffers = old_ways.geometry.buffer(NEW_EDGE_BUFFER_M).values
    edge_index, buffer_index = shapely.STRtree(buffers).query(network.geometry.values, predicate='intersects')
    merged = pd.Series(buffers[buffer_index], index=edge_index).groupby(level=0).agg(shapely.union_all)
    share = pd.Series(0.0, index=network.index)
    geoms = network.geometry.values[merged.index]
    share.loc[merged.index] = shapely.length(shapely.intersection(geoms, merged.values)) / shapely.length(geoms)
    new = network[share < NEW_EDGE_MAX_SHARE].copy()
    new['anteil_alt'] = share[new.index].round(2)
    logging.info(f'{len(new)} neue Kanten, {new.length.sum() / 1000:.1f} km')
    return new


def datensatz_b_ids(element_nrs: set) -> set:
    """TILDA-IDs, die Datensatz B diesen Kanten zuordnet."""
    if not DATENSATZ_B_PATH.exists():
        raise SystemExit(f'{DATENSATZ_B_PATH} fehlt: erst processing/2_process_tilda.sh laufen lassen.')
    b = pyogrio.read_dataframe(DATENSATZ_B_PATH, columns=['element_nr', 'tilda_ids'], read_geometry=False)
    b = b[b['element_nr'].isin(element_nrs)]
    return {tilda_id for value in b['tilda_ids'].dropna() for tilda_id in value.split(';') if tilda_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--basis', nargs='+', type=Path, default=sorted(DATA_DIR.glob(BASIS_GLOB)),
                        help=f'Wege, die die Prüfliste schon kennt (Standard: data/{BASIS_GLOB})')
    parser.add_argument('--nachtrag', default=date.today().isoformat(),
                        help='Wert für nachtrag, das Datum des Nachtrags (Standard: heute)')
    args = parser.parse_args()
    OUTPUT_DIR.mkdir(exist_ok=True)
    # Ausgaben eines früheren Laufs dürfen nicht stehen bleiben und noch einmal hochgeladen werden
    for name in OUTPUT_NAMES:
        (OUTPUT_DIR / f'{name}.geojson').unlink(missing_ok=True)

    if not args.basis:
        raise SystemExit(f'Keine Grundlage der Prüfliste: data/{BASIS_GLOB} fehlt (siehe README).')
    network = load_network()
    old_ways = gpd.GeoDataFrame(pd.concat([gpd.read_file(path, columns=['id']).to_crs(CRS) for path in args.basis],
                                          ignore_index=True), crs=CRS)
    logging.info(f'Grundlage: {len(old_ways)} Wege aus {", ".join(path.name for path in args.basis)}')
    new_edges = find_new_edges(network, old_ways)

    all_ways = load_ways()
    ways = select_ways_along_network(all_ways, new_edges)
    b_ids = datensatz_b_ids(set(new_edges['element_nr']))
    from_b = all_ways[all_ways['id'].isin(b_ids) & ~all_ways['id'].isin(ways['id'])
                      & (all_ways.length >= MIN_LENGTH_M)]
    logging.info(f'Datensatz B: {len(b_ids)} Wege an den neuen Kanten, davon {len(from_b)} nicht im Puffer')
    ways = pd.concat([ways, from_b.assign(anteil_am_netz=None)])
    old_ids = set(old_ways['id'])
    in_old_run = ways['id'].isin(old_ids)
    logging.info(f'{in_old_run.sum()} Wege stehen schon in der Grundlage und entfallen')
    ways = gpd.GeoDataFrame(ways[~in_old_run].reset_index(drop=True), crs=CRS)

    if ways.empty:
        logging.info('Keine neuen Wege an den neuen Kanten: kein Nachtrag nötig.')
        return
    ways = classify_ways(add_network_attributes(ways, new_edges))
    lines, removed_lines = build_lines(ways, new_edges)

    # Herkunft der Kante, die der Streckenmitte am nächsten liegt
    midpoints = gpd.GeoDataFrame(geometry=lines.geometry.interpolate(0.5, normalized=True), crs=CRS)
    nearest = gpd.sjoin_nearest(midpoints, new_edges[['quelle', 'geometry']], how='left')
    quelle = nearest[~nearest.index.duplicated(keep='first')]['quelle']
    lines['nachtrag'] = args.nachtrag
    lines['nachtrag_grund'] = quelle.map(NACHTRAG_GRUND).fillna(NACHTRAG_GRUND_DEFAULT)

    outputs = [new_edges.drop(columns='puffer_m'), lines, removed_lines,
               ways.set_geometry(ways.geometry.simplify(SIMPLIFY_M))]
    for name, gdf in zip(OUTPUT_NAMES, outputs):
        path = OUTPUT_DIR / f'{name}.geojson'
        gdf.to_crs('EPSG:4326').to_file(path, driver='GeoJSON', COORDINATE_PRECISION=6)
        logging.info(f'{path.name}: {len(gdf)} Features')

    needed = ways[ways['bedarf'] == 'ja']
    logging.info(f'Befahrungsbedarf: {len(needed)} Wege, {needed["laenge_m"].sum() / 1000:.1f} km; '
                 f'{len(lines)} Strecken, {lines["laenge_m"].sum() / 1000:.1f} km')
    logging.info('Strecken je Grund (km): '
                 f'{(lines.groupby("nachtrag_grund")["laenge_m"].sum() / 1000).round(1).to_dict()}')


if __name__ == '__main__':
    main()
