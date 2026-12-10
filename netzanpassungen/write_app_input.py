#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
write_app_input.py  (bisher export_app_daten.py)
--------------------------------------------------------------------
Schreibt die Eingabedatei der App „Netzanpassungen“ (Repo knotenpunkte,
Ordner netzanpassungen/). In der App werden die Radfernwege den Kanten zugeordnet
und, wo es keine passende Kante gibt, neue Kanten gezeichnet.

Die Eingabe enthält nur Rohdaten und das, was automatisch berechnet wird (Schritte 1 und 2,
docs/network-pipeline.md). Handarbeit liegt ausschließlich in der KV-Datenbank
der App und wird dort auf diese Datei gelegt; deshalb darf die Datei jederzeit neu erzeugt
und hochgeladen werden.

Die Datei enthält FeatureCollections in WGS84:
- detailnetz: Kanten mit element_nr, beginnt_bei_vp, endet_bei_vp
- knoten: Detailnetzknoten aus den Kantenenden (erster Punkt =
  beginnt_bei_vp, letzter = endet_bei_vp, ist_virtuell = 0) und
  die Knotenvorschläge von Schritt 1 (ren-network/output/virtuelle_knoten_vorschlaege.gpkg:
  ist_virtuell = 1, id = Vorschlags-Id P<x>-<y>, vorschlag = true, art on_edge | junction | dead_end,
  arme (Anzahl der Arme dort, Detailnetzlinien außerhalb des Netzes eingeschlossen; ab 3 übernimmt die App den
  Vorschlag selbst), traeger_element_nr und station_m). Andere virtuelle Knoten stehen nicht in der Datei, auch die 53
  von 2025 nicht: sie sind Einträge der App (KV-Datenbank, einmalig von ihr übernommen), die ihnen auch die
  Nummern gibt
- ren_netz: ren_netz_auto.gpkg (Rohnetz mit automatischer Radfernweg-Zuordnung plus automatisch
  aufgenommene Detailnetzkanten) mit element_nr, von_knoten, bis_knoten, verkehrsrichtung (B/R/G
  aus dem Detailnetz) und den optionalen Feldern routen_fernradweg, routen_quelle (auto),
  quelle (radnetz | detailnetz_radfernweg) und der Herkunft aus Schritt 1: netz_quellen (Quellnetze, mit `; `),
  in_detailnetz und hauptverkehrsstrasse (ja | nein)
- radfernwege: touristisches Radnetz
- radfernweg_abschnitte: jeder Radfernweg lückenlos in Abschnitte zerlegt (id, radfernweg,
  station_von_m, station_bis_m, laenge_m, zustand auf_ren | aufgenommen | luecke, kanten,
  kandidaten, hausdorff_m, p95_m); kanten/kandidaten sind Listen von Kanten-Schlüsseln der App
  (`ren:<ref>`, `detailnetz:<ref>`)
- luecken: die Abschnitte mit zustand luecke ab MIN_GAP_LENGTH_M, mit id (= Abschnitts-Id)
- knoten_vorschlaege: Punkte, an denen ein Radfernweg eine Detailnetzkante
  kreuzt, ohne dass dort ein Knoten liegt (Vorschlag für einen virtuellen Knoten)
- bauwerk_knoten (optional): Knoten an Brücken und Tunneln, an denen eine Kante unter der Brücke (über dem Tunnel)
  mit den Kanten auf dem Bauwerk zusammenläuft (Prüfung „Brücken und Tunnel“ der App, bauwerke.py). Fehlt
  data/Berlin Straßennetz Bauwerke.geojson, entfällt die Ebene mit einer Warnung.
- automatik: what step 1 moved by itself (edge ends onto their node, straightened), with the reason, as written by
  ren-network/automatik.py; the app shows them like position corrections and lists them for a check. Missing file:
  empty layer.
- quellnetze (optional for the app): the lines of the three source networks (Radverkehrsnetz, Hauptstraßennetz,
  Radschnellverbindungen) as step 1 merges them: after the motorway filter and the computed element_nr, before
  merging. Fields netz, element_nr, radverkehrsnetz (Radverkehrsnetz only), strassenname (Hauptstraßennetz only).
  The app shows them on demand, to see which lines a REN+ edge came from.

INPUT:
- data/Berlin Straßenabschnitte Detailnetz.fgb (jüngster Stand)
- KV-Datenbank der App (VITE_KV_* in .env): die 53 von 2025, nur damit an ihnen kein Knotenvorschlag entsteht
- ren-network/output/virtuelle_knoten_vorschlaege.gpkg (merge_networks.py, Schritt 1)
- ren-network/output/automatische_aenderungen.geojson (merge_networks.py, Schritt 1)
- data/Berlin Straßennetz Bauwerke.geojson (Senat, „Straßennetz Bauwerke“, data/download_bauwerke.py; nur für bauwerk_knoten)
- netzanpassungen/output/ren_netz_auto.gpkg und radfernweg_abschnitte.gpkg (match_cycle_routes.py)
- data/netzquellen/touristisches_radnetz.gpkg (aus dem Drive, data/download_inputs.py)
- data/netzquellen/radverkehrsnetz_<Stand>.gpkg (RADVERKEHRSNETZ_STAND), hauptstrassennetz.gpkg, radschnellverbindungen.gpkg and
  data/Berlin Verbindungspunkte Detailnetz.fgb (read like merge_networks.py, for quellnetze)
- data/Berlin Bezirke.gpkg (nur mit --bezirk)

OUTPUT:
- netzanpassungen/output/netzanpassungen_<gebiet>.json
- netzanpassungen/output/pruefliste_<gebiet>.csv

Aufruf:
    python netzanpassungen/write_app_input.py
    python netzanpassungen/write_app_input.py --bezirk Neukölln
"""

import argparse
import hashlib
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiLineString, Point

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "ren-network"))
sys.path.append(str(ROOT / "data"))

import automatik  # noqa: E402
import merge_networks as ren  # noqa: E402
import virtuelle_knotenpunkte as vk  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parent))
import bauwerke  # noqa: E402

CRS = f"EPSG:{ren.DEFAULT_CRS}"
SCHEMA = "netzanpassungen-app/v1"

RADFERNWEGE_PATH = ROOT / "data" / "netzquellen" / "touristisches_radnetz.gpkg"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
# Ergebnis von Schritt 2 (match_cycle_routes.py)
AUTO_PATH = OUTPUT_DIR / "ren_netz_auto.gpkg"
SECTIONS_PATH = OUTPUT_DIR / "radfernweg_abschnitte.gpkg"
SECTIONS_LAYER = "radfernweg_abschnitte"

# Abschnitte ohne Kante unter dieser Länge sind keine Lücke (meist nur Abweichungen an Kreuzungen)
MIN_GAP_LENGTH_M = 20.0
# Mit --bezirk bleiben Kanten bis zu diesem Abstand zur Bezirksgrenze enthalten
AREA_BUFFER_M = 200.0
# Liegen die Kantenenden desselben Knotens weiter auseinander, kommt er auf die Prüfliste
NODE_POSITION_TOLERANCE_M = 0.5
# Kreuzungen näher als das an einem vorhandenen Knoten brauchen keinen neuen
NODE_SUGGESTION_MIN_NODE_DISTANCE_M = 15.0
# Kreuzungen auf derselben Kante, die näher beieinander liegen, werden zu einem Vorschlag
NODE_SUGGESTION_MERGE_DISTANCE_M = 10.0
# Liegt der Anfang oder das Ende einer Lücke so nah am Vorschlag, beginnt dort wohl eine neue Kante
NODE_SUGGESTION_GAP_DISTANCE_M = 25.0
# Schnittwinkel zwischen Radfernweg und Kante; flacher gilt als „läuft parallel“
NODE_SUGGESTION_STEEP_ANGLE_DEG = 30.0
# Strecke, über die die Richtung der Linien am Schnittpunkt gemessen wird
DIRECTION_SAMPLE_M = 5.0
# Lines of the source networks (quellnetze) are simplified to this tolerance: they are only a visual reference
SOURCE_LINES_SIMPLIFY_M = 0.5
SOURCE_LINES_COLUMNS = ["netz", "element_nr", "radverkehrsnetz", "strassenname"]
# 7 Nachkommastellen in WGS84 sind etwa 1 cm
COORDINATE_GRID = 1e-7

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s", force=True)


def slugify(value):
    slug = value.strip().lower()
    for umlaut, replacement in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        slug = slug.replace(umlaut, replacement)
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return slug or "gebiet"


def single_lines(frame):
    """Ein LineString je Zeile; echte MultiLineStrings werden in Teile zerlegt."""
    frame = frame.explode(index_parts=False).reset_index(drop=True)
    return frame[frame.geometry.geom_type == "LineString"].reset_index(drop=True)


def line_refs(element_nrs):
    """Schlüssel der Linien wie in der App (model.ts, lineRefs): die element_nr, ab der zweiten Linie
    derselben Nummer `#2`, `#3`, ... und `ohne#n` für Linien ohne element_nr. Gezählt wird in der
    Reihenfolge der Datei. Die App speichert diesen Schlüssel als `kante.ref` der Korrekturen."""
    seen = {}
    refs = []
    for element_nr in element_nrs:
        has_number = isinstance(element_nr, str) and element_nr != ""
        base = element_nr if has_number else "ohne"
        count = seen.get(base, 0)
        seen[base] = count + 1
        refs.append(base if count == 0 and has_number else f"{base}#{count + 1}")
    return refs


def detailnetz_path():
    dated = sorted(ren.DETAILNETZ_PATH.parent.glob(ren.DETAILNETZ_DATED_GLOB))
    return dated[-1] if dated else ren.DETAILNETZ_PATH


def load_detailnetz(extra_columns=(), path=None):
    """Detailnetz als einzelne Linien in Dateireihenfolge (die Reihenfolge bestimmt die Schlüssel `#2`, ...)."""
    path = Path(path) if path else detailnetz_path()
    logging.info(f"Detailnetz: {path.name}")
    detail = gpd.read_file(path, columns=[
        "element_nr", "beginnt_bei_vp", "endet_bei_vp", "strassenname", "verkehrsebene", "okstra_id",
        "verkehrsrichtung", *extra_columns])
    if detail.crs is None or detail.crs.to_epsg() != ren.DEFAULT_CRS:
        detail = detail.to_crs(CRS)
    return single_lines(detail), path


def nodes_from_edges(detail):
    """Detailnetzknoten aus den Kantenenden. Weichen die Enden eines Knotens ab, gilt das erste."""
    starts = gpd.GeoDataFrame({
        "id": detail["beginnt_bei_vp"],
        "element_nr": detail["element_nr"],
    }, geometry=[Point(line.coords[0]) for line in detail.geometry], crs=detail.crs)
    ends = gpd.GeoDataFrame({
        "id": detail["endet_bei_vp"],
        "element_nr": detail["element_nr"],
    }, geometry=[Point(line.coords[-1]) for line in detail.geometry], crs=detail.crs)
    ends_all = pd.concat([starts, ends], ignore_index=True)
    ends_all = ends_all[ends_all["id"].notna() & (ends_all["id"].astype(str) != "")]
    ends_all["id"] = ends_all["id"].astype(str)

    nodes = ends_all.drop_duplicates("id").set_index("id")
    position = nodes.geometry.reindex(ends_all["id"]).to_numpy()
    distance = shapely.distance(ends_all.geometry.to_numpy(), position)
    off = ends_all[distance > NODE_POSITION_TOLERANCE_M].copy()
    off["abstand_m"] = distance[distance > NODE_POSITION_TOLERANCE_M].round(2)

    nodes = gpd.GeoDataFrame({"id": nodes.index, "ist_virtuell": 0}, geometry=nodes.geometry.to_numpy(), crs=detail.crs)
    logging.info(f"Knoten aus Kantenenden: {len(nodes)}, Kantenenden abseits ihres Knotens: {len(off)}")
    return nodes, off


def load_virtual_nodes(proposals_path=None):
    """The node proposals of step 1 (id = P<x>-<y>, vorschlag = true, art, traeger_element_nr, station_m) as
    `knoten` with ist_virtuell = 1. Virtual nodes, the 53 of 2025 included, are not part of the input: they
    are entries of the app (KV database)."""
    proposals_path = Path(proposals_path or ren.PROPOSALS_PATH)
    if not proposals_path.exists():
        raise SystemExit(f"Missing: {proposals_path}\nRun ren-network/merge_networks.py first (step 1).")
    proposals = gpd.read_file(proposals_path, layer=ren.PROPOSALS_LAYER)
    if proposals.crs is None or proposals.crs.to_epsg() != ren.DEFAULT_CRS:
        proposals = proposals.to_crs(CRS)
    proposal_nodes = gpd.GeoDataFrame({
        "id": proposals["id"].astype(str), "ist_virtuell": 1, "vorschlag": True, "art": proposals["art"],
        "arme": (proposals["arme"] if "arme" in proposals.columns else pd.Series([None] * len(proposals))).astype("Int64"),
        "traeger_element_nr": proposals["traeger_element_nr"], "station_m": proposals["station_m"],
    }, geometry=proposals.geometry.to_numpy(), crs=CRS)
    logging.info(f"Node proposals of step 1: {len(proposal_nodes)} ({proposal_nodes['art'].value_counts().to_dict()})")
    return proposal_nodes


def node_id_text(value):
    """Knoten-IDs sind Text (ältere REN+-Dateien haben von_knoten / bis_knoten als Integer64)."""
    if pd.isna(value):
        return None
    return str(int(value)) if isinstance(value, float) else str(value)


def load_ren_netz():
    """ren_netz_auto.gpkg: Rohnetz mit automatischer Zuordnung. `verkehrsrichtung` (B/R/G) kam in Schritt 2
    per element_nr aus dem Detailnetz; routen_fernradweg, routen_quelle und quelle sind optionale Felder der App."""
    if not AUTO_PATH.exists():
        raise SystemExit(f"Fehlt: {AUTO_PATH}\nErst netzanpassungen/match_cycle_routes.py ausführen.")
    network = gpd.read_file(AUTO_PATH, layer=ren.OUTPUT_LAYER, columns=[
        "element_nr", "von_knoten", "bis_knoten", "radverkehrsnetz", "strassenname", "verkehrsrichtung",
        "routen_fernradweg", "routen_quelle", "quelle", "netz_quellen", "in_detailnetz", "hauptverkehrsstrasse",
        "knoten_anfang", "knoten_ende"])
    if network.crs is None or network.crs.to_epsg() != ren.DEFAULT_CRS:
        network = network.to_crs(CRS)
    network["von_knoten"] = network["von_knoten"].map(node_id_text)
    network["bis_knoten"] = network["bis_knoten"].map(node_id_text)
    # The app ties the ends of an edge to its from/to nodes (moving a node moves the edge end, validate.ts checks
    # the ends against the nodes). An edge that keeps an element_nr whose nodes are not at its ends gets the nodes
    # at its geometric ends here.
    actual = network["knoten_anfang"].notna() & network["knoten_ende"].notna()
    network.loc[actual, "von_knoten"] = network.loc[actual, "knoten_anfang"].map(node_id_text)
    network.loc[actual, "bis_knoten"] = network.loc[actual, "knoten_ende"].map(node_id_text)
    network = network.drop(columns=["knoten_anfang", "knoten_ende"])
    network = single_lines(network)
    network["verkehrsrichtung"] = network["verkehrsrichtung"].where(lambda column: column.isin(["B", "R", "G"]))
    logging.info(f"REN+ (ren_netz_auto): {len(network)} Linien, davon mit verkehrsrichtung "
                 f"{network['verkehrsrichtung'].notna().sum()}: {network['verkehrsrichtung'].value_counts().to_dict()}, "
                 f"quelle: {network['quelle'].value_counts().to_dict()}")
    return network


def load_sections():
    """Abschnitte der Radfernwege (Schritt 2); kanten/kandidaten als Listen von Kanten-Schlüsseln."""
    if not SECTIONS_PATH.exists():
        raise SystemExit(f"Fehlt: {SECTIONS_PATH}\nErst netzanpassungen/match_cycle_routes.py ausführen.")
    sections = gpd.read_file(SECTIONS_PATH, layer=SECTIONS_LAYER)
    if sections.crs is None or sections.crs.to_epsg() != ren.DEFAULT_CRS:
        sections = sections.to_crs(CRS)
    for column in ("kanten", "kandidaten"):
        sections[column] = [[key for key in (value or "").split("|") if key] for value in sections[column]]
    logging.info(f"Abschnitte: {len(sections)}, {sections['zustand'].value_counts().to_dict()}")
    return sections


def check_section_keys(sections, ren_netz, detail):
    """Jeder Schlüssel in kanten/kandidaten muss eine Linie der Datei treffen (ref wie in der App)."""
    known = {f"ren:{ref}" for ref in line_refs(ren_netz["element_nr"])}
    known |= {f"detailnetz:{ref}" for ref in line_refs(detail["element_nr"])}
    missing = sorted({key for column in ("kanten", "kandidaten") for keys in sections[column] for key in keys} - known)
    if missing:
        raise SystemExit(f"{len(missing)} Kanten-Schlüssel der Abschnitte fehlen im Netz (Schritte neu laufen lassen), "
                         f"z. B. {missing[:5]}")


def load_radfernwege():
    routes = gpd.read_file(RADFERNWEGE_PATH, columns=["name"])
    if routes.crs is None or routes.crs.to_epsg() != ren.DEFAULT_CRS:
        routes = routes.to_crs(CRS)
    routes["geometry"] = shapely.force_2d(routes.geometry.to_numpy())
    routes = single_lines(routes)
    logging.info(f"Radfernwege: {routes['name'].nunique()} Routen, {len(routes)} Linien")
    return routes


def source_lines(sources):
    """The lines of the source networks for the app (layer quellnetze): one LineString per row with the columns
    SOURCE_LINES_COLUMNS, simplified by SOURCE_LINES_SIMPLIFY_M. `sources` is the frame of merge_networks.py
    before merging (load_sources, remove_motorways, assign_missing_element_nr)."""
    lines = single_lines(gpd.GeoDataFrame(sources[SOURCE_LINES_COLUMNS], geometry=sources.geometry, crs=sources.crs))
    lines["geometry"] = shapely.simplify(shapely.force_2d(lines.geometry.to_numpy()), SOURCE_LINES_SIMPLIFY_M)
    return lines


def load_source_lines(detail):
    """The source networks as step 1 reads them (merge_networks.py), before they are merged. `detail` is the
    Detailnetz of merge_networks.load_detailnetz (needs strassenklasse2 for the motorway filter)."""
    sources = ren.remove_motorways(ren.load_sources(), detail)
    sources = ren.assign_missing_element_nr(sources, detail, ren.load_nodes(detail))
    lines = source_lines(sources)
    logging.info(f"Source networks (quellnetze): {lines['netz'].value_counts().to_dict()}")
    return lines


def gaps_of(sections):
    """Die Lücken der App: Abschnitte ohne eindeutige Kante ab MIN_GAP_LENGTH_M (Spalten id, name, laenge_m)."""
    gaps = sections[(sections["zustand"] == "luecke") & (sections["laenge_m"] >= MIN_GAP_LENGTH_M)].copy()
    gaps["name"] = gaps["radfernweg"]
    gaps = gaps[["id", "name", "laenge_m", "geometry"]].reset_index(drop=True)
    logging.info(f"Lücken: {len(gaps)}, {gaps['laenge_m'].sum() / 1000:.1f} km")
    return gaps


def line_direction(line, position):
    """Richtung (Einheitsvektor) der Linie am Abstand `position` vom Anfang."""
    before = line.interpolate(max(position - DIRECTION_SAMPLE_M, 0))
    after = line.interpolate(min(position + DIRECTION_SAMPLE_M, line.length))
    dx, dy = after.x - before.x, after.y - before.y
    norm = (dx * dx + dy * dy) ** 0.5
    return (dx / norm, dy / norm) if norm else (0.0, 0.0)


def crossing_angle(route, edge, point):
    """Spitzer Schnittwinkel in Grad zwischen Radfernweg und Kante am Punkt."""
    ax, ay = line_direction(route, route.project(point))
    bx, by = line_direction(edge, edge.project(point))
    cosine = min(abs(ax * bx + ay * by), 1.0)
    return float(np.degrees(np.arccos(cosine)))


def find_node_suggestions(routes, detail, nodes, gaps):
    """Punkte, an denen ein Radfernweg eine Detailnetzkante kreuzt, fern von jedem Knoten.

    Hinweise je Vorschlag: `winkel_grad` (steil = echte Kreuzung, flach = läuft eher
    parallel) und `luecke_nah` (Anfang oder Ende einer Lücke in der Nähe).
    """
    node_tree = shapely.STRtree(nodes.geometry.to_numpy())
    gap_ends = [Point(c) for line in gaps.geometry for c in (line.coords[0], line.coords[-1])]
    gap_tree = shapely.STRtree(gap_ends) if gap_ends else None

    suggestions = []
    for route_name, route in zip(routes["name"], routes.geometry):
        for edge_pos in detail.sindex.query(route, predicate="intersects"):
            edge = detail.geometry.iloc[edge_pos]
            crossing = route.intersection(edge)
            for point in getattr(crossing, "geoms", [crossing]):
                if point.geom_type != "Point":
                    continue
                if node_tree.query_nearest(point, return_distance=True)[1][0] < NODE_SUGGESTION_MIN_NODE_DISTANCE_M:
                    continue
                angle = crossing_angle(route, edge, point)
                merged = next((s for s in suggestions if s["edge_pos"] == edge_pos
                               and s["point"].distance(point) < NODE_SUGGESTION_MERGE_DISTANCE_M), None)
                if merged:
                    merged["routes"].add(route_name)
                    if angle > merged["angle"]:
                        merged["angle"], merged["point"] = angle, point
                else:
                    suggestions.append({"edge_pos": edge_pos, "point": point, "routes": {route_name}, "angle": angle})

    rows = []
    for item in suggestions:
        edge_row = detail.iloc[item["edge_pos"]]
        point = item["point"]
        station = edge_row.geometry.project(point)
        near_gap = gap_tree is not None and gap_tree.query_nearest(
            point, return_distance=True)[1][0] <= NODE_SUGGESTION_GAP_DISTANCE_M
        rows.append({
            "element_nr": edge_row["element_nr"],
            "strassenname": edge_row["strassenname"],
            "verkehrsebene": edge_row["verkehrsebene"],
            "routen": " | ".join(sorted(str(name) for name in item["routes"] if name)),
            "winkel_grad": round(item["angle"], 1),
            "steil": bool(item["angle"] >= NODE_SUGGESTION_STEEP_ANGLE_DEG),
            "luecke_nah": bool(near_gap),
            "station_m": round(station, 1),
            "abstand_ende_m": round(edge_row.geometry.length - station, 1),
            "geometry": point,
        })
    frame = gpd.GeoDataFrame(rows, geometry="geometry", crs=detail.crs)
    frame = frame.sort_values(["element_nr", "station_m"]).reset_index(drop=True)
    logging.info(f"Knotenvorschläge: {len(frame)}, davon steil {int(frame['steil'].sum())}, "
                 f"mit Lücke in der Nähe {int(frame['luecke_nah'].sum())}")
    return frame


def area_polygon(bezirk):
    districts = gpd.read_file(ren.DISTRICTS_PATH)
    if districts.crs is None or districts.crs.to_epsg() != ren.DEFAULT_CRS:
        districts = districts.to_crs(CRS)
    match = districts[districts["name"].str.casefold() == bezirk.casefold()]
    if match.empty:
        names = ", ".join(sorted(districts["name"]))
        raise SystemExit(f"Bezirk „{bezirk}“ nicht gefunden. Vorhanden: {names}")
    return match.geometry.union_all().buffer(AREA_BUFFER_M)


def within_area(frame, area):
    if area is None:
        return frame
    return frame[frame.geometry.intersects(area)].reset_index(drop=True)


def feature_collection(frame):
    """GeoJSON in WGS84 mit gerundeten Koordinaten, ohne Feature-IDs."""
    wgs84 = frame.to_crs("EPSG:4326")
    wgs84["geometry"] = shapely.set_precision(wgs84.geometry.to_numpy(), COORDINATE_GRID)
    wgs84 = wgs84.astype(object).where(wgs84.notna(), None)
    return json.loads(gpd.GeoDataFrame(wgs84, geometry="geometry", crs="EPSG:4326").to_json(drop_id=True))


def automatic_changes(area):
    """The automatic changes of step 1 (automatik.py), within `area` if given."""
    features = automatik.read(ren.AUTOMATIK_PATH)
    if not ren.AUTOMATIK_PATH.exists():
        logging.warning(f"No automatic changes: {ren.AUTOMATIK_PATH} is missing (run step 1)")
    if area is not None and features:
        points = gpd.GeoSeries([Point(f["geometry"]["coordinates"]) for f in features], crs="EPSG:4326").to_crs(CRS)
        features = [f for f, point in zip(features, points) if area.contains(point)]
    logging.info(f"Automatic changes: {len(features)}")
    return features


def file_date(path):
    match = re.search(r"\d{4}-\d{2}-\d{2}", path.name)
    if match:
        return match.group(0)
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date().isoformat()


def sha256_of(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bezirk", help="Nur dieser Bezirk (Name wie in Berlin Bezirke.gpkg), z. B. Neukölln")
    args = parser.parse_args()

    area = area_polygon(args.bezirk) if args.bezirk else None
    gebiet = slugify(args.bezirk) if args.bezirk else "berlin"

    # Gleiche Eingangsdaten für alle: vor jedem Lauf aus dem gemeinsamen Drive-Ordner
    ren.download_inputs()
    detail, detail_source = load_detailnetz()
    nodes, off_nodes = nodes_from_edges(detail)
    all_nodes = pd.concat([nodes, load_virtual_nodes()], ignore_index=True)
    all_nodes = gpd.GeoDataFrame(all_nodes, geometry="geometry", crs=nodes.crs)
    # The nodes of 2025 are app entries and not part of the file, but a crossing next to one needs no suggestion
    nodes_2025 = vk.read_registry()
    nodes_2025 = nodes_2025[nodes_2025["status"] == vk.STATUS_ACTIVE]
    nodes_for_suggestions = gpd.GeoDataFrame(
        pd.concat([all_nodes, gpd.GeoDataFrame({"id": nodes_2025[vk.ID_COLUMN], "ist_virtuell": 1},
                                               geometry=nodes_2025.geometry.to_numpy(), crs=nodes.crs)],
                  ignore_index=True), geometry="geometry", crs=nodes.crs)
    ren_netz = load_ren_netz()
    sections = load_sections()
    check_section_keys(sections, ren_netz, detail)
    routes = load_radfernwege()
    gaps = gaps_of(sections)
    source_network_lines = load_source_lines(ren.load_detailnetz())

    suggestions = find_node_suggestions(routes, detail, nodes_for_suggestions, gaps)

    # Brücken und Tunnel: Kandidaten mit den Schlüsseln der Linien wie in der App (vor dem Zuschnitt auf das Gebiet)
    structures = bauwerke.load_structures()
    bridge_nodes = None
    if structures is not None:
        detail_keyed, ren_keyed = detail.copy(), ren_netz.copy()
        detail_keyed["ref"], ren_keyed["ref"] = line_refs(detail["element_nr"]), line_refs(ren_netz["element_nr"])
        bridge_nodes = bauwerke.find_candidates(structures, detail_keyed, ren_keyed, all_nodes)

    detail = within_area(detail, area)
    suggestions = within_area(suggestions, area)
    all_nodes = within_area(all_nodes, area)
    ren_netz = within_area(ren_netz, area)
    routes = within_area(routes, area)
    source_network_lines = within_area(source_network_lines, area)
    sections = within_area(sections, area)
    gaps = within_area(gaps, area)
    if bridge_nodes is not None:
        bridge_nodes = within_area(bridge_nodes, area)

    output = {
        "schema": SCHEMA,
        "gebiet": gebiet,
        "erzeugt_am": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        # Stand des REN+, auf dem die Korrekturen der App beruhen; apply_app_result.py prüft die
        # Korrekturen gegen die Geometrie der Datei, die dort liegt.
        "ren_netz_stand": {
            "datei": AUTO_PATH.name,
            "datum": file_date(AUTO_PATH),
            "sha256": sha256_of(AUTO_PATH),
        },
        "quellen": {
            "detailnetz": file_date(detail_source),
            "ren_netz": file_date(AUTO_PATH),
            "radfernwege": file_date(RADFERNWEGE_PATH),
        },
        "detailnetz": feature_collection(detail),
        "knoten": feature_collection(all_nodes),
        "ren_netz": feature_collection(ren_netz),
        "radfernwege": feature_collection(routes),
        "radfernweg_abschnitte": feature_collection(sections),
        "luecken": feature_collection(gaps),
        "knoten_vorschlaege": feature_collection(suggestions),
    }
    if bridge_nodes is not None:
        output["bauwerk_knoten"] = feature_collection(bridge_nodes)
    output["automatik"] = {"type": "FeatureCollection", "features": automatic_changes(area)}
    output["quellnetze"] = feature_collection(source_network_lines)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"netzanpassungen_{gebiet}.json"
    path.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    logging.info(f"Geschrieben: {path} ({path.stat().st_size / 1_000_000:.1f} MB)")

    report = within_area(off_nodes, area).to_crs("EPSG:4326")
    report_path = OUTPUT_DIR / f"pruefliste_{gebiet}.csv"
    pd.DataFrame({
        "knoten": report["id"],
        "element_nr": report["element_nr"],
        "abstand_m": report["abstand_m"],
        "lon": report.geometry.x.round(7),
        "lat": report.geometry.y.round(7),
    }).to_csv(report_path, index=False)
    logging.info(f"Prüfliste: {report_path} ({len(report)} Kantenenden abseits ihres Knotens)")


if __name__ == "__main__":
    main()
