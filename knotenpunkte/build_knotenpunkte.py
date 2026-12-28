#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_knotenpunkte.py
--------------------------------------------------------------------
Erstellt den Knotenpunkt-Datensatz für alle Netzknoten des REN+-Netzes
(Radverkehrsnetz, Radschnellverbindungen, Hauptstraßennetz).

Knoten sind die tatsächlichen Enden der REN+-Kanten (knoten_anfang/knoten_ende, sonst von_knoten/bis_knoten;
helpers.knoten_ids.tatsaechliche_endknoten), ergänzt um die
manuell gepflegten virtuellen Knoten. Die Lage kommt aus den
Verbindungspunkten des Detailnetzes.

Jeder Knoten wird mit der Knotenpunkt-Lieferung 2025 (Radvorrangnetz)
verglichen, zuerst über die ID, dann über die Lage: bearbeitet_2025 = ja
oder nein. Für gelieferte Knoten werden die Bewertungen von 2025
übernommen, auch KP_HVS und LSA_KP.

Für alle anderen Knoten werden KP_HVS (aus den anliegenden REN+-Kanten)
und LSA_KP (Open Data und OSM) abgeleitet. Nur diese
Knoten gehen an die Knotenpunkt-App und die ML-Vorhersage.

INPUT:
- ren-network/output/ren_netz.gpkg (Layer: ren_netz)
- data/Berlin Verbindungspunkte Detailnetz.fgb
- data/Berlin Straßenabschnitte Detailnetz.fgb (jüngster Stand)
- netzanpassungen/output/virtuelle_knoten.gpkg (apply_app_result.py, aus der App Netzanpassungen)
- data/Berlin Bezirke.gpkg, data/Berlin Bezirke Zusatzflächen.gpkg (nodes outside Berlin)
- data/netzquellen/knotenpunkte_2025.geojson (data/download_inputs.py, aus S3)
  (tilda-static-data: region-infravelo/infravelo-datensatz-knoten-fortlaufend)
- data/netzquellen/lsa.gpkg, data/netzquellen/osm_ampeln.gpkg (download_lsa.py)

OUTPUT:
- knotenpunkte/output/knotenpunkte_gesamt.gpkg (Layer: knotenpunkte) / .geojson (WGS84)
- knotenpunkte/output/knotenpunkte_bewerten.geojson (WGS84, alle Knoten ohne Bewertung von 2025: bearbeitet_2025 = nein
  und die 2025 gelieferten Knoten ohne KP_Nichtbetrachten, z. B. virtuelle Knoten von 2025); in `metadata` der Stand
  (Hash der Knoten) und generated_at
  Nicht geschrieben, nur gelesen: knotenpunkte/knotenpunkte_bewerten_stand.json (eingecheckt), der Stand der letzten
  Freigabe. Die Freigabe schreibt ihn (netzanpassungen/compare_app_input.py --freigeben). Die Knotenpunkt-App liest ihn
  von GitHub (main) und zeigt einen Hinweis, wenn ihre importierte Knotendatei einen anderen Stand hat.
- knotenpunkte/output/pruefliste.csv
"""

import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "ren-network"))
sys.path.append(str(ROOT / "data"))

import merge_networks as ren  # noqa: E402
from auto_nodes import is_proposal  # noqa: E402
import virtuelle_knotenpunkte as vk  # noqa: E402
from helpers.knoten_ids import assign_node_ids_to_points, tatsaechliche_endknoten  # noqa: E402
from helpers.district_assignment import assign_district_to_points  # noqa: E402

CRS = f"EPSG:{ren.DEFAULT_CRS}"
DISTRICT_NOTE_COLUMN = "Bezirksnummer" + ren.NOTE_SUFFIX
NODE_ID = ren.NODE_ID_COLUMN  # "Knotenpunkt‐ID" mit U+2010 wie in der Lieferung 2025

NETWORK_PATH = ren.OUTPUT_DIR / "ren_netz.gpkg"  # Schritt 3 (netzanpassungen/apply_app_result.py)
NODES_2025_PATH = ROOT / "data" / "netzquellen" / "knotenpunkte_2025.geojson"
LSA_PATH = ROOT / "data" / "netzquellen" / "lsa.gpkg"
OSM_SIGNALS_PATH = ROOT / "data" / "netzquellen" / "osm_ampeln.gpkg"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
OUTPUT_PATH = OUTPUT_DIR / "knotenpunkte_gesamt.gpkg"
OUTPUT_LAYER = "knotenpunkte"
RATING_PATH = OUTPUT_DIR / "knotenpunkte_bewerten.geojson"
# Eingecheckt, liegt deshalb nicht in output/; die Knotenpunkt-App liest sie von GitHub
RATING_STATE_PATH = Path(__file__).resolve().parent / "knotenpunkte_bewerten_stand.json"
REPORT_PATH = OUTPUT_DIR / "pruefliste.csv"

# Virtuelle Knoten haben keine element_nr: anliegende Kanten über den Abstand
VIRTUAL_EDGE_TOLERANCE_M = 3.0
# Ampel gilt als am Knoten, wenn sie so nah ist. In infravelo-ml-knotenpunkte
# gegen LSA_KP der Lieferung 2025 kalibriert (5.001 Knoten, 20/25/30 m geprüft).
LSA_TOLERANCE_M = 25.0
# Knoten ohne ID-Treffer gelten als 2025 geliefert, wenn ein Knoten der
# Lieferung so nah liegt (geänderte IDs, virtuelle Knoten)
MATCH_2025_TOLERANCE_M = 5.0
# Liegt ein Knoten weiter von allen seinen REN+-Kanten entfernt, endet das Netz vor ihm
NETWORK_GAP_TOLERANCE_M = 5.0

LSA_CONFLICT_OSM = "nur_OSM"
LSA_CONFLICT_OPEN_DATA = "nur_OpenData"

# Bewertungen der Lieferung 2025, die unverändert übernommen werden
RATING_COLUMNS = ["Mar_RVF_KP", "Furt_rot", "Fl_Linksab", "vorgez_Fl", "RFS_Mitte",
                  "KP_Nichtbetrachten", "Mapillary-ID", "Kommentar"]
# Abgeleitete Attribute; für Knoten der Lieferung 2025 gilt der Wert von 2025
DERIVED_COLUMNS = ["KP_HVS", "LSA_KP"]
# Ja/Nein-Attribute als 0/1, gleiche Namen und Werte wie in der Knotenpunkt-App
BINARY_COLUMNS = ["KP_HVS", "LSA_KP"]

FINAL_COLUMNS = [
    "lfd_nr",
    NODE_ID,
    "okstra_id",
    "Bezirksnummer",
    "radverkehrsnetz",
    "KP_HVS",
    "LSA_KP",
    "LSA_Konflikt",
    *RATING_COLUMNS,
    "ist_virtuell",
    "bearbeitet_2025",
    "knotenpunkt_id_2025",
    "netz_quellen",
    "anzahl_kanten",
    DISTRICT_NOTE_COLUMN,
    "geometry",
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s", force=True)

report_rows = []


def note(grund, node_id=None, node_id_2025=None, hinweis=None, geometry=None):
    report_rows.append({"grund": grund, "knotenpunkt_id": node_id, "knotenpunkt_id_2025": node_id_2025,
                        "hinweis": hinweis, "geometry": geometry})


def id_text(value):
    """IDs vereinheitlichen: 32580001, 32580001.0 und '32580001' -> '32580001'."""
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NA:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip() or None


def load_network():
    if not NETWORK_PATH.exists():
        raise SystemExit(f"Fehlt: {NETWORK_PATH}\nErst ren-network/merge_networks.py, netzanpassungen/match_cycle_routes.py und \n"
                         "netzanpassungen/apply_app_result.py (bzw. mit --ohne-export) ausführen.")
    network = gpd.read_file(NETWORK_PATH, layer=ren.OUTPUT_LAYER).to_crs(CRS)
    # Nodes are where the edges really end, not the nodes named by a kept element_nr
    network["von_knoten"], network["bis_knoten"] = tatsaechliche_endknoten(network)
    # A node needs an edge that counts: nodes only on edges excluded in the app (Tunnel Tiergarten) are no Knotenpunkte
    excluded = network["ausgeschlossen"] == "ja"
    network = network[~excluded].reset_index(drop=True)
    logging.info(f"REN+: {len(network)} Kanten, {excluded.sum()} ausgeschlossene weggelassen")
    return network


def edges_by_node(network):
    """Je Kante zwei Zeilen (von_knoten, bis_knoten) mit den Kantenattributen."""
    columns = ["radverkehrsnetz", "hauptverkehrsstrasse", "netz_quellen"]
    ends = pd.concat([
        network[["von_knoten", *columns]].rename(columns={"von_knoten": "node_id"}),
        network[["bis_knoten", *columns]].rename(columns={"bis_knoten": "node_id"}),
    ])
    ends["node_id"] = ends["node_id"].map(id_text)
    return ends[ends["node_id"].notna()]


def network_attributes(ends):
    """radverkehrsnetz, KP_HVS, netz_quellen und anzahl_kanten je Knoten."""
    grouped = ends.groupby("node_id")

    def best_rvn(values):
        return ren._best_rvn(values) or ren.RVN_KEIN

    def sources(values):
        return ";".join(sorted({s for value in values.dropna() for s in value.split(";")}))

    return pd.DataFrame({
        "radverkehrsnetz": grouped["radverkehrsnetz"].agg(best_rvn),
        "KP_HVS": grouped["hauptverkehrsstrasse"].agg(lambda v: bool((v == "ja").any())),
        "netz_quellen": grouped["netz_quellen"].agg(sources),
        "anzahl_kanten": grouped.size(),
    })


def load_connection_points(detail):
    """Verbindungspunkte des Detailnetzes mit Knotenpunkt-ID (wie ren.load_nodes, mit okstra_id)."""
    points = gpd.read_file(ren.VERBINDUNGSPUNKTE_PATH).to_crs(CRS)
    points = assign_node_ids_to_points(points, detail[["beginnt_bei_vp", "endet_bei_vp", "geometry"]])
    points["node_id"] = points[NODE_ID].map(id_text)
    points = points[points["node_id"].notna()]
    duplicated = points["node_id"].duplicated(keep="first")
    if duplicated.any():
        logging.warning(f"{duplicated.sum()} Verbindungspunkte mit bereits vergebener ID, erster Punkt gilt: "
                        f"{sorted(points.loc[duplicated, 'node_id'])[:10]}")
    return points[~duplicated].set_index("node_id")[["okstra_id", "geometry"]]


def detailnetz_end_points(detail):
    """Lage der Knoten laut Anfang und Ende der Detailnetz-Kanten (Rückfall ohne Verbindungspunkt)."""
    starts = gpd.GeoDataFrame({"node_id": detail["beginnt_bei_vp"].map(id_text)},
                              geometry=detail.geometry.apply(ren._as_multiline).apply(lambda g: g.geoms[0].boundary.geoms[0]),
                              crs=detail.crs)
    ends = gpd.GeoDataFrame({"node_id": detail["endet_bei_vp"].map(id_text)},
                            geometry=detail.geometry.apply(ren._as_multiline).apply(lambda g: g.geoms[-1].boundary.geoms[-1]),
                            crs=detail.crs)
    points = pd.concat([starts, ends])
    points = points[points["node_id"].notna()]
    return points.drop_duplicates("node_id").set_index("node_id")


def network_end_points(network, nodes):
    """Lage von Knoten ohne Detailnetz-Bezug aus den REN+-Kanten.

    Die Richtung der Geometrie folgt nicht immer der element_nr. Je Kante gilt
    deshalb das Ende, das weiter vom bereits verorteten Gegenknoten entfernt
    ist, sonst das Ende laut element_nr. Bei mehreren Kanten gewinnt die Lage,
    die die meisten Kanten teilen.
    """
    placed = nodes["geometry"].dropna()
    candidates = []
    for _, edge in network[network["element_nr"].notna()].iterrows():
        line = ren._as_multiline(edge.geometry)
        # Anfang/Ende über die Koordinaten: bei geschlossenen Kanten (von = bis) ist die boundary leer
        start, end = Point(line.geoms[0].coords[0]), Point(line.geoms[-1].coords[-1])
        for node, other, own_end in [(edge["von_knoten"], edge["bis_knoten"], start),
                                     (edge["bis_knoten"], edge["von_knoten"], end)]:
            node, other = id_text(node), id_text(other)
            if node in placed.index:
                continue
            if other in placed.index:
                own_end = max([start, end], key=placed[other].distance)
            candidates.append((node, own_end))
    if not candidates:
        return gpd.GeoSeries(dtype="geometry")
    points = pd.DataFrame(candidates, columns=["node_id", "geometry"])
    points["key"] = points["geometry"].map(lambda p: (round(p.x), round(p.y)))
    counts = points.groupby(["node_id", "key"])["geometry"].agg(["first", "size"]).reset_index()
    best = counts.sort_values("size", ascending=False, kind="stable").drop_duplicates("node_id")
    return best.set_index("node_id")["first"]


def ren_nodes(network, detail):
    """Alle Netzknoten des REN+ mit Lage und Netzattributen."""
    attributes = network_attributes(edges_by_node(network))
    # Open node proposals of step 1 (P<x>-<y>, not yet accepted in the Netzanpassungen app) are no Knotenpunkte yet
    proposals = [node_id for node_id in attributes.index if is_proposal(node_id)]
    if proposals:
        attributes = attributes.drop(index=proposals)
        logging.info(f"{len(proposals)} offene Knotenvorschläge (P…) übersprungen: erst nach Übernahme in der App Knotenpunkte")
    # Virtuelle Knoten (4-stellige Nummer) tragen die Kanten seit Schritt 3 als Kantenende. Sie kommen mit Lage
    # und ist_virtuell = 1 aus virtual_nodes() und dürfen hier nicht zusätzlich entstehen
    virtual_ids = set(vk.read_active()[vk.ID_COLUMN].map(id_text))
    virtual_in_network = [node_id for node_id in attributes.index if node_id in virtual_ids]
    if virtual_in_network:
        attributes = attributes.drop(index=virtual_in_network)
        logging.info(f"{len(virtual_in_network)} virtuelle Knoten aus den Kantenenden übersprungen (kommen aus virtuelle_knoten.gpkg)")
    points = load_connection_points(detail)
    nodes = attributes.join(points, how="left")

    missing = nodes["geometry"].isna()
    if missing.any():
        fallback = detailnetz_end_points(detail)
        found = missing & nodes.index.isin(fallback.index)
        nodes.loc[found, "geometry"] = fallback.loc[nodes.index[found], "geometry"].values
        for node_id in nodes.index[found]:
            note("Kein Verbindungspunkt, Lage aus Kantenende im Detailnetz", node_id,
                 geometry=nodes.at[node_id, "geometry"])
        logging.info(f"{found.sum()} Knoten ohne Verbindungspunkt, Lage aus dem Detailnetz")

    missing = nodes["geometry"].isna()
    if missing.any():
        fallback = network_end_points(network, nodes)
        found = missing & nodes.index.isin(fallback.index)
        nodes.loc[found, "geometry"] = fallback.loc[nodes.index[found]].values
        for node_id in nodes.index[found]:
            note("Knoten nicht im Detailnetz, Lage aus Kantenende im REN+", node_id,
                 geometry=nodes.at[node_id, "geometry"])
        logging.info(f"{found.sum()} Knoten nicht im Detailnetz, Lage aus dem REN+")

    unplaced = nodes["geometry"].isna()
    if unplaced.any():
        for node_id in nodes.index[unplaced]:
            note("Knoten ohne Lage, nicht im Datensatz", node_id)
        logging.warning(f"{unplaced.sum()} Knoten ohne Lage, nicht im Datensatz: {sorted(nodes.index[unplaced])[:10]}")
        nodes = nodes[~unplaced]

    nodes = gpd.GeoDataFrame(nodes.rename_axis(NODE_ID).reset_index(), geometry="geometry", crs=CRS)
    nodes["ist_virtuell"] = 0
    logging.info(f"REN+-Knoten: {len(nodes)}")
    return nodes


def virtual_nodes(network):
    """Aktive virtuelle Knoten aus dem Verzeichnis; anliegende Kanten über den Abstand. Wo zwei Knoten übereinander liegen
    (in der App getrennte Kanten), nennt das Kantenende, welche Kanten zu welchem gehören.
    Die ID ist 4-stellig mit führenden Nullen und bleibt Text (data/VIRTUELLE-KNOTENPUNKTE.md)."""
    virtual = vk.read_active().to_crs(CRS)[[vk.ID_COLUMN, "herkunft", "geometry"]]
    # Das Verzeichnis schreibt die ID mit normalem Bindestrich
    virtual = virtual.rename(columns={vk.ID_COLUMN: NODE_ID}).reset_index(drop=True)

    buffers = gpd.GeoDataFrame({NODE_ID: virtual[NODE_ID]}, geometry=virtual.buffer(VIRTUAL_EDGE_TOLERANCE_M), crs=CRS)
    hits = gpd.sjoin(buffers, network[["radverkehrsnetz", "hauptverkehrsstrasse", "netz_quellen", "geometry"]],
                     predicate="intersects")
    hits = hits.rename(columns={NODE_ID: "node_id"})
    level = virtual["herkunft"].isin([vk.HERKUNFT_LEVEL])
    if level.any():
        places = virtual[level].union_all()
        shared = virtual.loc[virtual.distance(places) <= VIRTUAL_EDGE_TOLERANCE_M, NODE_ID]
        ends = edges_by_node(network)
        hits = pd.concat([hits[~hits["node_id"].isin(shared)], ends[ends["node_id"].isin(shared)]])
    attributes = network_attributes(hits)
    virtual = virtual.join(attributes, on=NODE_ID)

    off_network = virtual["anzahl_kanten"].isna()
    for _, row in virtual[off_network].iterrows():
        note(f"Virtueller Knoten ohne REN+-Kante im Umkreis von {VIRTUAL_EDGE_TOLERANCE_M:.0f} m",
             row[NODE_ID], geometry=row.geometry)
    virtual["radverkehrsnetz"] = virtual["radverkehrsnetz"].fillna(ren.RVN_KEIN)
    virtual["KP_HVS"] = virtual["KP_HVS"].fillna(False).astype(bool)
    virtual["netz_quellen"] = virtual["netz_quellen"].fillna("")
    virtual["anzahl_kanten"] = virtual["anzahl_kanten"].fillna(0).astype(int)
    virtual["okstra_id"] = None
    virtual["ist_virtuell"] = 1
    logging.info(f"Virtuelle Knoten: {len(virtual)}, davon {off_network.sum()} ohne REN+-Kante")
    return virtual


def add_district(nodes, districts_path=ren.DISTRICTS_PATH):
    """Bezirksnummer (01-12): the last two digits of gem of the district. A node outside the official
    boundary takes the district of data/Berlin Bezirke Zusatzflächen.gpkg and gets Bezirksnummer_hinweis with its
    distance to the boundary (processing/helpers/district_assignment.py)."""
    return assign_district_to_points(nodes, str(districts_path))


def nearest_distance(nodes, targets):
    hits = gpd.sjoin_nearest(nodes[["geometry"]], targets[["geometry"]], distance_col="distance")
    return hits["distance"].groupby(level=0).min().reindex(nodes.index, fill_value=np.inf)


def add_lsa(nodes):
    """LSA_KP: ja, wenn Open Data UND OSM eine Ampel melden, nein, wenn keine
    Quelle eine meldet, sonst leer mit Grund in LSA_Konflikt."""
    for path in [LSA_PATH, OSM_SIGNALS_PATH]:
        if not path.exists():
            raise SystemExit(f"Fehlt: {path}\nErst knotenpunkte/download_lsa.py ausführen.")
    open_data = gpd.read_file(LSA_PATH).to_crs(CRS)
    osm = gpd.read_file(OSM_SIGNALS_PATH).to_crs(CRS)
    # Querungen, die ausdrücklich kein Signal haben, sind keine Ampel
    osm = osm[osm["crossing:signals"].fillna("") != "no"]

    at_open_data = nearest_distance(nodes, open_data) <= LSA_TOLERANCE_M
    at_osm = nearest_distance(nodes, osm) <= LSA_TOLERANCE_M
    nodes["LSA_KP"] = pd.Series(pd.NA, index=nodes.index, dtype="boolean")
    nodes.loc[at_open_data & at_osm, "LSA_KP"] = True
    nodes.loc[~at_open_data & ~at_osm, "LSA_KP"] = False
    nodes["LSA_Konflikt"] = None
    nodes.loc[at_osm & ~at_open_data, "LSA_Konflikt"] = LSA_CONFLICT_OSM
    nodes.loc[at_open_data & ~at_osm, "LSA_Konflikt"] = LSA_CONFLICT_OPEN_DATA
    return nodes


def load_nodes_2025():
    nodes_2025 = gpd.read_file(NODES_2025_PATH).to_crs(CRS)
    # MultiPoint mit einem Punkt
    nodes_2025["geometry"] = nodes_2025.geometry.representative_point()
    nodes_2025["node_id"] = nodes_2025[NODE_ID].map(id_text)
    for column in [*RATING_COLUMNS, *DERIVED_COLUMNS]:
        values = nodes_2025[column]
        if values.dtype == object or pd.api.types.is_string_dtype(values):
            values = values.str.strip()
            values = values.where(~values.isin(["", "(NULL)"]))
        nodes_2025[column] = values
    logging.info(f"Lieferung 2025: {len(nodes_2025)} Knoten")

    # Doppelte IDs: Der vollständigste Eintrag gilt
    completeness = nodes_2025[[*RATING_COLUMNS, *DERIVED_COLUMNS]].notna().sum(axis=1)
    order = completeness.sort_values(ascending=False, kind="stable").index
    duplicated = nodes_2025.loc[order, "node_id"].duplicated() & nodes_2025.loc[order, "node_id"].notna()
    for index in duplicated[duplicated].index:
        row = nodes_2025.loc[index]
        note("Doppelte ID in der Lieferung 2025, der vollständigere Eintrag gilt",
             node_id_2025=row["node_id"], geometry=row.geometry)
    if duplicated.any():
        logging.info(f"{duplicated.sum()} doppelte IDs in der Lieferung 2025 verworfen")
    return nodes_2025.drop(index=duplicated[duplicated].index)


def match_2025(nodes, nodes_2025):
    """Index in nodes_2025 je Knoten: über die ID, sonst über die Lage (jeder Knoten von 2025 höchstens einmal)."""
    index_by_id = pd.Series(nodes_2025.index, index=nodes_2025["node_id"])
    index_by_id = index_by_id[~index_by_id.index.duplicated()]
    match = nodes[NODE_ID].map(index_by_id)

    # Der Knoten der unteren Ebene liegt auf dem oberen: Die Bewertung von 2025 gehört dem oberen
    open_nodes = nodes[match.isna() & ~nodes["herkunft"].isin([vk.HERKUNFT_LEVEL])]
    open_2025 = nodes_2025.drop(index=match.dropna().astype(int))
    hits = gpd.sjoin_nearest(open_nodes[["geometry"]], open_2025[["geometry"]],
                             max_distance=MATCH_2025_TOLERANCE_M, distance_col="distance")
    hits = hits.sort_values("distance")
    hits = hits[~hits.index.duplicated()]
    hits = hits[~hits["index_right"].duplicated()]
    match.loc[hits.index] = hits["index_right"]
    for index, row in hits.iterrows():
        note(f"Lieferung 2025 über die Lage zugeordnet ({row['distance']:.1f} m)", nodes.at[index, NODE_ID],
             nodes_2025.at[row["index_right"], "node_id"], geometry=nodes.at[index, "geometry"])
    logging.info(f"Lieferung 2025: {match.notna().sum() - len(hits)} Knoten über die ID, {len(hits)} über die Lage")

    unmatched = nodes_2025.drop(index=match.dropna().astype(int))
    for _, row in unmatched.iterrows():
        note("2025 geliefert, heute nicht im Netz", node_id_2025=row["node_id"], geometry=row.geometry)
    logging.info(f"{len(unmatched)} Knoten der Lieferung 2025 heute nicht im Netz")
    return match


def as_bool(value):
    return {"1": True, "0": False}.get(id_text(value))


def add_2025(nodes):
    """bearbeitet_2025 und Bewertungen von 2025; KP_HVS / LSA_KP von 2025 ersetzen die Ableitung."""
    nodes_2025 = load_nodes_2025()
    match = match_2025(nodes, nodes_2025)
    delivered = match.notna()
    source = nodes_2025.loc[match[delivered].astype(int)].set_index(nodes.index[delivered])

    nodes["bearbeitet_2025"] = np.where(delivered, "ja", "nein")
    nodes["knotenpunkt_id_2025"] = source["node_id"].reindex(nodes.index)
    for column in RATING_COLUMNS:
        nodes[column] = source[column].reindex(nodes.index)

    for column in DERIVED_COLUMNS:
        values_2025 = source[column].map(as_bool).dropna().astype(bool)
        derived = nodes.loc[values_2025.index, column]
        differs = derived.notna() & (derived.astype(object) != values_2025)
        for index in values_2025.index[differs]:
            note(f"{column}: abgeleitet {int(derived[index])}, 2025 erhoben {int(values_2025[index])} (2025 gilt)",
                 nodes.at[index, NODE_ID], nodes.at[index, "knotenpunkt_id_2025"], geometry=nodes.at[index, "geometry"])
        logging.info(f"{column}: {len(values_2025)} Werte von 2025, {differs.sum()} weichen von der Ableitung ab")
        nodes.loc[values_2025.index, column] = values_2025
        if column == "LSA_KP":
            nodes.loc[values_2025.index, "LSA_Konflikt"] = None
    return nodes


def note_nodes_off_network(nodes, network):
    """Knoten, die keine ihrer REN+-Kanten erreicht: Die Quelle deckt nur einen Teil des
    Detailnetz-Elements ab, die Verzweigung im Netz liegt dann mitten auf dem Element
    (Kandidat für einen virtuellen Knoten)."""
    ends = pd.concat([
        network[["von_knoten", "geometry"]].rename(columns={"von_knoten": "node_id"}),
        network[["bis_knoten", "geometry"]].rename(columns={"bis_knoten": "node_id"}),
    ])
    ends["node_id"] = ends["node_id"].map(id_text)
    ends = ends[ends["node_id"].notna()]
    points = nodes.loc[nodes["ist_virtuell"] == 0].set_index(NODE_ID).geometry
    ends = ends[ends["node_id"].isin(points.index)]
    distance = gpd.GeoSeries(ends.geometry.values, crs=CRS).distance(
        gpd.GeoSeries(points.loc[ends["node_id"]].values, crs=CRS))
    distance = pd.Series(distance.values, index=ends["node_id"].values).groupby(level=0).min()
    far = distance[distance > NETWORK_GAP_TOLERANCE_M]
    for node_id, gap in far.items():
        note(f"Netz erreicht den Knoten nicht ({gap:.0f} m), ggf. virtueller Knoten nötig", node_id,
             geometry=points[node_id])
    logging.info(f"{len(far)} Knoten mehr als {NETWORK_GAP_TOLERANCE_M:.0f} m von ihren REN+-Kanten entfernt")


def note_edges_without_nodes(network):
    """Kanten ohne element_nr: Hier fehlen noch Knoten (werden manuell ergänzt)."""
    edges = network[network["element_nr"].isna()]
    for _, row in edges.iterrows():
        note("Kante ohne element_nr, Knoten an den Enden fehlen",
             hinweis=f"lfd_nr {row['lfd_nr']}, {row['strassenname'] or 'ohne Straßenname'}, "
                     f"{row['netz_quellen']}, {row['laenge_m']:.0f} m",
             geometry=row.geometry.interpolate(0.5, normalized=True))
    logging.info(f"{len(edges)} Kanten ohne element_nr (fehlende Knoten in der Prüfliste)")


def finalize(nodes):
    nodes = nodes.sort_values(["ist_virtuell", NODE_ID], kind="stable").reset_index(drop=True)
    duplicated = nodes[NODE_ID].duplicated(keep=False)
    if duplicated.any():
        raise SystemExit(f"Doppelte {NODE_ID}: {sorted(set(nodes.loc[duplicated, NODE_ID]))[:20]}")
    nodes["lfd_nr"] = range(1, len(nodes) + 1)
    nodes["KP_Nichtbetrachten"] = pd.to_numeric(nodes["KP_Nichtbetrachten"]).astype("Int64")
    nodes["ist_virtuell"] = nodes["ist_virtuell"].astype("Int64")
    nodes["anzahl_kanten"] = nodes["anzahl_kanten"].astype("Int64")
    # 0/1 wie in der Knotenpunkt-App und der Lieferung 2025, leer bei unklarer Lage
    for column in BINARY_COLUMNS:
        nodes[column] = nodes[column].astype("boolean").astype("Int64")
    return gpd.GeoDataFrame(nodes[FINAL_COLUMNS], geometry="geometry", crs=CRS)


def to_rate(nodes):
    """Knoten ohne Bewertung von 2025: nicht geliefert, oder geliefert ohne KP_Nichtbetrachten."""
    return (nodes["bearbeitet_2025"] == "nein") | nodes["KP_Nichtbetrachten"].isna()


def rating_state(features):
    """Stand der Knoten für die App: Hash der Features (unabhängig vom Zeitpunkt des Laufs)."""
    canonical = json.dumps(features, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def write_rating_state(geojson_path, state_path, now=None):
    """Schreibt den Stand in `metadata` der Datei für die App.

    `state_path` ist die eingecheckte Stand-Datei der letzten Freigabe, hier nur gelesen: Sind die Knoten dieselben,
    behält die Datei deren generated_at. Die Freigabe schreibt sie neu (netzanpassungen/compare_app_input.py)."""
    collection = json.loads(Path(geojson_path).read_text(encoding="utf-8"))
    stand = rating_state(collection["features"])
    released = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    if released.get("stand") == stand:
        generated_at = released["generated_at"]
    else:
        generated_at = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        logging.info(f"Neuer Stand der Knoten für die App: {stand} (gilt ab der Freigabe)")
    collection["metadata"] = {**collection.get("metadata", {}), "stand": stand, "generated_at": generated_at,
                              "source": "infravelo-radnetz"}
    Path(geojson_path).write_text(json.dumps(collection, ensure_ascii=False), encoding="utf-8")
    return collection["metadata"]


def write_outputs(nodes):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    nodes.to_file(OUTPUT_PATH, layer=OUTPUT_LAYER, driver="GPKG")
    logging.info(f"Geschrieben: {OUTPUT_PATH}")
    wgs84 = nodes.to_crs("EPSG:4326")
    geojson_path = OUTPUT_PATH.with_suffix(".geojson")
    wgs84.to_file(geojson_path, driver="GeoJSON", COORDINATE_PRECISION=7)
    logging.info(f"Geschrieben: {geojson_path}")

    # App und ML bewerten alle Knoten, die 2025 nicht bewertet wurden
    rating = wgs84[to_rate(wgs84)]
    if rating[NODE_ID].duplicated().any():
        raise SystemExit("knotenpunkte_bewerten enthält doppelte Knoten")
    rating.to_file(RATING_PATH, driver="GeoJSON", COORDINATE_PRECISION=7)
    state = write_rating_state(RATING_PATH, RATING_STATE_PATH)
    logging.info(f"Geschrieben: {RATING_PATH} ({len(rating)} Knoten, Stand {state['stand']})")

    report = gpd.GeoDataFrame(report_rows, geometry="geometry", crs=CRS).to_crs("EPSG:4326")
    report["lon"] = report.geometry.x.round(6)
    report["lat"] = report.geometry.y.round(6)
    report.drop(columns="geometry").to_csv(REPORT_PATH, index=False)
    logging.info(f"Prüfliste: {len(report)} Zeilen: {REPORT_PATH}")


def log_summary(nodes):
    logging.info(f"Knoten gesamt: {len(nodes)}")
    for column in ["bearbeitet_2025", "radverkehrsnetz", "KP_HVS", "LSA_KP", "LSA_Konflikt",
                   "ist_virtuell", "Bezirksnummer"]:
        logging.info(f"{column}: {nodes[column].value_counts(dropna=False).sort_index().to_dict()}")
    logging.info(f"Zu bewerten: {to_rate(nodes).sum()}, davon 2025 geliefert ohne Bewertung: "
                 f"{(to_rate(nodes) & (nodes['bearbeitet_2025'] == 'ja')).sum()}")


def main():
    network = load_network()
    detail = ren.load_detailnetz()
    nodes = pd.concat([ren_nodes(network, detail), virtual_nodes(network)], ignore_index=True)
    nodes = gpd.GeoDataFrame(nodes, geometry="geometry", crs=CRS)
    nodes = add_district(nodes)
    nodes = add_lsa(nodes)
    nodes = add_2025(nodes)
    note_nodes_off_network(nodes, network)
    note_edges_without_nodes(network)
    nodes = finalize(nodes)
    log_summary(nodes)
    write_outputs(nodes)


if __name__ == "__main__":
    main()
