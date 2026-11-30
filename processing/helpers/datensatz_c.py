"""
Datensatz C (aggregierte Kanten, start_aggregation.py) lesen.

Seit 2026-11 hat Datensatz C wie Datensatz B genau einen Layer mit beiden Richtungen (`ri` 0 = Hinrichtung,
1 = Gegenrichtung). Ältere Dateien (Lieferung 2025, Läufe bis 2026-11) haben zwei Layer `hinrichtung` und
`gegenrichtung`; sie werden zusammengeführt, damit Vergleiche mit alten Läufen weiter gehen.
"""
import geopandas as gpd
import pandas as pd
import pyogrio

ALTE_LAYER = ("hinrichtung", "gegenrichtung")


def layers(path):
    """Layer, die zusammen Datensatz C bilden: die zwei alten Richtungs-Layer, falls vorhanden, sonst alle."""
    namen = [str(n) for n in pyogrio.list_layers(path)[:, 0]]
    alte = [n for n in ALTE_LAYER if n in namen]
    return alte or namen


def read_datensatz_c(path, **kwargs):
    """Liest Datensatz C als ein GeoDataFrame, egal ob mit einem Layer oder den zwei alten Richtungs-Layern."""
    teile = [gpd.read_file(path, layer=layer, **kwargs) for layer in layers(path)]
    if len(teile) == 1:
        return teile[0]
    crs = teile[0].crs
    teile = [t.to_crs(crs) if t.crs != crs else t for t in teile]
    return gpd.GeoDataFrame(pd.concat(teile, ignore_index=True), geometry="geometry", crs=crs)
