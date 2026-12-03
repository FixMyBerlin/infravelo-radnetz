#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
merge_bewertungen.py
--------------------------------------------------------------------
Merges the ratings of the Knotenpunkt app into the node dataset (delivery state).

The ratings come from the KV database of the app (kv_ratings.py, dataset berlin). Every completely rated node (status = complete) is taken over; a rating of the app
replaces the values of 2025. App and dataset use the same attributes and values;
KP_HVS and LSA_KP from the app replace the derived values.

INPUT:
- knotenpunkte/output/knotenpunkte_gesamt.gpkg (build_knotenpunkte.py)
- KV database of the Knotenpunkt app

OUTPUT:
- knotenpunkte/output/knotenpunkte_abgabe.gpkg (layer: knotenpunkte) / .geojson (WGS84), the columns of
  knotenpunkte_gesamt.gpkg plus `bewertungsstand`: 2025 (rated in the delivery 2025), App (rated in the
  Knotenpunkt app) or offen (not rated yet, also a node of 2025 without rating; its rating fields stay empty)
- knotenpunkte/output/knotenpunkte_abgabe_kv.json: state of the KV read (dataset, entries, last change), for --pruefen

--pruefen only checks whether knotenpunkte_abgabe.gpkg is current and writes nothing. Exit code 0: current;
10: ratings changed in the KV database since the last merge (one small request, `updated_since`);
11: a merge is needed anyway (no knotenpunkte_abgabe.gpkg, other dataset, or knotenpunkte_gesamt.gpkg is newer).
processing/2_process_tilda.sh uses it to ask before it merges.

USAGE:
    python knotenpunkte/merge_bewertungen.py                        # ratings from the KV database
    python knotenpunkte/merge_bewertungen.py --dataset test-gebiet
    python knotenpunkte/merge_bewertungen.py --pruefen                # is knotenpunkte_abgabe.gpkg current?
"""

import argparse
import json
import logging
import sys

import geopandas as gpd
import pandas as pd

from build_knotenpunkte import (BINARY_COLUMNS, DERIVED_COLUMNS, FINAL_COLUMNS, NODE_ID, OUTPUT_DIR, OUTPUT_LAYER,
                                OUTPUT_PATH, id_text)
import virtuelle_knotenpunkte as vk  # path set by build_knotenpunkte
from kv_ratings import DATASET, changes_since, fetch_ratings

OUTPUT_DELIVERY_PATH = OUTPUT_DIR / "knotenpunkte_abgabe.gpkg"
STATUS_COLUMN = "bewertungsstand"
DELIVERY_COLUMNS = [*FINAL_COLUMNS[:FINAL_COLUMNS.index("bearbeitet_2025") + 1], STATUS_COLUMN,
                    *FINAL_COLUMNS[FINAL_COLUMNS.index("bearbeitet_2025") + 1:]]
STATE_PATH = OUTPUT_DIR / "knotenpunkte_abgabe_kv.json"
CURRENT, KV_CHANGED, MERGE_NEEDED = 0, 10, 11

# Ratings of the app; KP_HVS and LSA_KP (DERIVED_COLUMNS) only where set
RATED_COLUMNS = ["Mar_RVF_KP", "Furt_rot", "Fl_Linksab", "vorgez_Fl", "RFS_Mitte",
                 "KP_Nichtbetrachten", "Mapillary-ID", "Kommentar"]
def complete_ratings(ratings):
    """The complete ratings indexed by node id; old virtual ids (V…) renamed."""
    ratings = ratings.copy()
    ratings["node_id"] = ratings["node_id"].map(id_text)
    # Ratings from before the renumbering still carry the old V id
    old_to_new = vk.old_to_new()
    renamed = ratings["node_id"].isin(old_to_new.keys())
    if renamed.any():
        logging.info(f"{renamed.sum()} virtual nodes with old id renamed: "
                     f"{dict(zip(ratings.loc[renamed, 'node_id'], ratings.loc[renamed, 'node_id'].map(old_to_new)))}")
        ratings.loc[renamed, "node_id"] = ratings.loc[renamed, "node_id"].map(old_to_new)
    logging.info(f"Ratings: {len(ratings)} nodes, status {ratings['status'].value_counts().to_dict()}, "
                 f"qa {ratings['qa'].value_counts().to_dict()}")
    complete = ratings[ratings["status"] == "complete"]
    twice = complete["node_id"].duplicated(keep="last")
    if twice.any():
        logging.warning(f"{twice.sum()} nodes rated under the old and the new id, the last rating counts: "
                        f"{sorted(complete.loc[twice, 'node_id'])[:10]}")
    return complete[~twice].set_index("node_id")


def check(dataset, delivery=OUTPUT_DELIVERY_PATH, state_path=STATE_PATH, nodes_path=OUTPUT_PATH,
          changes=changes_since):
    """(exit code, message): is the delivery state current with the KV database and the node list?"""
    if not delivery.exists() or not state_path.exists():
        return MERGE_NEEDED, f"{delivery.name} fehlt"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state.get("dataset") != dataset:
        return MERGE_NEEDED, f"{delivery.name} hat die Bewertungen von {state.get('dataset')}, nicht {dataset}"
    if nodes_path.exists() and delivery.stat().st_mtime < nodes_path.stat().st_mtime:
        return MERGE_NEEDED, f"{nodes_path.name} ist neuer als {delivery.name}"
    changed = changes(state)
    if changed:
        return KV_CHANGED, (f"{len(changed)} Bewertungen in der Knotenpunkt-App geändert seit {state['updated_at']} "
                            f"(z. B. {', '.join(sorted(changed)[:3])})")
    return CURRENT, f"keine neuen Bewertungen seit {state['updated_at']}"


def merge(nodes, ratings):
    rated_2025 = nodes.loc[(nodes["bearbeitet_2025"] == "ja") & nodes["KP_Nichtbetrachten"].notna(), NODE_ID]
    replaced = ratings.index.isin(rated_2025)
    if replaced.any():
        logging.info(f"{replaced.sum()} nodes rated in 2025 get the rating of the app: "
                     f"{sorted(ratings.index[replaced])[:10]}")
    unknown = ~ratings.index.isin(nodes[NODE_ID])
    if unknown.any():
        logging.warning(f"{unknown.sum()} rated nodes are missing in the dataset: {sorted(ratings.index[unknown])[:10]}")
    ratings = ratings[~unknown]

    rows = nodes[NODE_ID].isin(ratings.index)
    source = ratings.reindex(nodes.loc[rows, NODE_ID])
    source.index = nodes.index[rows]
    for column in RATED_COLUMNS:
        if column in source.columns:
            nodes.loc[rows, column] = source[column]
    for column in DERIVED_COLUMNS:
        # Skipped nodes have no values, then the derived value stays
        values = source[column].dropna().astype(int) if column in source.columns else pd.Series(dtype=int)
        nodes.loc[values.index, column] = values
        if column == "LSA_KP":
            nodes.loc[values.index, "LSA_Konflikt"] = None
    # ist_virtuell only comes from the register of virtual nodes, never from the app
    # (data/VIRTUELLE-KNOTENPUNKTE.md); a value of the app is only reported
    if "ist_virtuell" in source.columns:
        differs = source["ist_virtuell"].fillna(0).astype(int) != nodes.loc[rows, "ist_virtuell"].fillna(0).astype(int)
        if differs.any():
            logging.warning(f"{differs.sum()} nodes with a different ist_virtuell from the app, ignored: "
                            f"{sorted(nodes.loc[differs[differs].index, NODE_ID])[:10]}")

    nodes[STATUS_COLUMN] = "offen"
    # A node of the delivery 2025 without KP_Nichtbetrachten was never rated (e.g. virtual nodes of 2025)
    nodes.loc[(nodes["bearbeitet_2025"] == "ja") & nodes["KP_Nichtbetrachten"].notna(), STATUS_COLUMN] = "2025"
    nodes.loc[rows, STATUS_COLUMN] = "App"
    logging.info(f"Taken over: {rows.sum()} nodes, still open: {(nodes[STATUS_COLUMN] == 'offen').sum()}")
    return nodes


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s", force=True)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", default=DATASET, help=f"dataset (Bereich) in the KV database, default {DATASET}")
    parser.add_argument("--pruefen", action="store_true", help="only check whether the delivery state is current")
    args = parser.parse_args()
    if args.pruefen:
        code, message = check(args.dataset)
        print(message)
        sys.exit(code)

    nodes = gpd.read_file(OUTPUT_PATH, layer=OUTPUT_LAYER)
    missing = [c for c in FINAL_COLUMNS if c not in nodes.columns]
    if missing:
        sys.exit(f"{OUTPUT_PATH.name} is outdated (columns missing: {missing}): "
                 f"run ./1_build_ren_netz.sh or knotenpunkte/build_knotenpunkte.py first")
    # geopandas reads nullable integers back as float
    for column in [*BINARY_COLUMNS, "KP_Nichtbetrachten"]:
        nodes[column] = nodes[column].astype("Int64")
    ratings, state = fetch_ratings(args.dataset)
    nodes = merge(nodes, complete_ratings(ratings))

    nodes = nodes.astype({c: "Int64" for c in BINARY_COLUMNS})
    nodes["KP_Nichtbetrachten"] = pd.to_numeric(nodes["KP_Nichtbetrachten"]).astype("Int64")

    nodes = nodes[DELIVERY_COLUMNS]
    nodes.to_file(OUTPUT_DELIVERY_PATH, layer=OUTPUT_LAYER, driver="GPKG")
    logging.info(f"Written: {OUTPUT_DELIVERY_PATH}")
    geojson_path = OUTPUT_DELIVERY_PATH.with_suffix(".geojson")
    nodes.to_crs("EPSG:4326").to_file(geojson_path, driver="GeoJSON", COORDINATE_PRECISION=7)
    logging.info(f"Written: {geojson_path}")
    STATE_PATH.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
