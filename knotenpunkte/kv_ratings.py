#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kv_ratings.py
--------------------------------------------------------------------
Reads the node ratings of the Knotenpunkt app directly from its KV database, read-only.
merge_bewertungen.py uses it by default instead of a GeoJSON export of the app.

    GET https://key-value-store.fixmycity.workers.dev/v1/projects/knotenpunkte/entries?tag={dataset}&limit=…&cursor=…
    headers X-Api-Key: <public key of the project>, Origin: http://127.0.0.1:33479

Base URL, project and API key are the public values of the app (infravelo-apps: shared/config/shared.const.ts and
knotenpunkte/src/config/app.const.ts); the key only selects the project, reads need no OSM login. The Origin is
the dev origin of the Knotenpunkt app, which the API allows. Paging and HTTP come from netzanpassungen/kv_entries.py.

One entry per rated node: id `{dataset}:{nodeId}`, tag `{dataset}`, `data` as in the app's
src/shared/ratings/schema.ts. Entries with id `_meta/…` or tag `kp-project-meta` describe the dataset and are
skipped. An entry whose data does not fit the fields merge_bewertungen.py needs is reported and skipped.

Result: a DataFrame with one row per node (`node_id` plus the rating fields, missing values empty) and the
state of the read (`{dataset, entries, updated_at}`, updated_at = the latest change of an entry). `changes_since`
asks the API only for the entries changed after such a state (`updated_since`), so a check costs one small request.
The app never deletes a rating, so a change is always a new or saved entry.

    .venv/bin/python knotenpunkte/kv_ratings.py                 # count the ratings of dataset berlin
    .venv/bin/python knotenpunkte/kv_ratings.py --dataset test-gebiet
"""

import argparse
import logging
import sys
import urllib.parse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "netzanpassungen"))

import kv_entries  # noqa: E402

KV_ENV = {
    "VITE_KV_BASE_URL": "https://key-value-store.fixmycity.workers.dev",
    "VITE_KV_PROJECT": "knotenpunkte",
    "VITE_KV_API_KEY": "kv_ab5ba57070b560b4680c862fdfb7dfde8e3f111f",
}
ORIGIN = "http://127.0.0.1:33479"
DATASET = "berlin"
META_PREFIX = "_meta/"
META_TAG = "kp-project-meta"

BINARY_FIELDS = ["KP_HVS", "LSA_KP", "KP_Nichtbetrachten", "Zurueckgestellt", "ist_virtuell"]
TERNARY_FIELDS = ["Mar_RVF_KP", "Furt_rot", "RFS_Mitte", "Fl_Linksab", "vorgez_Fl"]
TERNARY_VALUES = {"keine", "teilweise", "gänzlich"}
TEXT_FIELDS = ["Mapillary-ID", "Quelle", "Kommentar", "Kommentar_intern", "updated_by", "updated_at"]
STATUS_VALUES = {"incomplete", "complete"}
QA_VALUES = {"none", "confirmed", "corrected"}
# Defaults of the app schema for fields an entry may leave out
DEFAULTS = {"KP_Nichtbetrachten": 0, "Zurueckgestellt": 0, "ist_virtuell": 0, "qa": "none"}
COLUMNS = ["node_id", "status", "qa", *BINARY_FIELDS, *TERNARY_FIELDS, *TEXT_FIELDS]


def get_json(url, headers):
    """kv_entries' HTTP layer with the Origin of the Knotenpunkt app."""
    return kv_entries.http_get_json(url, {**headers, "Origin": ORIGIN})


def problem(data):
    """Why `data` is no usable rating, or None."""
    if not isinstance(data, dict):
        return "data is no object"
    if data.get("status") not in STATUS_VALUES:
        return f"status {data.get('status')!r}"
    if data.get("qa", "none") not in QA_VALUES:
        return f"qa {data.get('qa')!r}"
    for field in BINARY_FIELDS:
        value = data.get(field)
        if value is not None and (isinstance(value, bool) or value not in (0, 1)):
            return f"{field} {value!r}"
    for field in TERNARY_FIELDS:
        value = data.get(field)
        if value is not None and value not in TERNARY_VALUES:
            return f"{field} {value!r}"
    for field in TEXT_FIELDS:
        value = data.get(field)
        if value is not None and not isinstance(value, str):
            return f"{field} {value!r}"
    return None


def ratings_from_entries(entries, dataset):
    """Rows of the readable ratings of `dataset`; logs the unreadable entries."""
    prefix = f"{dataset}:"
    rows, unreadable = [], []
    for entry in entries:
        entry_id, tags = entry.get("id") or "", entry.get("tags") or []
        if entry_id.startswith(META_PREFIX) or META_TAG in tags:
            continue
        node_id = entry_id[len(prefix):].strip() if entry_id.startswith(prefix) else ""
        reason = "id not of the form {dataset}:{nodeId}" if not node_id else problem(entry.get("data"))
        if reason:
            unreadable.append(f"{entry_id or '?'} ({reason})")
            continue
        data = {**DEFAULTS, **entry["data"]}
        rows.append({"node_id": node_id, **{column: data.get(column) for column in COLUMNS[1:]}})
    if unreadable:
        logging.warning(f"KV database: {len(unreadable)} unreadable entries in {dataset} skipped: {unreadable[:10]}")
    ratings = pd.DataFrame(rows, columns=COLUMNS)
    duplicates = ratings["node_id"].duplicated(keep="last")
    if duplicates.any():
        logging.warning(f"KV database: {duplicates.sum()} node ids more than once, the last one counts: "
                        f"{sorted(ratings.loc[duplicates, 'node_id'])[:10]}")
        ratings = ratings[~duplicates]
    return ratings.reset_index(drop=True)


def latest_change(entries):
    """The latest `updated_at` of the entries (ISO text, sorts like time), or None."""
    return max((entry.get("updated_at") or "" for entry in entries), default="") or None


def fetch_ratings(dataset=DATASET, get_json=get_json, page_size=kv_entries.PAGE_SIZE):
    """All ratings of `dataset` from the KV database: (DataFrame with one row per node, state of the read)."""
    export = kv_entries.fetch_entries(dataset, env=KV_ENV, get_json=get_json, page_size=page_size)
    ratings = ratings_from_entries(export["entries"], dataset)
    state = {"dataset": dataset, "entries": len(export["entries"]), "updated_at": latest_change(export["entries"])}
    logging.info(f"KV database knotenpunkte, dataset {dataset}: {len(ratings)} ratings, last change {state['updated_at']}")
    return ratings, state


def changes_since(state, get_json=get_json):
    """Ids of the entries of `state['dataset']` changed after `state['updated_at']`."""
    base = KV_ENV["VITE_KV_BASE_URL"].rstrip("/")
    headers = {"X-Api-Key": KV_ENV["VITE_KV_API_KEY"], "Accept": "application/json", "User-Agent": kv_entries.USER_AGENT}
    query = {"tag": state["dataset"], "limit": kv_entries.PAGE_SIZE}
    if state.get("updated_at"):
        query["updated_since"] = state["updated_at"]
    changed = []
    for _ in range(kv_entries.MAX_PAGES):
        page = get_json(f"{base}/v1/projects/{KV_ENV['VITE_KV_PROJECT']}/entries?{urllib.parse.urlencode(query)}", headers)
        # updated_since may include the entry at exactly that time
        changed += [item["id"] for item in page.get("items") or []
                    if not state.get("updated_at") or (item.get("updated_at") or "") > state["updated_at"]]
        if not page.get("next_cursor"):
            return changed
        query["cursor"] = page["next_cursor"]
    raise SystemExit(f"KV database: more than {kv_entries.MAX_PAGES} pages of changes, stopped")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", default=DATASET, help=f"dataset (Bereich) of the app, default {DATASET}")
    args = parser.parse_args()
    ratings, _ = fetch_ratings(args.dataset)
    logging.info(f"status {ratings['status'].value_counts().to_dict()}, qa {ratings['qa'].value_counts().to_dict()}")
    complete = ratings[ratings["status"] == "complete"]
    logging.info(f"complete: KP_Nichtbetrachten {complete['KP_Nichtbetrachten'].value_counts().to_dict()}")


if __name__ == "__main__":
    main()
