#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
create_mask.py
--------------------------------------------------------------------
Erzeugt je eine Maskierung für das Gesamtnetz und das Kartierungs-Netz von
REN+: die Fläche Berlins und ihrer Zusatzflächen ohne einen Puffer um die Netzkanten. In der Karte
abgedunkelt dargestellt, bleibt so nur der Bereich entlang des Netzes sichtbar.

Entspricht der Maskierung des Radvorrangnetzes von 2025 (tilda-static-data,
region-berlin/radverkehrsnetz-vorrangnetz-mask), dort in QGIS erstellt:
Puffer 25 m, Differenz zu Berlin, vereinfachen.

The masks are for the Mapper, so they use the corrected networks of step 3 (position corrections of the app
Netzanpassungen, closer to OSM); the output names stay.

INPUT:
- ren-network/output/ren_netz_korrigiert.gpkg
- ren-network/output/ren_netz_kartierung_korrigiert.gpkg
- data/Berlin Bezirke.gpkg
- data/Berlin Bezirke Zusatzflächen.gpkg (the ring around Berlin, so the edges outside the boundary get a mask too)

OUTPUT (WGS84, je ein MultiPolygon):
- ren-network/output/ren_netz_maske.geojson
- ren-network/output/ren_netz_kartierung_maske.geojson
"""

import logging
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "ren-network" / "output"
DISTRICTS_PATH = ROOT / "data" / "Berlin Bezirke.gpkg"
EXTENSIONS_PATH = ROOT / "data" / "Berlin Bezirke Zusatzflächen.gpkg"
# Name of the mask file (without _maske.geojson) -> network file of step 3 (without extension), name of the mask
NETWORKS = {
    "ren_netz": ("ren_netz_korrigiert", "Berlin ohne REN+-Gesamtnetz"),
    "ren_netz_kartierung": ("ren_netz_kartierung_korrigiert", "Berlin ohne REN+-Kartierungsnetz"),
}

CRS = "EPSG:25833"
# Weniger als 25 m schneidet stellenweise separat geführte Radwege ab
BUFFER_M = 25
# Entspricht etwa der Toleranz von 0,0001 Grad der Maskierung von 2025
SIMPLIFY_M = 7

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def create_mask(output_name, network_name, mask_name, area):
    network = gpd.read_file(OUTPUT_DIR / f"{network_name}.gpkg").to_crs(CRS)
    # Edges excluded in the app stay in the Gesamtnetz file, but are not part of the network
    network = network[network["ausgeschlossen"] != "ja"]
    output_path = OUTPUT_DIR / f"{output_name}_maske.geojson"

    corridor = network.buffer(BUFFER_M).union_all()
    mask = area.difference(corridor).simplify(SIMPLIFY_M)

    result = gpd.GeoDataFrame({"name": [mask_name]}, geometry=[mask], crs=CRS).to_crs("EPSG:4326")
    result.to_file(output_path, driver="GeoJSON", COORDINATE_PRECISION=6)

    logging.info(f"Netz {network_name}: {len(network)} Kanten, Puffer {BUFFER_M} m, Vereinfachung {SIMPLIFY_M} m")
    logging.info(f"Maske: {len(mask.geoms)} Flächen, {mask.area / area.area:.0%} der Fläche Berlins mit Zusatzflächen, "
                 f"{output_path.stat().st_size / 1e6:.1f} MB")
    logging.info(f"Geschrieben: {output_path}")


def main():
    # Berlin and the ring around it, so edges outside the boundary (area Umland of the Zuteilung) are masked too
    area = pd.concat([gpd.read_file(path).to_crs(CRS).geometry for path in (DISTRICTS_PATH, EXTENSIONS_PATH)])
    area = area.union_all()
    for output_name, (network_name, mask_name) in NETWORKS.items():
        create_mask(output_name, network_name, mask_name, area)


if __name__ == "__main__":
    main()
