#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
compare_attributes.py
--------------------------------------------------------------------
Compares the node ratings (2025 and 2026, without KP_Nichtbetrachten = 1) with OSM and, for signals, with the
Open Data of Berlin. Read-only. Each attribute of a node gets one verdict:

- agrees / contradicts: the sources say enough about this node
- unknown: they do not, e.g. fewer than two bicycle crossings with a marking tag

| attribute  | source |
|---|---|
| KP_HVS     | OSM street of class tertiary or higher within 10 m |
| LSA_KP     | signal in OSM and Open Data within 25 m = yes, in neither = no, in one = unknown |
| Mar_RVF_KP | bicycle crossings over a street within 30 m, `crossing:markings` |
| Furt_rot   | the same crossings, `surface:colour` |
| RFS_Mitte  | `cycleway:lanes` / `bicycle:lanes` with a lane between car lanes within 30 m; missing tag = unknown |
| Fl_Linksab | `cycleway=asl` (ARAS) within 40 m, only against "keine"; missing tag = unknown |
| vorgez_Fl  | no OSM tag, only the rule: not without a signal |

Two rules need no source: red crossing without a marked crossing, and vorgez_Fl without LSA_KP.

OUTPUT: output/osm_check/attribute_contradictions.csv, and the table of verdicts on the console

USAGE: python knotenpunkte/osm_check/compare_attributes.py --osm berlin-latest.osm.pbf [--nodes …] [--lsa …]
"""

import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd
from osm_features import MAIN_STREETS, read_osm, within
from rated_nodes import KNOTENPUNKTE, NODES_PATH, ROOT, load_rated_nodes

LSA_PATH = ROOT / "data" / "netzquellen" / "lsa.gpkg"
OUTPUT_DIR = KNOTENPUNKTE / "output" / "osm_check"
PRESENT = ("teilweise", "gänzlich")


def crossing_verdict(value, yes, no, unknown):
    """Verdict on a keine/teilweise/gänzlich value from the number of crossings with yes, no and unknown."""
    complete = yes + no >= 2 and unknown == 0
    if value == "keine":
        return "contradicts" if yes else "agrees" if complete else "unknown"
    return "agrees" if yes else "contradicts" if complete else "unknown"


def source_verdict(value, source):
    """Verdict on a yes/no value; `source` is True, False or None (says nothing)."""
    if source is None or pd.isna(value):
        return "unknown"
    return "agrees" if bool(value) == source else "contradicts"


def compare(nodes, osm, lsa):
    """`nodes` with one column `verdict_<attribute>` each."""
    nodes = nodes.copy()

    def near(features, radius):
        return nodes["id"].isin(within(features[["geometry"]], nodes, radius)["id"])

    main = near(osm["streets"][osm["streets"]["tags"].map(lambda t: t["highway"] in MAIN_STREETS)], 10)
    nodes["verdict_KP_HVS"] = [source_verdict(v, s) for v, s in zip(nodes["KP_HVS"], main)]
    signals = zip(nodes["LSA_KP"], near(osm["signals"], 25), near(lsa, 25))
    nodes["verdict_LSA_KP"] = [source_verdict(v, a if a == b else None) for v, a, b in signals]
    crossings = within(osm["bike_crossings"][["marked", "red", "geometry"]], nodes, 30)
    for attribute, column in (("Mar_RVF_KP", "marked"), ("Furt_rot", "red")):
        counts = [nodes["id"].map(hit.groupby(crossings["id"]).sum()).fillna(0)
                  for hit in (crossings[column].eq(True), crossings[column].eq(False), crossings[column].isna())]
        nodes[f"verdict_{attribute}"] = [crossing_verdict(*row) for row in zip(nodes[attribute], *counts)]
    for attribute, seen in (("RFS_Mitte", near(osm["middle_lanes"], 30)), ("Fl_Linksab", near(osm["advanced_stops"], 40))):
        nodes[f"verdict_{attribute}"] = [source_verdict(v in PRESENT, True if s else None)
                                         for v, s in zip(nodes[attribute], seen)]
    nodes["rule_red_without_crossing"] = nodes["Mar_RVF_KP"].eq("keine") & nodes["Furt_rot"].isin(PRESENT)
    nodes["rule_advanced_without_signal"] = nodes["vorgez_Fl"].isin(PRESENT) & nodes["LSA_KP"].eq(0)
    return nodes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--osm", type=Path, required=True, help="OSM extract of Berlin (.osm.pbf)")
    parser.add_argument("--nodes", type=Path, default=NODES_PATH)
    parser.add_argument("--lsa", type=Path, default=LSA_PATH)
    parser.add_argument("--out", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    nodes = load_rated_nodes(args.nodes)
    nodes = nodes[nodes["KP_Nichtbetrachten"].eq(0)]
    result = compare(nodes, read_osm(args.osm), gpd.read_file(args.lsa))

    verdicts = [c for c in result if c.startswith("verdict_")]
    rules = [c for c in result if c.startswith("rule_")]
    for name, part in [("all networks", result), *result.groupby("radverkehrsnetz")]:
        for rated, rows in part.groupby("rated"):
            print(f"\n{name}, rated {rated}: {len(rows)} nodes")
            print(pd.DataFrame({c[8:]: rows[c].value_counts() for c in verdicts}).fillna(0).astype(int).T.to_string())
            print({c: int(rows[c].sum()) for c in rules})
    long = [result.loc[result[c].eq("contradicts"), ["id", "radverkehrsnetz", "rated"]].assign(
                attribute=c[8:], value=result[c[8:]], reason="source") for c in verdicts]
    long += [result.loc[result[c], ["id", "radverkehrsnetz", "rated"]].assign(
                attribute=a, value=result[a], reason="rule") for c, a in zip(rules, ("Furt_rot", "vorgez_Fl"))]
    args.out.mkdir(parents=True, exist_ok=True)
    pd.concat(long).to_csv(args.out / "attribute_contradictions.csv", index=False)


if __name__ == "__main__":
    main()
