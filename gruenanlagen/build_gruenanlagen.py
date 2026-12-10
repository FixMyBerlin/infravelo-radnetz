#!/usr/bin/env python3
"""
build_gruenanlagen.py
--------------------------------------------------------------------
Builds the public green spaces (Grünanlagen) that the REN+ runs through, for the flag in_gruenanlage of
Datensatz B and C (processing/helpers/gruenanlagen.py). See gruenanlagen/README.md.

Output: gruenanlagen/output/gruenanlagen.gpkg (EPSG:25833), layer gruenanlagen: the Grünanlagenbestand Berlin of the
Geoportal (WFS gruenanlagen, dl-de/zero-2.0) without "entwidmet", only the areas the REN+ touches.

Usage (from the project root):
    .venv/bin/python gruenanlagen/build_gruenanlagen.py
"""

import argparse
import json
import logging
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "gruenanlagen" / "output" / "gruenanlagen.gpkg"
NETZ = ROOT / "ren-network" / "output" / "ren_netz.gpkg"
NETZ_LAYER = "ren_netz"
CRS = "EPSG:25833"
LAYER = "gruenanlagen"

WFS = "https://gdi.berlin.de/services/wfs/gruenanlagen"
WFS_LAYER = "gruenanlagen:gruenanlagen"
WFS_TIMEOUT_S = 300
# widmung values of the Geoportal: gewidmet, in Widmung, künftige Widmung, blank, entwidmet
WIDMUNG_AUSGESCHLOSSEN = {"entwidmet"}



def lade_geoportal():
    query = urllib.parse.urlencode({
        "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": WFS_LAYER,
        "OUTPUTFORMAT": "application/json", "SRSNAME": CRS})
    logging.info(f"Geoportal: {WFS} ({WFS_LAYER})")
    with urllib.request.urlopen(f"{WFS}?{query}", timeout=WFS_TIMEOUT_S) as response:
        collection = json.loads(response.read().decode("utf-8"))
    if not collection.get("features"):
        raise SystemExit(f"Der WFS {WFS} lieferte keine Grünanlagen")
    erwartet = collection.get("numberMatched")
    if isinstance(erwartet, int) and erwartet != len(collection["features"]):
        raise SystemExit(f"Der WFS {WFS} lieferte {len(collection['features'])} von {erwartet} Grünanlagen "
                         "(Seitenlimit des Servers?)")
    gdf = gpd.GeoDataFrame.from_features(collection["features"], crs=CRS)
    gdf["widmung"] = gdf["widmung"].fillna("").str.strip()
    gdf = gdf[~gdf["widmung"].isin(WIDMUNG_AUSGESCHLOSSEN)]
    gdf = gpd.GeoDataFrame({
        "id": gdf["kennzeich"].str.strip(),
        "name": gdf["namenr"].str.strip(),
        "widmung": gdf["widmung"].replace("", None),
        "bezirk": gdf["bezirkname"].str.strip(),
        "katasterflaeche_m2": gdf["katasterfl"],
        "quelle": "Geoportal Berlin, Grünanlagenbestand (dl-de/zero-2.0)",
    }, geometry=gdf.geometry.make_valid(), crs=CRS)
    return gdf



def nur_am_netz(flaechen, netz):
    """Areas that at least one REN+ edge intersects."""
    treffer = gpd.sjoin(flaechen, netz[["geometry"]], how="inner", predicate="intersects")
    return flaechen.loc[sorted(set(treffer.index))]


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    if not NETZ.exists():
        raise SystemExit(f"{NETZ} fehlt. Zuerst ./1_build_ren_netz.sh")
    netz = gpd.read_file(NETZ, layer=NETZ_LAYER).to_crs(CRS)

    flaechen = lade_geoportal()
    am_netz = nur_am_netz(flaechen, netz).reset_index(drop=True)
    logging.info(f"{len(am_netz)} von {len(flaechen)} Grünanlagen berühren das REN+")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT.with_name(f"{OUTPUT.stem}.tmp{OUTPUT.suffix}")
    tmp.unlink(missing_ok=True)
    am_netz.to_file(tmp, layer=LAYER, driver="GPKG")
    tmp.replace(OUTPUT)
    logging.info(f"Geschrieben: {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
