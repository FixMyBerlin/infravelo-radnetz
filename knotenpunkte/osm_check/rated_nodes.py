"""Today's nodes with their valid rating: the app (KV database, read-only) wins over the delivery of 2025.

Adds to every node of knotenpunkte_gesamt.gpkg: `id`, `rated` (2025, 2026 or None), `dataset` (area of the app) and
the rating in the columns of ATTRIBUTES, `KP_Nichtbetrachten` and `Mapillary-ID`. Nobody's name is read into it.
"""

import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

KNOTENPUNKTE = Path(__file__).resolve().parent.parent
ROOT = KNOTENPUNKTE.parent
sys.path.append(str(KNOTENPUNKTE))

from kv_ratings import fetch_ratings  # noqa: E402
from merge_bewertungen import DATASETS, combine, complete_ratings  # noqa: E402

NODES_PATH = KNOTENPUNKTE / "output" / "knotenpunkte_gesamt.gpkg"
NODE_ID = "Knotenpunkt‐ID"  # U+2010 like the delivery 2025
ATTRIBUTES = ["KP_HVS", "LSA_KP", "Mar_RVF_KP", "Furt_rot", "RFS_Mitte", "Fl_Linksab", "vorgez_Fl"]
RATING_FIELDS = [*ATTRIBUTES, "KP_Nichtbetrachten", "Mapillary-ID"]


def with_ratings(nodes, ratings):
    """`nodes` (values of 2025) with the app `ratings` (index = node id, column `dataset`) laid over them."""
    nodes = nodes.assign(id=nodes[NODE_ID].astype(str))
    in_app = nodes["id"].isin(ratings.index)
    for field in RATING_FIELDS:
        nodes[field] = nodes[field].where(~in_app, nodes["id"].map(ratings[field]))
    nodes["dataset"] = nodes["id"].map(ratings["dataset"])
    nodes["rated"] = None
    nodes.loc[nodes["bearbeitet_2025"].eq("ja") & nodes["KP_Nichtbetrachten"].notna(), "rated"] = "2025"
    nodes.loc[in_app, "rated"] = "2026"
    return nodes


def load_rated_nodes(path=NODES_PATH):
    by_dataset = [(dataset, complete_ratings(fetch_ratings(dataset)[0])) for dataset in DATASETS]
    ratings = combine(by_dataset)
    # combine() drops the dataset; a later one wins there too
    ratings["dataset"] = pd.Series({node: dataset for dataset, rows in by_dataset for node in rows.index})
    nodes = with_ratings(gpd.read_file(path), ratings)
    return nodes[nodes["rated"].notna()].reset_index(drop=True)
