#!/usr/bin/env python3
"""
Lädt den Mapillary-Fotostand: alle Sequenzen ab dem Stichtag in Berlin und im Ring um Berlin.

Der Fotostand ist eine Datei, die etwa alle 2 Monate neu entsteht und über das gemeinsame Drive verteilt wird
(data/download_inputs.py), damit alle mit denselben Fotos rechnen. Die Abdeckung je Weg rechnet coverage.py erst
bei jedem Lauf von befahrungsbedarf/build.py, für die Wege des TILDA-Exports dieses Laufs.

ABLAUF:
1. Gebiet: Berliner Bezirke und Zusatzflächen (10-km-Ring) wie die Mapper-Masken, beschnitten auf die Ausdehnung
   des TILDA-Exports der Prozessierung (processing/data-raw-tilda/); außerhalb gibt es keine Wege
2. Mapillary-Coverage-Tiles (Zoom 14, Layer `sequence`) für das Gebiet laden; jede Kachel wird in
   data/tiles/ zwischengespeichert und nach CACHE_MAX_DAYS neu geladen
3. Sequenzstücke ab dem Stichtag mit Aufnahmedatum und Panorama-Kennung schreiben

INPUT:
- data/Berlin Bezirke.gpkg, data/Berlin Bezirke Zusatzflächen.gpkg, processing/data-raw-tilda/*.fgb (Ausdehnung)
- Umgebungsvariable MAPILLARY_TOKEN (Client-Token von mapillary.com/dashboard/developers)

OUTPUT:
- data/mapillary_sequenzen.fgb: Linien mit captured_at (UTC) und is_pano, ersetzt den vorigen Stand
- data/mapillary_sequenzen.json: Stand (Tag des Abrufs), Stichtag, jüngstes Foto, Kacheln
- die Prüfsummen beider Dateien in data/inputs.json

Danach beide Dateien im Drive ersetzen und data/inputs.json committen (README.md, "Fotostand erneuern").
"""

import argparse
import json
import logging
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import geopandas as gpd
import mapbox_vector_tile
import numpy as np
import pandas as pd
import pyogrio
import requests
import shapely
from coverage import SINCE
from download_inputs import MAPILLARY_FILES, mapillary_path, write_manifest
from shapely.geometry import shape

BASE_DIR = Path(__file__).resolve().parent
REPO_DIR = BASE_DIR.parent
DATA_DIR = BASE_DIR / 'data'
TILE_DIR = DATA_DIR / 'tiles'
EXPORT_DIR = REPO_DIR / 'processing' / 'data-raw-tilda'
DISTRICTS_PATH = REPO_DIR / 'data' / 'Berlin Bezirke.gpkg'
EXTENSIONS_PATH = REPO_DIR / 'data' / 'Berlin Bezirke Zusatzflächen.gpkg'

ZOOM = 14
TILE_URL = 'https://tiles.mapillary.com/maps/vtp/mly1_computed_public/2/{z}/{x}/{y}?access_token={token}'
TILE_LAYER = 'sequence'
CRS = 'EPSG:25833'
EXPORT_LAYERS = ['roads', 'roadsPathClasses', 'bikelanes']
WORKERS = 8
# Zwischengespeicherte Kacheln, die älter sind, werden neu geladen
CACHE_MAX_DAYS = 7


def area() -> shapely.Geometry:
    """Berlin und der 10-km-Ring als eine Fläche in WGS84, beschnitten auf die Ausdehnung des TILDA-Exports."""
    parts = pd.concat([gpd.read_file(DISTRICTS_PATH).to_crs(CRS), gpd.read_file(EXTENSIONS_PATH).to_crs(CRS)])
    berlin = gpd.GeoSeries([shapely.union_all(parts.geometry.values)], crs=CRS).to_crs('EPSG:4326').iloc[0]
    bounds = np.array([pyogrio.read_info(EXPORT_DIR / f'{layer}.fgb')['total_bounds'] for layer in EXPORT_LAYERS])
    return berlin.intersection(shapely.box(bounds[:, 0].min(), bounds[:, 1].min(),
                                           bounds[:, 2].max(), bounds[:, 3].max()))


def tile_bounds(x: int, y: int, z: int) -> tuple[float, float, float, float]:
    """West, Süd, Ost, Nord einer Web-Mercator-Kachel in Grad."""
    n = 2 ** z

    def lat(row):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * row / n))))

    return x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y)


def tiles_for(geometry: shapely.Geometry, z: int) -> list[tuple[int, int]]:
    """Kacheln, die die Fläche berühren."""
    west, south, east, north = geometry.bounds
    n = 2 ** z

    def col(lon):
        return int((lon + 180) / 360 * n)

    def row(lat):
        rad = math.radians(lat)
        return int((1 - math.asinh(math.tan(rad)) / math.pi) / 2 * n)

    shapely.prepare(geometry)
    result = []
    for x in range(col(west), col(east) + 1):
        for y in range(row(north), row(south) + 1):
            if geometry.intersects(shapely.box(*tile_bounds(x, y, z))):
                result.append((x, y))
    return result


def is_cached(path: Path) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < CACHE_MAX_DAYS * 86400


def fetch_tile(x: int, y: int, token: str, session: requests.Session) -> bytes:
    """Lädt eine Kachel oder liest sie aus dem Zwischenspeicher."""
    path = TILE_DIR / str(ZOOM) / str(x) / f'{y}.mvt'
    if is_cached(path):
        return path.read_bytes()
    response = session.get(TILE_URL.format(z=ZOOM, x=x, y=y, token=token), timeout=(10, 60))
    if response.status_code == 404:
        content = b''
    elif response.status_code != 200:
        # Ohne URL, sie enthält das Token
        raise RuntimeError(f'Kachel {x}/{y}: HTTP {response.status_code}')
    else:
        content = response.content
        if content[:1] in (b'<', b'{'):
            raise RuntimeError(f'Kachel {x}/{y}: Antwort ist kein Vektortile ({content[:80]!r})')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return content


def decode_tile(content: bytes, x: int, y: int) -> list[dict]:
    """Sequenzen einer Kachel mit Aufnahmedatum, Panorama-Kennung und Geometrie in WGS84."""
    if not content:
        return []
    layer = mapbox_vector_tile.decode(content, default_options={'y_coord_down': True}).get(TILE_LAYER)
    if not layer:
        return []
    extent = layer.get('extent', 4096)
    n = 2 ** ZOOM

    def to_lonlat(coords):
        lon = (x + coords[:, 0] / extent) / n * 360 - 180
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (y + coords[:, 1] / extent) / n))))
        return np.column_stack([lon, lat])

    return [{
        'captured_at': feature['properties'].get('captured_at'),
        'is_pano': bool(feature['properties'].get('is_pano')),
        'geometry': shapely.transform(shape(feature['geometry']), to_lonlat),
    } for feature in layer['features']]


def load_sequences(tiles: list[tuple[int, int]], token: str) -> gpd.GeoDataFrame:
    session = requests.Session()
    cached = sum(is_cached(TILE_DIR / str(ZOOM) / str(x) / f'{y}.mvt') for x, y in tiles)
    logging.info(f'{len(tiles)} Kacheln, davon {cached} im Zwischenspeicher')

    def work(tile):
        x, y = tile
        return decode_tile(fetch_tile(x, y, token, session), x, y)

    with ThreadPoolExecutor(WORKERS) as pool:
        rows = [row for result in pool.map(work, tiles) for row in result]
    sequences = gpd.GeoDataFrame(rows, crs='EPSG:4326')
    sequences['captured_at'] = pd.to_datetime(sequences['captured_at'], unit='ms', utc=True)
    logging.info(f'{len(sequences)} Sequenzstücke geladen')
    return sequences


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--since', default=SINCE, help=f'Fotos ab diesem Tag (Standard {SINCE})')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')

    token = os.environ.get('MAPILLARY_TOKEN', '').strip().strip('"\'')
    if not token:
        sys.exit('MAPILLARY_TOKEN fehlt (Client-Token von mapillary.com/dashboard/developers)')
    since = pd.Timestamp(date.fromisoformat(args.since), tz='Europe/Berlin')

    tiles = tiles_for(area(), ZOOM)
    sequences = load_sequences(tiles, token)
    sequences = sequences[sequences['captured_at'] >= since].reset_index(drop=True)
    sequences['captured_at'] = sequences['captured_at'].dt.strftime('%Y-%m-%dT%H:%M:%SZ')

    stand = date.today().isoformat()
    path = mapillary_path()
    DATA_DIR.mkdir(exist_ok=True)
    sequences.to_file(path, driver='FlatGeobuf')
    meta = {
        'stand': stand,
        'erstellt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'fotos_ab': since.date().isoformat(),
        'juengstes_foto': sequences['captured_at'].max()[:10] if len(sequences) else None,
        'kacheln': len(tiles),
        'sequenzstuecke': {'pano': int(sequences['is_pano'].sum()), 'regular': int((~sequences['is_pano']).sum())},
    }
    path.with_suffix('.json').write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n')
    logging.info(f'Geschrieben: {path} ({path.stat().st_size / 1e6:.1f} MB)')
    write_manifest(MAPILLARY_FILES)
    logging.info(f"Nächste Schritte: {', '.join(MAPILLARY_FILES)} aus {DATA_DIR} im Drive ersetzen, dann "
                 "data/inputs.json committen")


if __name__ == '__main__':
    main()
