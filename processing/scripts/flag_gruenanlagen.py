#!/usr/bin/env python3
"""
flag_gruenanlagen.py
--------------------------------------------------------------------
Marks the rows of Datensatz B and C of the REN+ that run through a public green space (Grünanlage): column
in_gruenanlage with "NAME (ID) (WIDMUNG)" of the area, empty otherwise. The rule and the values are in
helpers/gruenanlagen.py; the areas come from gruenanlagen/build_gruenanlagen.py. It is a flag only: no check, no
change to fuehr or any other column.

execute_processing.sh runs it in step 5, after the back-mapping onto ren_netz.gpkg (the geometry the client gets)
and before the RVN subnetwork, which then carries the column. It rewrites the files in place and can run again on
an existing result (the column is replaced).

INPUT/OUTPUT (relative to processing/; with --clip <region> the file names get _<region>)
  B  output/snapping_converted_bikelanes_ren[_clip].fgb
  C  output/aggregated_rvn_final_ren[_clip].gpkg (one layer)
  areas  ../gruenanlagen/output/gruenanlagen.gpkg, layer gruenanlagen

Usage (from processing/):
    python scripts/flag_gruenanlagen.py [--clip neukoelln|norden|sueden] [--nur B|C]
"""

import argparse
import logging
import os
import sys
from pathlib import Path

import pyogrio

PROCESSING_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROCESSING_DIR))
from helpers import gruenanlagen  # noqa: E402
from helpers.netz import datensaetze  # noqa: E402


def flagge_datei(pfad, flaechen):
    """Adds the columns to every layer of pfad and writes the file in place (via a temporary file)."""
    pfad = Path(pfad)
    if not pfad.exists():
        raise SystemExit(f"{pfad} fehlt")
    layers = [name for name, _ in pyogrio.list_layers(pfad)]
    tmp = pfad.with_name(f"{pfad.stem}.tmp{pfad.suffix}")
    tmp.unlink(missing_ok=True)
    try:
        for i, layer in enumerate(layers):
            gdf = pyogrio.read_dataframe(pfad, layer=layer)
            gdf = gruenanlagen.ergaenze(gdf, flaechen)
            pyogrio.write_dataframe(gdf, tmp, layer=layer, append=i > 0)
            markiert = gdf[gruenanlagen.IN_GRUENANLAGE].notna()
            laenge_km = gdf.geometry[markiert].length.sum() / 1000
            logging.info(f"{pfad.name} ({layer}): {markiert.sum()} von {len(gdf)} Zeilen in Grünanlagen, {laenge_km:.1f} km")
        tmp.replace(pfad)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clip", choices=["neukoelln", "norden", "sueden"])
    parser.add_argument("--nur", choices=["B", "C"], help="only this dataset")
    parser.add_argument("--flaechen", default=gruenanlagen.FLAECHEN, help="areas (GeoPackage, layer gruenanlagen)")
    args = parser.parse_args()
    os.chdir(PROCESSING_DIR)
    logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    flaechen = gruenanlagen.lies_flaechen(args.flaechen)
    logging.info(f"{len(flaechen)} Grünanlagen aus {args.flaechen}")
    pfade = datensaetze("ren", args.clip)
    for name in (args.nur,) if args.nur else ("B", "C"):
        flagge_datei(pfade[name], flaechen)


if __name__ == "__main__":
    main()
