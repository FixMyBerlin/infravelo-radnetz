"""
Mapillary-Abdeckung je Weg aus dem Fotostand (mapillary-abdeckung/data/mapillary_sequenzen_<stand>.fgb).

Verfahren und Werte wie vizsim/mapillary_coverage (Quelle von `mapillary_coverage` in TILDA): Sequenzen ab dem
Stichtag mit 10 m Puffer, ein Weg ist abgedeckt, wenn mindestens 60 % seiner Länge im Puffer liegen, Panorama vor
normal. Anders als bei vizsim zählen alle Fotos ab einem festen Stichtag statt der letzten 30 Monate.

befahrungsbedarf/build.py rechnet damit die Abdeckung der Wege seines TILDA-Exports; download_sequences.py erzeugt
den Fotostand.
"""

import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR.parent / 'data'))
from download_inputs import mapillary_path  # noqa: E402

# Leistungsbeschreibung: Fotos nicht älter als aus 2024
SINCE = '2024-01-01'
# Werte wie in vizsim/mapillary_coverage (config/default.toml)
BUFFER_M = 10
MIN_SHARE = 0.6
CRS = 'EPSG:25833'


def load_sequences(path: Path | None = None) -> gpd.GeoDataFrame:
    """Sequenzen des Fotostands (MAPILLARY_STAND in data/download_inputs.py)."""
    path = path or mapillary_path()
    if not path.exists():
        sys.exit(f'{path} fehlt: .venv/bin/python data/download_inputs.py lädt den Fotostand aus dem Drive')
    sequences = gpd.read_file(path)
    sequences['captured_at'] = pd.to_datetime(sequences['captured_at'], utc=True)
    return sequences


def share_in(geometries: np.ndarray, buffers: np.ndarray) -> np.ndarray:
    """Längenanteil jeder Geometrie in der Vereinigung der Puffer."""
    share = np.zeros(len(geometries))
    if len(buffers) == 0 or len(geometries) == 0:
        return share
    way_pos, buffer_pos = shapely.STRtree(buffers).query(geometries, predicate='intersects')
    hits = pd.Series(buffer_pos).groupby(way_pos).agg(list)
    for pos, members in hits.items():
        mask = buffers[members[0]] if len(members) == 1 else shapely.union_all(buffers[members])
        share[pos] = shapely.length(shapely.intersection(geometries[pos], mask))
    return share / np.maximum(shapely.length(geometries), 1e-9)


def coverage(ways: gpd.GeoDataFrame, sequences: gpd.GeoDataFrame, since: str = SINCE) -> pd.DataFrame:
    """
    Je Weg anteil_pano, anteil_regular und mapillary_coverage (pano, regular oder None). Index wie ways.
    Gemessen an der Geometrie der Wege, für die Mittellinie eines OSM-Wegs wie bei vizsim.
    """
    start = pd.Timestamp(since, tz='Europe/Berlin')
    recent = sequences[sequences['captured_at'] >= start].to_crs(CRS)
    geometries = ways.to_crs(CRS).geometry.values
    result = pd.DataFrame(index=ways.index)
    for variant, is_pano in (('pano', True), ('regular', False)):
        part = recent[recent['is_pano'] == is_pano]
        result[f'anteil_{variant}'] = share_in(geometries, shapely.buffer(part.geometry.values, BUFFER_M)).round(3)
    covered = np.select([result['anteil_pano'] >= MIN_SHARE, result['anteil_regular'] >= MIN_SHARE],
                        ['pano', 'regular'], '')
    result['mapillary_coverage'] = pd.Series([value or None for value in covered], index=ways.index, dtype=object)
    return result
