#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_rvn_check.py
--------------------------------------------------------------------
Builds the node file for the second rating round on the Radvorrangnetz: the dataset (Gebiet)
`berlin-rvn-check` of the Knotenpunkt app. It joins two reasons to check a node again:

- ML: the model sees a change on the aerial image 2026 against the rating of 2025
  (infravelo-ml-knotenpunkte, 07_bestand_differenz.py, column `ml_aenderungen`)
- LSA: a traffic signal was built or rebuilt in 2026 (analysis of the LSA commissionings 2026 by
  infraVelo, column `handlung`, only signals with a node on the Radvorrangnetz)

Geometry and attributes come from knotenpunkte_gesamt.geojson, so the file has the same columns as
knotenpunkte_bewerten.geojson. One text column `pruefhinweis` names the reason (`Anlass ML`, `Anlass LSA`)
and what to check. For a new signal (Maßnahmenart Neubau) LSA_KP is left empty: the value of 2025 is outdated.
Nodes that are no longer in the dataset (delivered 2025, not in today's network) and signals without a
node are left out and reported.

No ML proposals are written; the app shows all attributes of a node without proposals.

INPUT:
- knotenpunkte/output/knotenpunkte_gesamt.geojson (build_knotenpunkte.py)
- --ml:  knoten.geojson of infravelo-ml-knotenpunkte (_output/app_rvn_2026/)
- --lsa: lsa_inbetriebnahmen_2026_rvn.geojson (project folder, Auswertung RVN)

OUTPUT:
- knotenpunkte/output/knotenpunkte_rvn_check.geojson (WGS84), import file for the dataset berlin-rvn-check

USAGE:
    python knotenpunkte/build_rvn_check.py
    python knotenpunkte/build_rvn_check.py --ml <knoten.geojson> --lsa <lsa_..._rvn.geojson>
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE_DIR = HERE.parent.parent
NODES_PATH = HERE / "output" / "knotenpunkte_gesamt.geojson"
OUTPUT_PATH = HERE / "output" / "knotenpunkte_rvn_check.geojson"
ML_PATH = CODE_DIR / "infravelo-ml-knotenpunkte" / "_output" / "app_rvn_2026" / "knoten.geojson"
LSA_PATH = (Path.home() / "Projekte" / "infraVelo 2026 REN+" / "Datenbereitstellung von infraVelo"
            / "2026 LSA Inbetriebnahmen" / "Auswertung RVN" / "lsa_inbetriebnahmen_2026_rvn.geojson")
DATASET = "berlin-rvn-check"
NODE_ID = "Knotenpunkt‐ID"  # U+2010 like the delivery 2025
HINT = "pruefhinweis"


def read_features(path):
    if not path.exists():
        sys.exit(f"Missing input: {path}")
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def ml_hints(features):
    """{node id: 'Anlass ML: …'} for every node with a change seen by the model."""
    return {str(f["properties"][NODE_ID]): f"Anlass ML: {f['properties']['ml_aenderungen']}"
            for f in features if f["properties"].get("ml_aenderungen")}


def lsa_hints(features):
    """({node id: 'Anlass LSA …'}, node ids of new signals, signals without node)."""
    hints, new_signal, without_node = {}, set(), []
    for f in features:
        p = f["properties"]
        node_id = p.get(NODE_ID)
        if not node_id:
            without_node.append(f"{p['lsa_id']} {p.get('verkehrsknoten') or ''}".strip())
            continue
        node_id = str(node_id)
        hint = f"Anlass LSA {p['lsa_id']}: {p['handlung']}"
        hints[node_id] = f"{hints[node_id]}; {hint}" if node_id in hints else hint
        if p.get("massnahmenart") == "Neubau":
            new_signal.add(node_id)
    return hints, new_signal, without_node


def build(nodes, ml, lsa):
    """The features of the check file, in the order of knotenpunkte_gesamt, and the ids not found."""
    lsa_by_node, new_signal, _ = lsa
    wanted = set(ml) | set(lsa_by_node)
    out = []
    for f in nodes:
        node_id = str(f["properties"][NODE_ID])
        if node_id not in wanted:
            continue
        properties = dict(f["properties"])
        properties[HINT] = " | ".join(h for h in (ml.get(node_id), lsa_by_node.get(node_id)) if h)
        if node_id in new_signal:
            properties["LSA_KP"] = None
        out.append({"type": "Feature", "geometry": f["geometry"], "properties": properties})
    found = {str(f["properties"][NODE_ID]) for f in out}
    return out, sorted(wanted - found)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s", force=True)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ml", type=Path, default=ML_PATH, help=f"ML changes, default {ML_PATH}")
    parser.add_argument("--lsa", type=Path, default=LSA_PATH, help=f"LSA analysis, default {LSA_PATH}")
    args = parser.parse_args()

    ml = ml_hints(read_features(args.ml))
    lsa = lsa_hints(read_features(args.lsa))
    features, missing = build(read_features(NODES_PATH), ml, lsa)
    lsa_by_node, new_signal, without_node = lsa

    both = set(ml) & set(lsa_by_node)
    logging.info(f"ML: {len(ml)} nodes, LSA: {len(lsa_by_node)} nodes, both: {len(both)} {sorted(both)}")
    logging.info(f"New signals, LSA_KP left empty: {sorted(new_signal)}")
    if without_node:
        logging.info(f"Signals without node, left out: {without_node}")
    if missing:
        logging.warning(f"{len(missing)} nodes not in {NODES_PATH.name} (not in today's network), left out: {missing}")

    collection = {
        "type": "FeatureCollection",
        "metadata": {
            "dataset": DATASET,
            "region": "Berlin, Radvorrangnetz: Prüfung ML-Änderungen und LSA-Inbetriebnahmen 2026",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "infravelo-radnetz knotenpunkte/build_rvn_check.py",
        },
        "features": features,
    }
    OUTPUT_PATH.write_text(json.dumps(collection, ensure_ascii=False) + "\n", encoding="utf-8")
    logging.info(f"Written: {OUTPUT_PATH} ({len(features)} nodes)")


if __name__ == "__main__":
    main()
