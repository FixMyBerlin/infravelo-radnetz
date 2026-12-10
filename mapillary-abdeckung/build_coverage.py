#!/usr/bin/env python3
"""
Mapillary-Abdeckung je OSM-Weg mit festem Stichtag für die Wege des TILDA-Exports in befahrungsbedarf/data/.

Rechnet nach, was vizsim/mapillary_coverage (Quelle von `mapillary_coverage` in TILDA)
für ganz Deutschland macht, mit einem Unterschied: Statt der letzten 30 Monate vor dem
Lauf zählen alle Fotos ab einem festen Stichtag. Nach der Leistungsbeschreibung dürfen
Fotos nicht älter als aus 2024 sein, der Standard ist deshalb der 2024-01-01.

ABLAUF:
1. Gebiet: Berliner Bezirke und Zusatzflächen (10-km-Ring) wie die Mapper-Masken, beschnitten auf die
   Ausdehnung des TILDA-Exports (Berlin-Bounding-Box); außerhalb gibt es keine Wege zum Messen
2. Mapillary-Coverage-Tiles (Zoom 14, Layer `sequence`) für das Gebiet laden;
   jede Kachel wird in data/tiles/ zwischengespeichert und nach CACHE_MAX_DAYS neu geladen
3. Sequenzen ab dem Stichtag behalten, nach Panorama / normal trennen, 10 m puffern
4. Je OSM-Weg den Längenanteil in den Puffern messen; ab 60 % gilt der Weg als
   abgedeckt, Panorama vor normal

INPUT:
- befahrungsbedarf/data/roads.fgb, roadsPathClasses.fgb, bikelanes.fgb (TILDA-Export,
  Mittellinien der OSM-Wege; bikelanes nur ohne `prefix`, also ohne abgeleitete Geometrie)
- data/Berlin Bezirke.gpkg, data/Berlin Bezirke Zusatzflächen.gpkg
- Umgebungsvariable MAPILLARY_TOKEN (Client-Token von mapillary.com/dashboard/developers)

OUTPUT:
- output/mapillary_abdeckung.csv: osm_id, mapillary_coverage (pano/regular), anteil_pano, anteil_regular
- output/mapillary_abdeckung.json: Stichtag, Lauf, jüngstes Foto, Kennzahlen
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
from shapely.geometry import shape

BASE_DIR = Path(__file__).resolve().parent
REPO_DIR = BASE_DIR.parent
TILE_DIR = BASE_DIR / 'data' / 'tiles'
OUTPUT_DIR = BASE_DIR / 'output'
WAYS_DIR = REPO_DIR / 'befahrungsbedarf' / 'data'
DISTRICTS_PATH = REPO_DIR / 'data' / 'Berlin Bezirke.gpkg'
EXTENSIONS_PATH = REPO_DIR / 'data' / 'Berlin Bezirke Zusatzflächen.gpkg'

# Leistungsbeschreibung: Fotos nicht älter als aus 2024
SINCE_DEFAULT = '2024-01-01'
# Werte wie in vizsim/mapillary_coverage (config/default.toml)
ZOOM = 14
BUFFER_M = 10
MIN_SHARE = 0.6
TILE_URL = 'https://tiles.mapillary.com/maps/vtp/mly1_computed_public/2/{z}/{x}/{y}?access_token={token}'
TILE_LAYER = 'sequence'
CRS = 'EPSG:25833'
WAY_LAYERS = ['roads', 'roadsPathClasses', 'bikelanes']
WORKERS = 8
# Zwischengespeicherte Kacheln, die älter sind, werden neu geladen
CACHE_MAX_DAYS = 7


def area() -> shapely.Geometry:
    """Berlin und der 10-km-Ring als eine Fläche in WGS84, beschnitten auf die Ausdehnung des TILDA-Exports."""
    parts = pd.concat([gpd.read_file(DISTRICTS_PATH).to_crs(CRS), gpd.read_file(EXTENSIONS_PATH).to_crs(CRS)])
    berlin = gpd.GeoSeries([shapely.union_all(parts.geometry.values)], crs=CRS).to_crs('EPSG:4326').iloc[0]
    export = [pyogrio.read_info(WAYS_DIR / f'{layer}.fgb')['total_bounds'] for layer in WAY_LAYERS]
    bounds = np.array(export)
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

    rows = []
    for feature in layer['features']:
        geometry = shapely.transform(shape(feature['geometry']), to_lonlat)
        properties = feature['properties']
        rows.append({
            'captured_at': properties.get('captured_at'),
            'is_pano': bool(properties.get('is_pano')),
            'geometry': geometry,
        })
    return rows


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


def load_ways(geometry_wgs84: shapely.Geometry) -> gpd.GeoDataFrame:
    """Mittellinien der OSM-Wege aus dem TILDA-Export, je osm_id eine Geometrie."""
    frames = []
    for layer in WAY_LAYERS:
        columns = ['osm_id', 'osm_type'] + (['prefix'] if layer == 'bikelanes' else [])
        gdf = gpd.read_file(WAYS_DIR / f'{layer}.fgb', columns=columns)
        if 'prefix' in gdf.columns:
            gdf = gdf[gdf['prefix'].isna()]
        frames.append(gdf[gdf['osm_type'] == 'W'][['osm_id', 'geometry']])
    ways = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=frames[0].crs)
    ways = ways.drop_duplicates('osm_id').to_crs(CRS)
    inside = gpd.GeoSeries([geometry_wgs84], crs='EPSG:4326').to_crs(CRS).iloc[0]
    ways = ways[ways.intersects(inside)].reset_index(drop=True)
    logging.info(f'{len(ways)} OSM-Wege im Gebiet')
    return ways


def share_in(ways: gpd.GeoDataFrame, buffers: np.ndarray) -> np.ndarray:
    """Längenanteil jedes Wegs in der Vereinigung der Puffer."""
    share = np.zeros(len(ways))
    if len(buffers) == 0:
        return share
    way_pos, buffer_pos = shapely.STRtree(buffers).query(ways.geometry.values, predicate='intersects')
    hits = pd.Series(buffer_pos).groupby(way_pos).agg(list)
    geometries = ways.geometry.values
    for pos, members in hits.items():
        mask = buffers[members[0]] if len(members) == 1 else shapely.union_all(buffers[members])
        share[pos] = shapely.length(shapely.intersection(geometries[pos], mask))
    return share / np.maximum(shapely.length(geometries), 1e-9)


def coverage(ways: gpd.GeoDataFrame, sequences: gpd.GeoDataFrame, since: pd.Timestamp) -> pd.DataFrame:
    recent = sequences[sequences['captured_at'] >= since].to_crs(CRS)
    logging.info(f'{len(recent)} Sequenzstücke ab {since.date()}')
    result = pd.DataFrame({'osm_id': ways['osm_id'].values})
    for variant, is_pano in (('pano', True), ('regular', False)):
        part = recent[recent['is_pano'] == is_pano]
        # Puffer je Kachelstück; vereinigt wird erst je Weg
        buffers = shapely.buffer(part.geometry.values, BUFFER_M)
        result[f'anteil_{variant}'] = share_in(ways, buffers).round(3)
    result['mapillary_coverage'] = np.select(
        [result['anteil_pano'] >= MIN_SHARE, result['anteil_regular'] >= MIN_SHARE], ['pano', 'regular'], None)
    covered = result[result['mapillary_coverage'].notna()]
    return covered[['osm_id', 'mapillary_coverage', 'anteil_pano', 'anteil_regular']].sort_values('osm_id')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--since', default=SINCE_DEFAULT,
                        help=f'Fotos ab diesem Tag zählen (Standard {SINCE_DEFAULT})')
    parser.add_argument('--output', type=Path, default=OUTPUT_DIR / 'mapillary_abdeckung.csv',
                        help='Zieldatei, die Metadaten liegen daneben als .json; für Vergleichsläufe mit --since '
                             'eine andere Datei angeben, befahrungsbedarf liest die Standarddatei')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')

    token = os.environ.get('MAPILLARY_TOKEN', '').strip().strip('"\'')
    if not token:
        sys.exit('MAPILLARY_TOKEN fehlt (Client-Token von mapillary.com/dashboard/developers)')
    since = pd.Timestamp(date.fromisoformat(args.since), tz='Europe/Berlin')

    geometry = area()
    tiles = tiles_for(geometry, ZOOM)
    sequences = load_sequences(tiles, token)
    ways = load_ways(geometry)
    result = coverage(ways, sequences, since)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(args.output, index=False)
    newest = sequences['captured_at'].max()
    meta = {
        'erstellt': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'fotos_ab': since.date().isoformat(),
        'juengstes_foto': newest.date().isoformat() if pd.notna(newest) else None,
        'tilda_export': json.loads((WAYS_DIR / 'tilda_export.json').read_text())
        if (WAYS_DIR / 'tilda_export.json').exists() else None,
        'puffer_m': BUFFER_M,
        'mindestanteil': MIN_SHARE,
        'kacheln': len(tiles),
        'wege_im_gebiet': len(ways),
        'wege_abgedeckt': result['mapillary_coverage'].value_counts().to_dict(),
    }
    args.output.with_suffix('.json').write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n')
    logging.info(f"Geschrieben: {args.output} ({meta['wege_abgedeckt']})")


if __name__ == '__main__':
    main()
