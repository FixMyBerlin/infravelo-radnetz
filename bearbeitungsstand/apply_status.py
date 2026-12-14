#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_status.py
--------------------------------------------------------------------
Writes the editor's "erledigt" marks (key-value-db) into the datasets that are already in tilda-static-data. It
changes nothing else: no network, no new edges, no lfd_nr, no geometry. That is the step that runs unattended
(bearbeitungsstand/4_publish_bearbeitungsstand.sh).

- infravelo-ren-netz-zuteilung-netz: bearbeitungsstand, erledigt_von, erledigt_am per edge (lfd_nr). An edge
  split from another one counts as done when its predecessor is (vorgaenger_lfd_nr in
  mapping-zuteilung/assignment.csv), as in mapping-zuteilung/assignment_output.py.
- infravelo-ren-netz-zuteilung-gebiete: km_erledigt and erledigt_prozent per area (bezirk, account) move by the
  length of the edges whose status changed since the last run. km stays. --neu-bauen sets them exactly again.
- infravelo-ren-kartierung-tracks: bearbeitungsstand, erledigt_von, erledigt_am per way (id).

The files are written one feature per line, so a commit holds only the lines whose status changed.
Prints the fetch times as JSON ({"mapping": ..., "track": ...}) on the last line of stdout.

Usage (repo root):
    .venv/bin/python bearbeitungsstand/apply_status.py <tilda-static-data>/geojson/region-infravelo
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR))
from load_status import STATUS_DONE, add_status  # noqa: E402

ASSIGNMENT_PATH = BASE_DIR.parent / 'mapping-zuteilung' / 'assignment.csv'
CRS_METRIC = 'EPSG:25833'

NETZ_FILE = 'infravelo-ren-netz-zuteilung-netz/zuteilung_netz.geojson'
GEBIETE_FILE = 'infravelo-ren-netz-zuteilung-gebiete/zuteilung_gebiete.geojson'
TRACKS_FILE = 'infravelo-ren-kartierung-tracks/kartierung_tracks_pruefliste.geojson'
STATUS_COLUMNS = ['bearbeitungsstand', 'erledigt_von', 'erledigt_am']

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def read_collection(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise SystemExit(f"{path} is not a file in tilda-static-data (a symlink to a local build does not count). "
                         f"Copy the built outputs once: 4_publish_bearbeitungsstand.sh --neu-bauen")
    return json.loads(path.read_text(encoding='utf-8'))


def write_collection(path: Path, collection: dict):
    """One feature per line, like GDAL writes GeoJSON."""
    header = {key: value for key, value in collection.items() if key != 'features'}
    lines = ['{'] + [f'"{key}": {json.dumps(value, ensure_ascii=False)},' for key, value in header.items()]
    lines.append('"features": [')
    features = [json.dumps(feature, ensure_ascii=False) for feature in collection['features']]
    lines.append(',\n'.join(features))
    lines += [']', '}']
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def set_status(collection: dict, id_column: str, tracker: str, predecessors: dict = None) -> tuple:
    """Rückgabe: Zeitpunkt des Abrufs und die Tabelle der Eigenschaften mit Status."""
    properties = pd.DataFrame([feature['properties'] for feature in collection['features']])
    properties['bearbeitungsstand_vorher'] = properties['bearbeitungsstand']
    if predecessors is not None:
        properties['vorgaenger_lfd_nr'] = pd.to_numeric(properties[id_column].astype(str).map(predecessors)).astype('Int64')
    fetched_at = add_status(properties, id_column, tracker, predecessor_column='vorgaenger_lfd_nr'
                            if predecessors is not None else None, predecessor_of=predecessors)
    for feature, (_, row) in zip(collection['features'], properties[STATUS_COLUMNS].iterrows()):
        feature['properties'].update({column: None if pd.isna(row[column]) else row[column]
                                      for column in STATUS_COLUMNS})
    return fetched_at, properties


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('datasets_dir', type=Path, help='geojson/region-infravelo in tilda-static-data')
    args = parser.parse_args()

    # Predecessor chain of split edges: lfd_nr -> vorgaenger_lfd_nr (only read, never written here)
    assignment = pd.read_csv(ASSIGNMENT_PATH, usecols=['lfd_nr', 'vorgaenger_lfd_nr'],
                             dtype={'vorgaenger_lfd_nr': 'Int64'}).dropna()
    predecessors = dict(zip(assignment['lfd_nr'].astype(str), assignment['vorgaenger_lfd_nr'].astype(str)))

    netz_path = args.datasets_dir / NETZ_FILE
    netz = read_collection(netz_path)
    mapping_at, edges = set_status(netz, 'lfd_nr', 'mapping', predecessors)

    gebiete_path = args.datasets_dir / GEBIETE_FILE
    gebiete = read_collection(gebiete_path)
    # Only the change since the last run moves km_erledigt and erledigt_prozent: the build measured the unsimplified
    # edges, this file has simplified ones, so measuring everything anew would move areas nobody worked in.
    length = gpd.GeoDataFrame.from_features(netz['features'], crs='EPSG:4326').to_crs(CRS_METRIC).length.values
    done_now = edges['bearbeitungsstand'] == STATUS_DONE
    done_before = edges['bearbeitungsstand_vorher'] == STATUS_DONE
    edges['delta_km'] = (done_now.astype(int) - done_before.astype(int)) * length / 1000
    delta = edges.groupby(['bezirk', 'account'])['delta_km'].sum().to_dict()
    for feature in gebiete['features']:
        area = feature['properties']
        key = (area['bezirk'], area['account'])
        if key not in delta:
            raise SystemExit(f"Gebiet ohne Kanten im Netz-Datensatz: {area['bezirk']}, {area['account']}")
        if delta[key] == 0:
            continue
        km_done = min(max(area['km_erledigt'] + delta[key], 0), area['km'])
        area['km_erledigt'] = round(km_done, 1)
        area['erledigt_prozent'] = round(min(max(area['erledigt_prozent'] + delta[key] / area['km'] * 100, 0), 100), 1)
    edges['laenge'] = length
    edges['laenge_erledigt'] = edges['laenge'].where(done_now, 0)

    tracks_path = args.datasets_dir / TRACKS_FILE
    tracks = read_collection(tracks_path)
    track_at, _ = set_status(tracks, 'id', 'track')

    for path, collection in ((netz_path, netz), (gebiete_path, gebiete), (tracks_path, tracks)):
        write_collection(path, collection)
    done = edges['laenge_erledigt'].sum() / 1000
    logging.info(f"Netz: {done:.1f} von {edges['laenge'].sum() / 1000:.1f} km erledigt (Stand {mapping_at}), "
                 f"Tracks Stand {track_at}")
    print(json.dumps({'mapping': mapping_at, 'track': track_at}))


if __name__ == '__main__':
    main()
