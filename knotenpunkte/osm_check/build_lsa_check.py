#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_lsa_check.py
--------------------------------------------------------------------
Lists the rated nodes (2025 and 2026) whose signal rating (LSA_KP) does not fit OSM and the Open Data of Berlin,
and builds a node file to rate them again in the Knotenpunkt app, dataset `berlin-lsa-check`. Read-only.

A source has a signal when one lies within 25 m of the node. Groups:

- A  rated no, but both sources have a signal around the node (Open Data within 12 m, OSM signals on at least two
     streets and on both sides of the node), or vorgez_Fl is rated although it needs a signal
- B  rated yes, but neither source has a signal
- C  KP_Nichtbetrachten = 1, but the node has a signal (rated, or both sources as in A)
- D  rated no, both sources have a signal near the node: junction or only a pedestrian signal beside it?
- E  rated no, only one source has a signal (weak, only in the CSV)

OUTPUT (output/osm_check/):
- lsa_check.csv: all groups
- knotenpunkte_lsa_check.geojson: A to D, import file for the app, LSA_KP empty, reason in `pruefhinweis`
- knotenpunkte_lsa_check_vorschlaege.json: the other ratings of today as proposals for the app

merge_bewertungen.py does not read the dataset `berlin-lsa-check` yet. Before anyone rates it, add it to DATASETS there
and make sure the Mapillary-ID of the earlier rating survives.

USAGE: python knotenpunkte/osm_check/build_lsa_check.py --osm berlin-latest.osm.pbf [--nodes …] [--lsa …]
"""

import argparse
import json
import math
from pathlib import Path

import geopandas as gpd
import pandas as pd
from compare_attributes import LSA_PATH, OUTPUT_DIR, PRESENT
from osm_features import read_osm, within
from rated_nodes import ATTRIBUTES, NODE_ID, NODES_PATH, load_rated_nodes

DATASET = "berlin-lsa-check"
NEAR, CENTRAL, SEARCH = 25, 12, 40  # metres
REASONS = {
    "A": "Keine Ampel bewertet, aber OSM und Open Data haben eine rund um den Knoten",
    "A-vorgez": "Keine Ampel bewertet, aber vorgezogene Aufstellfläche (gibt es nur mit Ampel)",
    "B": "Ampel bewertet, aber weder OSM noch Open Data haben eine im Umkreis von 25 m",
    "C": "Knoten ist „nicht betrachtet“, hat aber eine Ampel (bewertet oder laut OSM und Open Data)",
    "D": "Keine Ampel bewertet, OSM und Open Data haben eine in der Nähe: Kreuzungsampel oder nur Fußgängerampel daneben?",
    "E": "Keine Ampel bewertet, nur eine der beiden Quellen hat eine",
}


def largest_gap(node, points):
    """Largest angle in degrees around `node` without a point; 360 with fewer than two directions."""
    angles = sorted(math.degrees(math.atan2(p.y - node.y, p.x - node.x)) % 360 for p in points)
    return max(((b - a) % 360 or 360 for a, b in zip(angles, angles[1:] + angles[:1])), default=360)


def group(rated_signal, skipped, advanced, osm, opendata, around):
    """Group of one node or None; `around`: the signals of both sources stand around the node (see A)."""
    if skipped:
        return "C" if rated_signal == 1 or (rated_signal == 0 and around) else None
    if rated_signal == 1:
        return None if osm or opendata else "B"
    if rated_signal != 0:
        return None
    if osm and opendata:
        return "A" if around or advanced else "D"
    if advanced:
        return "A-vorgez"
    return "E" if osm or opendata else None


def add_signals(nodes, osm, lsa):
    """Distance to the next signal of each source and whether the OSM signals stand around the node."""
    nearest = gpd.sjoin_nearest(nodes[["id", "geometry"]], lsa[["standort", "geometry"]], distance_col="distance")
    nearest = nearest.drop_duplicates("id").set_index("id")
    nodes = nodes.assign(opendata_m=nodes["id"].map(nearest["distance"]), opendata_name=nodes["id"].map(nearest["standort"]))
    signals, streets = osm["signals"][["osm_id", "geometry"]], osm["streets"]
    streets = streets.assign(name=[t.get("name") or t["highway"] for t in streets["tags"]])[["name", "geometry"]]
    on_street = gpd.sjoin(signals.assign(geometry=signals.buffer(0.3)), streets, predicate="intersects")
    names = on_street.groupby("osm_id")["name"].agg(set)
    points, distance, around = nodes.set_index("id").geometry, {}, {}
    for node_id, rows in within(signals, nodes, SEARCH).groupby("id"):
        node = points[node_id]
        distance[node_id] = rows.distance(node).min()
        count = len(set().union(*(names.get(i, set()) for i in rows["osm_id"])))
        around[node_id] = count >= 2 and largest_gap(node, rows.geometry) <= 200
    return nodes.assign(osm_m=nodes["id"].map(distance),
                        around=nodes["id"].map(around).eq(True) & nodes["opendata_m"].le(CENTRAL))


def hint(row):
    osm = "keine Ampel bis 40 m" if pd.isna(row.osm_m) else f"nächste Ampel {row.osm_m:.0f} m"
    value = {0: "Nein", 1: "Ja"}.get(row.LSA_KP, "?")
    return (f"Anlass LSA-Abgleich {row.group[0]}: {REASONS[row.group]}. Bewertung {row.rated}: LSA_KP {value}. "
            f"Open Data: {row.opendata_name} ({row.opendata_m:.0f} m). OSM: {osm}")


def app_files(check):
    """(node file, proposals) for the app."""
    wgs84, features, proposals = check.to_crs(4326), [], []
    for row, point in zip(check.to_dict("records"), wgs84.geometry):
        features.append({
            "type": "Feature", "geometry": {"type": "Point", "coordinates": [round(point.x, 7), round(point.y, 7)]},
            "properties": {NODE_ID: row["id"], "radverkehrsnetz": row["radverkehrsnetz"], "LSA_KP": None,
                           "bearbeitet_2025": row["bearbeitet_2025"], "pruefhinweis": row["hint"],
                           "Mapillary-ID": row["Mapillary-ID"] if pd.notna(row["Mapillary-ID"]) else None}})
        for attribute in ATTRIBUTES:
            if attribute != "LSA_KP" and pd.notna(row[attribute]):
                value = int(row[attribute]) if attribute == "KP_HVS" else row[attribute]
                proposals.append({"id": row["id"], "attribute": attribute, "value": value, "confidence": 1})
    return {"type": "FeatureCollection", "metadata": {"dataset": DATASET}, "features": features}, proposals


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--osm", type=Path, required=True, help="OSM extract of Berlin (.osm.pbf)")
    parser.add_argument("--nodes", type=Path, default=NODES_PATH)
    parser.add_argument("--lsa", type=Path, default=LSA_PATH)
    parser.add_argument("--out", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    nodes = add_signals(load_rated_nodes(args.nodes), read_osm(args.osm), gpd.read_file(args.lsa))
    nodes["group"] = [group(r.LSA_KP, r.KP_Nichtbetrachten == 1, r.vorgez_Fl in PRESENT, r.osm_m <= NEAR,
                            r.opendata_m <= NEAR, r.around) for r in nodes.itertuples()]
    check = nodes[nodes["group"].notna()].copy()
    check["hint"] = check.apply(hint, axis=1)
    check["other_network"] = check["radverkehrsnetz"].ne("Radvorrangnetz")
    check = check.sort_values(["group", "other_network", "id"])
    print(pd.crosstab(check["group"], [check["radverkehrsnetz"], check["rated"]], margins=True).to_string())

    args.out.mkdir(parents=True, exist_ok=True)
    wgs84 = check.to_crs(4326).geometry
    table = check.assign(group=check["group"].str[0], reason=check["group"].map(REASONS),
                         opendata_m=check["opendata_m"].round(), osm_m=check["osm_m"].round(),
                         osm=[f"https://www.openstreetmap.org/#map=20/{p.y:.6f}/{p.x:.6f}" for p in wgs84])
    columns = ["group", "id", "radverkehrsnetz", "rated", "dataset", "LSA_KP", "KP_Nichtbetrachten", "vorgez_Fl",
               "opendata_m", "opendata_name", "osm_m", "reason", "osm"]
    table[columns].to_csv(args.out / "lsa_check.csv", index=False)
    collection, proposals = app_files(check[check["group"].ne("E")])
    for name, content in (("knotenpunkte_lsa_check.geojson", collection), ("knotenpunkte_lsa_check_vorschlaege.json", proposals)):
        (args.out / name).write_text(json.dumps(content, ensure_ascii=False, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
