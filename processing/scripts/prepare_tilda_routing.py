#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prepare_tilda_routing.py
------------------------
Bereitet den routingfähigen TILDA-Datensatz (`routing`) für das Map-Matching vor.

Schritte:
1. Join: Jede Routing-Kante bekommt die Attribute ihres Quellobjekts
   (`source_table` + `source_id` -> `id` in bikelanes / roads / roadsPathClasses).
2. Topologie: Die Wege werden an jedem Stützpunkt geteilt, den sie mit einem anderen Weg
   teilen (OSM-Knoten an Kreuzungen liegen oft mitten im Weg). Danach endet jede Kante an
   einem Knoten. Es wird nichts geometrisch repariert.
3. Zusammenhang: Nur die größte zusammenhängende Komponente wird behalten. Bricht ab, wenn
   sie zu wenig Radinfrastruktur enthält. Ausgeschlossene Kanten landen im Report.
4. Übersetzung der TILDA-Attribute in RVN-Attribute (`translate_tilda_attributes`,
   Mapping-Regeln im Abschnitt „Übersetzung TILDA -> RVN“ unten). Es bleibt ganz Berlin.
5. Verbindungsstücke (`cycleway=link`) übernehmen Führung, Breite, Oberfläche und Schild des Wegs, von dem sie
   kommen (`inherit_link_attributes`).

INPUT:
- data/TILDA Routing Berlin.gpkg           (Export `routing`)
- data-raw-tilda/bikelanes.fgb             (Export `bikelanes`, gleicher Verarbeitungsstand)
- data-raw-tilda/roads.fgb                 (Export `roads`, gleicher Verarbeitungsstand)
- data-raw-tilda/roadsPathClasses.fgb      (Export `roadsPathClasses`, gleicher Verarbeitungsstand)

OUTPUT (output/TILDA-routing-ren/, mit --output-dir woanders):
- TILDA Routing {Bikelanes,Streets,Paths} Translated.fgb
- ausserhalb_hauptnetz.fgb                 (Kanten außerhalb der größten Komponente; fehlt, wenn es keine gibt)
- report.json                              (Kennzahlen zu Join und Topologie)

Aufruf (aus processing/):
    python scripts/prepare_tilda_routing.py
"""

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import pyogrio
from shapely import LineString

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helpers.construction_comments import collect_todo_attributes  # noqa: E402
from helpers.globals import DEFAULT_CRS  # noqa: E402
from helpers.netz import TILDA_ROUTING_DIR  # noqa: E402
from helpers.progressbar import print_progressbar  # noqa: E402
from helpers.traffic_signs import has_pflicht_sign, has_traffic_sign, has_traffic_sign_with_modifier  # noqa: E402
from helpers.width_parser import parse_width  # noqa: E402

# source_table im Routing-Datensatz -> (Rohdatei, data_source im Map-Matching)
SOURCES = {
    "bikelanes": ("bikelanes.fgb", "bikelanes"),
    "roads": ("roads.fgb", "streets"),
    "roadsPathClasses": ("roadsPathClasses.fgb", "paths"),
}
# Stützpunkte gelten bis auf 1e-7 Grad (ca. 1 cm) als identisch (Gleitkomma-Rauschen).
COORD_DECIMALS = 7


# ==================================================== Übersetzung TILDA -> RVN ==
# Übersetzt die TILDA-Attribute jeder Kante in RVN-Attribute (verkehrsri, fuehr, pflicht, breite,
# ofm, farbe, protek, trennstreifen, nutz_beschr, Länge, Kommentar). Die ursprünglichen
# TILDA-Attribute bekommen das Präfix `tilda_`.

# Konstanten
# Liste der RVN-Attribute, die auf fehlende Werte geprüft werden sollen
# (für Baustellen/temporäre Infrastruktur Kommentare)
# HINWEIS: "Kommentar" und "Länge" sind hier NICHT enthalten, da diese keine Pflichtattribute sind
CONFIG_ATTRIBUTES_TODO_CHECK = ["pflicht", "breite", "ofm", "farbe", "protek", "trennstreifen", "nutz_beschr", "fuehr", "verkehrsri"]

# Liste der neuen RVN-Attribute, die nicht umbenannt werden sollen
CONFIG_ATTRIBUTES_NOT_RENAMING = ["pflicht", "pflicht_forward", "pflicht_backward", "breite", "ofm", "farbe", "protek", "trennstreifen", "nutz_beschr", "fuehr", "fuehr_forward", "fuehr_backward", "verkehrsri", "Länge", "Kommentar"]


# Mappings für Oberflächenmaterial (OFM). Nur Werte aus den Topic-Docs von TILDA (tilda-geo,
# topic-docs/roads_bikelanes/roads.yaml, `surface`); andere OSM-Werte vereinheitlicht TILDA vorher.
# Dieselbe Zuordnung steht in graph-interface/bikegraph/sql/04_input.sql (determine_ofm).
# TILDA teilt `surface=sett` nach `sett:length`: bis 8 cm mosaic_sett, bis 13 cm small_sett, darüber large_sett; ohne
# lesbare Größe bleibt `sett` und zählt als Großstein. Herleitung: https://github.com/FixMyBerlin/private-issues/issues/3961
MAPPING_OFM_SURFACE = {
    "asphalt": "Asphalt",
    "concrete": "Beton (Platte etc.)",
    "concrete:plates": "Beton (Platte etc.)",
    "concrete:lanes": "Beton (Platte etc.)",
    "paving_stones": "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)",
    "mosaic_sett": "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)",
    "small_sett": "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)",
    "bricks": "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)",
    "large_sett": "Kopfsteinpflaster / Großstein",
    "sett": "Kopfsteinpflaster / Großstein",
    "stone": "Kopfsteinpflaster / Großstein",
    "unpaved": "Ungebunden",
    "ground": "Ungebunden", 
    "grass": "Ungebunden",
    "sand": "Ungebunden",
    "compacted": "Ungebunden",
    "fine_gravel": "Ungebunden",
    "pebblestone": "Ungebunden",
    "gravel": "Ungebunden",
}

# Geschliffenes Kopfsteinpflaster ist eben und zählt als „Gepflastert“. TILDA schreibt den Hinweis in `description`,
# wenn der Weg in OSM `surface=sett` und den Text „Kopfsteinpflaster geschliffen (<Jahr>)“ in `description` hat.
GROUND_SETT_HINT = "TILDA_sett_grinding"
OFM_LARGE_SETT = MAPPING_OFM_SURFACE["large_sett"]
OFM_GROUND_SETT = MAPPING_OFM_SURFACE["small_sett"]

# Mappings für physische Protektion (PROTEK)
MAPPING_PROTEK_SEPARATION = {
    "bollard": "Poller (auf Sperrfläche)",
    "bump": "Schwellen (auf Sperrfläche)",
    "vertical_panel": "Leitboys (flexibel, auf Breitstrich, ohne Sperrfläche)",
    "flex_post": "Leitboys (flexibel, auf Breitstrich, ohne Sperrfläche)",

    "planter": "Sonstige (z.B. Pflanzkübel, Leitplanke)",
    "guard_rail": "Sonstige (z.B. Pflanzkübel, Leitplanke)",
    "fence": "Sonstige (z.B. Pflanzkübel, Leitplanke)",
    "jersey_barrier": "Sonstige (z.B. Pflanzkübel, Leitplanke)",
    
    "no": "Ohne"
}

# TILDA-Kategorie der Verbindungsstücke (`cycleway=link`)
LINK_CATEGORY = "cyclewayLink"

# Traffic Signs für Nutzungsbeschränkungen
TRAFFIC_SIGNS_NUTZ_BESCHR = ["Gehwegschäden", "Radwegschäden", "Geh- und Radwegschäden"]

# Liste der zu entfernenden Attribute (ohne tilda-Prefix)
# Enthält sowohl Attribute von Bikelanes, Roads und Paths
# (`maxspeed*` und `smoothness_source` bleiben, siehe add_maxspeed_attributes; `parent_maxspeed` und
# `adjoining_maxspeed` gehen darin auf, `maxspeed_details` liest das Matching nicht)
CONFIG_REMOVE_TILDA_ATTRIBUTES = [
    "lit", "description", "maxspeed_name_ref", "maxspeed_confidence", "mapillary_coverage",  "bridge", "tunnel", "todos", "updated_age", "updated_at", "surface_confidence", "surface_source", "smoothness_confidence", "length", "offset", "_parent_highway",
    "parent_maxspeed", "adjoining_maxspeed", "maxspeed_details",
]

# --------------------------------------------------------- Hilfsfunktionen --
def determine_verkehrsri(row, data_source: str) -> str:
    """
    Bestimmt die Verkehrsrichtung (Radverkehr) basierend auf oneway-Attributen.
    
    Args:
        row: Datenzeile mit OSM-Attributen
        data_source: Art der Daten ("bikelanes", "streets", "paths")
    
    Returns:
        Verkehrsrichtung oder TODO-Hinweis
    """
    # TILDA schreibt fehlende Werte und oneway=no als null; pandas liest sie als NaN, str(NaN) wäre "nan".
    oneway = "" if pd.isna(row.get("oneway")) else str(row.get("oneway")).strip()
    oneway_bicycle = "" if pd.isna(row.get("oneway_bicycle")) else str(row.get("oneway_bicycle")).strip()
    
    if data_source == "bikelanes":
        # Spezifische Regeln für bikelanes
        if oneway == "yes":
            return "Einrichtungsverkehr"
        elif oneway == "no":
            return "Zweirichtungsverkehr"
        elif oneway == "car_not_bike":
            return "Zweirichtungsverkehr"
        elif oneway == "assumed_no":
            # Prüfen ob die Daten präzisiert werden müssen
            return "Zweirichtungsverkehr"
        elif oneway == "implicit_yes":
            # Prüfen ob die Daten präzisiert werden müssen
            return "Einrichtungsverkehr"
        elif not oneway or oneway in ["None", "none"]:
            # Fehlende Werte
            return f"[TODO] Fehlender Wert: oneway={oneway}"
        else:
            logging.warning(f"Unbekannter oneway-Wert für bikelanes: {oneway}, osm_id={row.get('osm_id', 'unbekannt')}")
            return f"[TODO] Fehlerhafter Wert: oneway={oneway}"
    
    elif data_source in ["streets", "paths"]:
        # Spezifische Regeln für streets und paths
        if not oneway or oneway in ["None", "none", "nil"]:
            # oneway=nil oder leere Werte
            return "Zweirichtungsverkehr"
        # Muss als zweites stehen
        elif oneway_bicycle == "no":
            return "Zweirichtungsverkehr"
        elif oneway == "yes":
            return "Einrichtungsverkehr"
        elif oneway == "yes_dual_carriageway":
            return "Einrichtungsverkehr"
        elif oneway == "no":
            return "Zweirichtungsverkehr"
        else:
            logging.warning(f"Unbekannter oneway-Wert für {data_source}: {oneway}, osm_id={row.get('osm_id', 'unbekannt')}")
            return f"[TODO] Fehlerhafter Wert: oneway={oneway}"
    
    # Fallback
    logging.warning(f"Unbekannter data_source für verkehrsri: {data_source}")
    return f"[TODO] Fehlerhafter Wert: data_source={data_source}"


def determine_fuehrung(row) -> str:
    """
    Bestimmt die Art der Radverkehrsführung aus der Kategorie des TILDA-Routings (`routing_category`) und
    dem Verkehrszeichen. `routing_category` trägt jede Kante: bei Radwegen die `category` von bikelanes, bei
    Straßen (roads) `mixedTrafficMotor`, bei Wegen (roadsPathClasses) `mixedTrafficFoot`.

    Args:
        row: Datenzeile mit `routing_category` und den Attributen des Quellobjekts

    Returns:
        Radverkehrsführungstyp oder "[TODO] Führung fehlt"
    """
    category = str(row.get("routing_category", "")).strip()
    traffic_sign = str(row.get("traffic_sign", "")).strip()
    road = "" if pd.isna(row.get("road")) else str(row.get("road"))

    # Querungen in OSM (`road` endet auf `_crossing`) sind Kreuzungswege. Unter den Wegen (roadsPathClasses)
    # haben `footway_crossing` und `footway_cycleway_crossing` im Routing nicht die Kategorie `crossing`.
    if category == "crossing" or road.endswith("_crossing"):
        return "Kreuzungsweg"
    if category == "mixedTrafficMotor":
        return "Mischverkehr mit motorisiertem Verkehr"
    elif category == "mixedTrafficFoot":
        return "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"
    elif category == "cyclewayOnHighway_exclusive" or category == "cyclewayOnHighwayBetweenLanes":
        return "Radfahrstreifen"
    elif category == "sharedBusLaneBikeWithBus":
        return "Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)"
    elif category == "sharedBusLaneBusWithBike":
        return "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)"
    elif category == "cyclewayOnHighwayProtected":
        return "Geschützter Radfahrstreifen"
    elif category == "cyclewayOnHighway_advisory":
        return "Schutzstreifen"
    elif category in ["bicycleRoad", "bicycleRoad_vehicleDestination"]:
        return "Fahrradstraße /-zone (Z 244)"
    elif any(category.startswith(cat) for cat in ["footAndCyclewayShared", "footAndCyclewaySegregated", "cycleway_adjoining"]):
        # Prüfe auf gemeinsamen Geh- und Radweg mit Z240
        if category.startswith("footAndCyclewayShared") and has_traffic_sign(traffic_sign, "240"):
            return "Gemeinsamer Geh- und Radweg mit Z240"
        # `traffic_sign=none`: vor Ort steht kein Schild. Ein fehlender Tag heißt „unbekannt“ und bleibt Radweg, die
        # Prüfung B-VERKEHRSZEICHEN listet ihn (helpers/verkehrszeichen.py)
        if category.startswith("footAndCyclewayShared") and traffic_sign == "none":
            return "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"
        return "Radweg"
    elif category == "cycleway_isolated":
        return "Radweg"
    elif category.startswith("footwayBicycleYes"):
        # Prüfe auf Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10), das Zusatzzeichen muss an Z239 hängen
        if has_traffic_sign_with_modifier(traffic_sign, "239", "1022-10"):
            return "Gehweg mit Zusatzzeichen \"Radverkehr frei\" (Z239 mit Z1022-10)"
        # Falls kein traffic_sign vorhanden, als Sonstige Wege klassifizieren
        elif traffic_sign.strip() in ["none", "nan"]:
            return "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"
        else:
            return "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"
    elif category == "pedestrianAreaBicycleYes" and has_traffic_sign_with_modifier(traffic_sign, "242.1", "1022-10"):
        return "Fußgängerzone \"Radverkehr frei\" (Z242 mit Z1022-10)"
    elif category == "sharedMotorVehicleLane":
        return "Mischverkehr mit motorisiertem Verkehr"
    elif category == "pedestrianAreaBicycleYes":
        return "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"
    elif category == "needsClarification":
        return "[TODO] Klärung notwendig"
    elif category == LINK_CATEGORY:
        return "[TODO] Führung fehlt"  # inherit_link_attributes setzt danach die Führung der Quelle

    logging.warning(f"Keine Führung gefunden für category={category}, traffic_sign={traffic_sign}, osm_id={row.get('osm_id', 'unbekannt')}")
    return "[TODO] Führung fehlt"


def determine_fuehrung_by_direction(row, oneway: bool) -> tuple[str, str | None, str | None]:
    """
    Führung eines Wegs, bei gemeinsamen Geh- und Radwegen mit Z240 in `traffic_sign:forward` oder `:backward` je
    Fahrtrichtung: Nur die Richtung mit dem Schild ist „Gemeinsamer Geh- und Radweg mit Z240“. Die andere folgt mit
    ihrem eigenen Schild den Regeln von determine_fuehrung: `none` ist „Sonstige Wege“, ein anderes Schild oder ein
    fehlender Tag „Radweg“. Ist `traffic_sign` gesetzt, gilt es für beide Richtungen, ein Z240 in einer Richtung kommt
    dort dazu.

    Args:
        row: Datenzeile mit `routing_category` und den Attributen des Quellobjekts
        oneway: Einrichtungsverkehr; es zählt nur die Linienrichtung (forward)

    Returns:
        (fuehr, fuehr_forward, fuehr_backward). Die beiden Richtungen sind nur gefüllt, wenn sie sich unterscheiden;
        das Map-Matching setzt dann den Wert der Fahrtrichtung ein. `fuehr` ist in diesem Fall der Wert mit Z240,
        damit gelten im Matching die Regeln für beschilderte Radwege.
    """
    fuehr = determine_fuehrung(row)
    signs = (row.get("traffic_sign_forward"), row.get("traffic_sign_backward"))
    if not str(row.get("routing_category", "")).startswith("footAndCyclewayShared") or not any(
        has_traffic_sign(sign, "240") for sign in signs
    ):
        return fuehr, None, None
    has_general_sign = pd.notna(row.get("traffic_sign")) and str(row.get("traffic_sign")).strip() != ""
    forward, backward = (
        determine_fuehrung({**row, "traffic_sign": sign})
        if has_traffic_sign(sign, "240") or not has_general_sign else fuehr
        for sign in signs
    )
    if oneway or forward == backward:
        return forward, None, None
    signed = next(value for value in (forward, backward) if "Z240" in value)
    return signed, forward, backward


def determine_breite(row, fuehr: str):
    """Breite des Wegs in Metern: `width_effective`, sonst `width`."""
    width_value = row.get("width_effective") if pd.notna(row.get("width_effective")) else row.get("width")
    return parse_width(width_value)


def determine_pflicht_by_direction(row, data_source: str, oneway: bool) -> tuple[bool, str | None, str | None]:
    """
    Benutzungspflicht (Zeichen PFLICHT_SIGNS in helpers/traffic_signs.py) eines Wegs je Fahrtrichtung: Ein Schild gilt nur in der Richtung, in der es
    steht. `traffic_sign` gilt für beide, `traffic_sign:forward` und `:backward` nur für ihre Richtung. Eine Richtung
    ohne Tag ist wie ein Weg ohne Tag nicht benutzungspflichtig (docs/decisions/0001-signs-per-direction.md).

    Args:
        row: Datenzeile mit OSM-Attributen
        data_source: Art der Daten ("bikelanes", "streets", "paths")
        oneway: Einrichtungsverkehr; es zählt nur die Linienrichtung (forward)

    Returns:
        (pflicht, pflicht_forward, pflicht_backward). Die beiden Richtungen sind nur gefüllt ("True"/"False"), wenn sie
        sich unterscheiden; das Map-Matching setzt dann den Wert der Fahrtrichtung ein. `pflicht` ist dann True.
    """
    # TODO Evntuell anpassen path, wenn fahrradwege rausfallen
    if data_source in ["streets"]:
        return False, None, None  # Immer "Nein" für streets

    forward, backward = (has_pflicht_sign(row.get("traffic_sign"), row.get(f"traffic_sign_{direction}"))
                         for direction in ("forward", "backward"))
    if oneway or forward == backward:
        return forward, None, None
    return True, str(forward), str(backward)


def determine_ofm(row) -> str:
    """
    Bestimmt das Oberflächenmaterial basierend auf surface-Attribut.
    Geschliffenes Kopfsteinpflaster (Hinweis von TILDA in `description`) zählt als „Gepflastert“.
    Alle nicht zugeordneten Surface-Werte werden als "Sonstige" kategorisiert.
    
    Args:
        row: Datenzeile mit OSM-Attributen
    
    Returns:
        Oberflächenmaterial-Kategorie oder "NICHT-GEFUNDEN"
    """
    surface = str(row.get("surface", "")).strip().lower()
    
    if not surface or surface == "nan":
        return "NICHT-GEFUNDEN"
    
    # Nur Großstein: Auf einem Asphaltstreifen neben geschliffenem Pflaster bleibt der Wert Asphalt
    if GROUND_SETT_HINT in str(row.get("description", "")) and MAPPING_OFM_SURFACE.get(surface) == OFM_LARGE_SETT:
        return OFM_GROUND_SETT

    # Prüfe auf "none" Wert
    if surface == "none":
        return "[TODO] Fehlt"
    
    # Prüfe Mappings
    if surface in MAPPING_OFM_SURFACE:
        return MAPPING_OFM_SURFACE[surface]
    
    # Alle anderen surface-Werte werden als "Sonstige" kategorisiert
    logging.info(f"Surface-Wert '{surface}' wird als 'Sonstige' kategorisiert")
    return "Sonstige"


def determine_farbe(row) -> bool:
    """
    Bestimmt ob eine durchgehende farbliche Beschichtung vorliegt.
    
    Args:
        row: Datenzeile mit OSM-Attributen
    
    Returns:
        True wenn rote oder grüne Färbung vorliegt
    """
    surface_color = str(row.get("surface_color", "")).strip().lower()
    
    return surface_color in ["red", "green"]


def determine_protek(row) -> str:
    """
    Bestimmt die Art der physischen Protektion.
    Nur relevant für geschützte Radfahrstreifen.
    
    Args:
        row: Datenzeile mit OSM-Attributen
    
    Returns:
        Protektionsart oder "NICHT-GEFUNDEN"
    """
    category = str(row.get("category", "")).strip()
    
    # Nur für geschützte Radfahrstreifen relevant
    if category != "cyclewayOnHighwayProtected":
        return "Ohne"
    
    # Prüfe verschiedene Separation-Attribute (left/right)
    for side in ["left", "right"]:
        separation = row.get(f"separation_{side}", "") or row.get("separation", "")
        traffic_mode = row.get(f"traffic_mode_{side}", "")
        markings = row.get(f"marking_{side}", "") or row.get("marking", "")
        
        separation_str = str(separation).strip().lower()
        
        # Ruhender Verkehr mit Sperrfläche
        if str(traffic_mode).strip().lower() == "parking" and "barred_area" in str(markings).lower():
            return "Ruhender Verkehr (mit Sperrfläche)"
        
        # Prüfe Separation-Mappings
        if separation_str in MAPPING_PROTEK_SEPARATION:
            return MAPPING_PROTEK_SEPARATION[separation_str]
        
        # Nur Sperrfläche
        if "barred_area" in str(markings).lower() and separation_str == "no":
            return "nur Sperrfläche"
    
    # TODO: Weitere komplexe Logik für Poller mit/ohne Sperrfläche
    logging.warning(f"Keine Protektion gefunden für Feature {row.get('osm_id', 'unbekannt')}")
    return "Protektionstyp nicht bekannt"


def determine_trennstreifen(row) -> str:
    """
    Bestimmt das Vorhandensein eines Sicherheitstrennstreifens.
    
    Für Fahrradstraßen: Prüft beide Seiten (left/right)
    - "ja" wenn auf mindestens einer Seite: Parking + (Buffer > 0 ODER Markierung vorhanden)
    - "nein" wenn Parking vorhanden, aber weder Buffer noch Markierung
    - "entfällt" wenn kein Parking auf beiden Seiten
    
    Für andere Infrastrukturtypen: Nur rechte Seite relevant (siehe unten)

    Args:
        row: Datenzeile mit OSM-Attributen

    Returns:
        "ja", "nein" oder "entfällt"
    """
    category = str(row.get("category", "")).strip().lower()

    if category.startswith("bicycleroad"):
        has_parking = False
        has_trennstreifen = False
        
        for side in ["left", "right"]:
            traffic_mode = str(row.get(f"traffic_mode_{side}", "")).strip().lower()
            markings = str(row.get(f"marking_{side}", "")).strip().lower()
            buffer_value = row.get(f"buffer_{side}", None)
            is_parking = traffic_mode == "parking"
            
            if is_parking:
                has_parking = True
                
                # Prüfe ob Buffer vorhanden ist
                try:
                    buffer_val = float(buffer_value) if buffer_value is not None and buffer_value != "" else None
                except (ValueError, TypeError):
                    buffer_val = None
                
                # Trennstreifen wenn Buffer vorhanden ODER Markierung vorhanden
                has_buffer = buffer_val is not None and buffer_val > 0
                has_marking = "dashed_line" in markings or "solid_line" in markings
                
                if has_buffer or has_marking:
                    has_trennstreifen = True
        
        # Wenn Trennstreifen auf mindestens einer Seite gefunden
        if has_trennstreifen:
            return "ja"
        # Wenn Parking vorhanden aber kein Trennstreifen (weder Buffer noch Markierung)
        elif has_parking:
            return "nein"
        # Kein Parking auf beiden Seiten
        else:
            return "entfällt"

    traffic_mode_right = str(row.get("traffic_mode_right", "")).strip().lower()
    markings_right = str(row.get("marking_right", "")).strip().lower()
    is_parking_right = traffic_mode_right == "parking"
    buffer_right = row.get("buffer_right", None)

    # Kein rechtsseitig ruhender Verkehr
    if not is_parking_right:
        return "entfällt"

    # Überprüfe, ob buffer_right vorhanden und mindestens 0.6 ist
    try:
        buffer_right_val = float(buffer_right) if buffer_right is not None and buffer_right != "" else None
    except (ValueError, TypeError):
        buffer_right_val = None

    if is_parking_right and buffer_right_val is not None and buffer_right_val >= 0.6:
        return "ja"

    return "nein"


def determine_nutz_beschr(row, fuehr: str) -> str:
    """
    Bestimmt Nutzungsbeschränkungen aufgrund baulicher Mängel.
    Wende Nutzungsbeschränkungen nicht auf Wege mit Mischverkehr an.
    
    Args:
        row: Datenzeile mit OSM-Attributen
        fuehr: Art der Radverkehrsführung
    
    Returns:
        Nutzungsbeschränkung oder "keine"
    """
    # Keine Nutzungsbeschränkungen für Mischverkehr mit motorisiertem Verkehr
    if fuehr == "Mischverkehr mit motorisiertem Verkehr":
        return "keine"
    
    traffic_sign = str(row.get("traffic_sign", ""))
    
    # Prüfe auf Schadensschilder
    for sign in TRAFFIC_SIGNS_NUTZ_BESCHR:
        if sign in traffic_sign:
            return "Schadensschild/StVO Zusatzeichen (Straßenschäden, Gehwegschäden, Radwegschäden)"
    
    # Fall Physische Sperre (Absperrschranke Z600) - noch nicht implementiert
    # Wird durch Override und TILDA Hinweise abgebildet.
    
    return "keine"


# Fahrrad-Zugang aus TILDA-`routing` (`access_bicycle`), bei dem Radfahren nicht erlaubt ist.
ACCESS_BICYCLE_RESTRICTED = {"no", "destination", "private", "customers", "delivery", "permit", "agricultural_or_forestry"}


def cycling_restriction(row) -> str | None:
    """Hinweis, wenn Radfahren auf dem Weg nach OSM nicht erlaubt ist (TILDA `routing.access_bicycle`).

    Solche Wege bleiben im Ergebnis, damit sichtbar wird, wo ein Weg für den Radverkehr geöffnet werden könnte.
    """
    value = row.get("routing_access_bicycle")
    if isinstance(value, str) and value in ACCESS_BICYCLE_RESTRICTED:
        return f"Radverkehr nicht erlaubt (access_bicycle={value})"
    return None


def combine_nutz_beschr(*parts: str | None) -> str:
    """Mehrere Nutzungsbeschränkungen nebeneinander; "keine", wenn es keine gibt."""
    present = [p for p in parts if p and p != "keine"]
    return "; ".join(present) if present else "keine"


def determine_kommentar(row, translated_row=None) -> str:
    """
    Bestimmt den Kommentar basierend auf dem lifecycle-Attribut und fehlenden Attributen.
    
    Wenn lifecycle=construction oder lifecycle=construction_no_access:
    - Hauptkommentar: "Derzeit Baustelle (Stand ...)"
    - Zusatzkommentare: Für jedes Attribut aus CONFIG_ATTRIBUTES_TODO_CHECK mit [TODO] 
      oder fehlendem Wert wird hinzugefügt: "{Attributname} Attribut fehlt aufgrund von Baustelle"
    
    Wenn lifecycle=temporary:
    - Hauptkommentar: "Temporäre Markierungen zum Erhebungszeitpunkt"
    - Zusatzkommentare: Für jedes Attribut aus CONFIG_ATTRIBUTES_TODO_CHECK mit [TODO] 
      oder fehlendem Wert wird hinzugefügt: "{Attributname} Attribut fehlt aufgrund von temporärer Infrastruktur"
    
    Args:
        row: Datenzeile mit OSM-Attributen
        translated_row: Optional - Datenzeile mit übersetzten RVN-Attributen (nach Translation)
    
    Returns:
        Kommentar oder None (null)
    """
    lifecycle = str(row.get("lifecycle", "")).strip().lower()
    
    comments = []
    
    # Behandle beide construction-Varianten
    if lifecycle in ["construction", "construction_no_access"]:
        # Hauptkommentar: Baustelle
        updated_at = row.get("updated_at")
        try:
            if updated_at and str(updated_at).strip() and str(updated_at).strip() != "nan":
                # Konvertiere Unix-Timestamp zu lesbarem Datum
                timestamp = int(float(str(updated_at).strip()))
                date_str = datetime.fromtimestamp(timestamp).strftime("%d.%m.%Y")
                comments.append(f"Derzeit Baustelle (Stand {date_str})")
            else:
                comments.append("Derzeit Baustelle (Stand unbekannt)")
        except (ValueError, TypeError, OSError) as e:
            logging.warning(f"Fehler beim Formatieren des updated_at Datums: {updated_at}, Fehler: {e}")
            comments.append("Derzeit Baustelle (Stand unbekannt)")
        
        # Zusatzkommentare: Fehlende Attribute aufgrund Baustelle
        if translated_row is not None:
            todo_attrs = collect_todo_attributes(translated_row, CONFIG_ATTRIBUTES_TODO_CHECK, include_missing=True)
            for attr in todo_attrs:
                # Kapitalisiere ersten Buchstaben des Attributnamens
                attr_display = attr.capitalize()
                comments.append(f"{attr_display} Attribut fehlt aufgrund von Baustelle")
    
    elif lifecycle == "temporary":
        comments.append("Temporäre Markierungen zum Erhebungszeitpunkt")
        
        # Zusatzkommentare: Fehlende Attribute aufgrund temporärer Infrastruktur
        if translated_row is not None:
            todo_attrs = collect_todo_attributes(translated_row, CONFIG_ATTRIBUTES_TODO_CHECK, include_missing=True)
            for attr in todo_attrs:
                # Kapitalisiere ersten Buchstaben des Attributnamens
                attr_display = attr.capitalize()
                comments.append(f"{attr_display} Attribut fehlt aufgrund von temporärer Infrastruktur")
    
    # Verbinde alle Kommentare mit Semikolon
    if comments:
        return "; ".join(comments)
    
    return None


def assign_prefix_and_remove_unnecessary_attrs(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Fügt den Prefix 'tilda_' zu allen ursprünglichen Attributen hinzu und entfernt bestimmte unerwünschte Attribute.
    
    Args:
        gdf: GeoDataFrame mit TILDA-Attributen
    
    Returns:
        GeoDataFrame mit umbenannten Spalten
    """
    # Entferne diese Spalten, falls vorhanden
    gdf = gdf.drop(columns=[col for col in CONFIG_REMOVE_TILDA_ATTRIBUTES if col in gdf.columns], errors='ignore')
    
    # Erstelle Mapping für Umbenennung
    rename_mapping = {}
    for col in gdf.columns:
        if col not in CONFIG_ATTRIBUTES_NOT_RENAMING and col != "geometry":
            rename_mapping[col] = f"tilda_{col}"
    
    return gdf.rename(columns=rename_mapping)


def _text_or_none(series: pd.Series) -> pd.Series:
    """Werte als Text ohne Nachkommastelle bei ganzen Zahlen (30.0 -> "30"), leere Werte als None."""
    def convert(value):
        if pd.isna(value):
            return None
        if isinstance(value, (int, float)) and float(value).is_integer():
            return str(int(value))
        text = str(value).strip()
        return text or None
    # Liste statt Series.map: map auf Textspalten macht aus None wieder NaN
    return pd.Series([convert(value) for value in series], index=series.index, dtype=object)


def _first_column(gdf: gpd.GeoDataFrame, *names: str) -> pd.Series:
    """Erste vorhandene Spalte (Exporte nennen OSM-Tags mit `:` mal mit `_`), sonst leere Serie."""
    for name in names:
        if name in gdf.columns:
            return _text_or_none(gdf[name])
    return pd.Series([None] * len(gdf), index=gdf.index, dtype=object)


# Zweites Tempo der Straße aus TILDA (roads): Tempo, wann es gilt, in welcher Richtung der Linie (siehe
# add_maxspeed_attributes); das Matching (map-matching/src/pipeline.rs, travel_maxspeed) bildet daraus das Tempo je
# Fahrtrichtung
CONDITIONAL_COLUMNS = ["maxspeed_conditional", "maxspeed_conditional_category", "maxspeed_conditional_direction"]
FLIPPED_DIRECTION = {"forward": "backward", "backward": "forward"}


def same_direction(line, parent_line) -> bool | None:
    """Läuft `line` in Linienrichtung von `parent_line`? Vergleicht die Projektion zweier Punkte (bei 25 % und
    75 % von `line`) auf `parent_line`; None, wenn sie auf dieselbe Stelle fallen."""
    a = parent_line.project(line.interpolate(0.25, normalized=True))
    b = parent_line.project(line.interpolate(0.75, normalized=True))
    return None if a == b else b > a


def read_parent_conditionals(raw_dir: Path, crs) -> gpd.GeoDataFrame:
    """Straßen mit zweitem Tempo (Export `roads`) mit Geometrie in `crs`, Index `id`; leer bei älteren Exporten."""
    path = raw_dir / SOURCES["roads"][0]
    columns = [c for c in CONDITIONAL_COLUMNS if c in pyogrio.read_info(path)["fields"]]
    if "maxspeed_conditional_category" not in columns:
        return gpd.GeoDataFrame(columns=CONDITIONAL_COLUMNS, geometry=[], crs=crs)
    roads = pyogrio.read_dataframe(path, columns=["id"] + columns)
    roads = roads[roads["maxspeed_conditional_category"].notna()].to_crs(crs)
    return roads.set_index("id")


def add_maxspeed_attributes(gdf: gpd.GeoDataFrame, data_source: str,
                            parent_roads: gpd.GeoDataFrame | None = None) -> gpd.GeoDataFrame:
    """
    Bildet die Höchstgeschwindigkeit der Fahrbahn für das Map-Matching ab (danach `tilda_`-Präfix):
    - `maxspeed` / `maxspeed_source`: Tempo werktags tagsüber. roads (Fahrbahn): TILDA `maxspeed` und
      `maxspeed_source`. bikelanes: `parent_maxspeed`, sonst `adjoining_maxspeed` (Quelle = Name der Spalte).
      Wege: `adjoining_maxspeed`.
    - `maxspeed_conditional`, `maxspeed_conditional_category`, `maxspeed_conditional_direction`: zweites Tempo
      der Straße (TILDA roads), die Richtung `forward`/`backward` relativ zur Linie des Wegs, leer für beide.
      roads: die eigenen Werte. bikelanes mit `parent_maxspeed`: die Werte der Straße (`parent_roads`, Index
      `id`; die Straße steht vorne in der `id` des Radwegs), die Richtung umgedreht, wenn der Radweg gegen die
      Linie der Straße läuft (die linke Seite meist). Wege und Radwege mit `adjoining_maxspeed`: leer.
    Das Map-Matching bildet daraus je Fahrtrichtung das Tempo (map-matching/src/pipeline.rs, travel_maxspeed).
    """
    gdf = gdf.copy()
    n = len(gdf)
    empty = pd.Series([None] * n, index=gdf.index, dtype=object)
    if data_source == "streets":
        maxspeed = _first_column(gdf, "maxspeed")
        source = _first_column(gdf, "maxspeed_source")
        conditional = {c: _first_column(gdf, c) for c in CONDITIONAL_COLUMNS}
    else:
        parent = _first_column(gdf, "parent_maxspeed") if data_source == "bikelanes" else empty
        adjoining = _first_column(gdf, "adjoining_maxspeed")
        maxspeed = parent.where(parent.notna(), adjoining)
        source = pd.Series(
            ["parent_maxspeed" if pd.notna(p) else "adjoining_maxspeed" if pd.notna(a) else None for p, a in zip(parent, adjoining)],
            index=gdf.index, dtype=object,
        )
        rows = [[None] * len(CONDITIONAL_COLUMNS) for _ in range(n)]
        if data_source == "bikelanes" and parent_roads is not None and len(parent_roads) and "id" in gdf.columns:
            parent_id = gdf["id"].astype(str).str.extract(r"^(way/\d+)", expand=False)
            has_parent = ((source == "parent_maxspeed") & parent_id.isin(parent_roads.index)).to_numpy()
            parent_text = {c: _text_or_none(parent_roads[c]) if c in parent_roads else None for c in CONDITIONAL_COLUMNS}
            for pos in np.flatnonzero(has_parent):
                pid = parent_id.iloc[pos]
                values = [parent_text[c][pid] if parent_text[c] is not None else None for c in CONDITIONAL_COLUMNS]
                direction = values[2]
                if direction in FLIPPED_DIRECTION:
                    same = same_direction(gdf.geometry.iloc[pos], parent_roads.geometry[pid])
                    if same is None:
                        continue  # Richtung nicht bestimmbar: kein zweites Tempo
                    if not same:
                        values[2] = FLIPPED_DIRECTION[direction]
                rows[pos] = values
            logging.info(f"{int(has_parent.sum())} Radwege mit dem zweiten Tempo ihrer Straße")
        conditional = {c: pd.Series([row[i] for row in rows], index=gdf.index, dtype=object)
                       for i, c in enumerate(CONDITIONAL_COLUMNS)}
    gdf["maxspeed"] = maxspeed
    gdf["maxspeed_source"] = source
    for c in CONDITIONAL_COLUMNS:
        gdf[c] = conditional[c]
    return gdf


def lane_implicit_oneway_to_yes(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Schreibt `oneway=implicit_yes` an Spuren auf der Fahrbahn (Seitenlinien `…/cycleway/left|right`, keine
    Radwege oder Wege neben der Fahrbahn) als `yes`.

    An einer Spur ist die Fahrtrichtung der Seite der Standard (StVO, Wiki); TILDA schreibt dann `implicit_yes`,
    mit Tag `yes`. Im Ergebnis soll beides gleich aussehen. Radwege und Wege (`*_adjoining`, `*_isolated`) werden
    ausdrücklich gemappt, dort bleibt `implicit_yes` als Hinweis auf den fehlenden Tag.
    """
    if "oneway" not in gdf.columns or "id" not in gdf.columns or "category" not in gdf.columns:
        return gdf
    category = gdf["category"].fillna("").astype(str)
    is_lane = (
        gdf["id"].astype(str).str.contains("/cycleway/", regex=False)
        & ~category.str.contains("_adjoining|_isolated", regex=True)
    )
    mask = is_lane & (gdf["oneway"] == "implicit_yes")
    logging.info(f"{int(mask.sum())} Spuren mit oneway=implicit_yes als yes übernommen")
    gdf.loc[mask, "oneway"] = "yes"
    return gdf


def translate_tilda_attributes(gdf: gpd.GeoDataFrame, data_source: str,
                               parent_roads: gpd.GeoDataFrame | None = None) -> gpd.GeoDataFrame:
    """
    Übersetzt TILDA-Attribute in RVN-Attribute basierend auf den Mapping-Regeln.
    
    Args:
        gdf: GeoDataFrame mit TILDA-Daten
        data_source: Art der Daten ("bikelanes", "streets", "paths")
        parent_roads: Straßen mit zweitem Tempo für die Radwege auf ihnen (read_parent_conditionals)
    
    Returns:
        GeoDataFrame mit RVN-Attributen
    """
    logging.info(f"Übersetze {len(gdf)} Features vom Typ '{data_source}'")

    result_gdf = gdf.copy()
    if data_source == "bikelanes":
        result_gdf = lane_implicit_oneway_to_yes(result_gdf)

    # Zähler für nicht-gefundene Zuordnungen
    not_found_counts = {
        "fuehr": 0,
        "ofm": 0,
        "protek": 0
    }
    
    total = len(result_gdf)
    show_progress = sys.stdout.isatty()

    # Zeilen als dicts (haben `.get` wie eine Series); die Ergebnisse werden je Attribut in Listen
    # gesammelt und am Ende einmal als Spalten gesetzt. Zuweisungen je Zelle über `.loc` sind langsam.
    records = result_gdf.drop(columns=result_gdf.geometry.name).to_dict("records")
    translated = {attr: [] for attr in ["verkehrsri", "fuehr", "fuehr_forward", "fuehr_backward", "pflicht", "pflicht_forward", "pflicht_backward", "breite", "ofm", "farbe", "protek", "trennstreifen", "nutz_beschr"]}
    kommentare = []
    for idx, row in enumerate(records, 1):
        verkehrsri = determine_verkehrsri(row, data_source)
        oneway = verkehrsri == "Einrichtungsverkehr"
        fuehr, fuehr_forward, fuehr_backward = determine_fuehrung_by_direction(row, oneway)
        pflicht, pflicht_forward, pflicht_backward = determine_pflicht_by_direction(row, data_source, oneway)
        values = {
            "verkehrsri": verkehrsri,
            "fuehr": fuehr,
            "fuehr_forward": fuehr_forward,
            "fuehr_backward": fuehr_backward,
            "pflicht": pflicht,
            "pflicht_forward": pflicht_forward,
            "pflicht_backward": pflicht_backward,
            "breite": determine_breite(row, fuehr),
            "ofm": determine_ofm(row),
            "farbe": determine_farbe(row),
            "protek": determine_protek(row),
            "trennstreifen": determine_trennstreifen(row),
            # Nutzungsbeschränkung (berücksichtigt die bereits bestimmte Führung)
            "nutz_beschr": combine_nutz_beschr(determine_nutz_beschr(row, fuehr), cycling_restriction(row)),
        }
        for attr in ("fuehr", "ofm", "protek"):
            if values[attr] == "NICHT-GEFUNDEN":
                not_found_counts[attr] += 1
        for attr, value in values.items():
            translated[attr].append(value)
        # Kommentar NACH allen anderen Attributen, um TODO-Attribute zu erkennen
        kommentare.append(determine_kommentar(row, values))

        # Fortschrittsanzeige nur im Terminal; in eine Log-Datei würde jede Zeile ein Balken
        if show_progress:
            print_progressbar(idx, total, prefix=f"Übersetze {data_source}: ")

    for attr, values in translated.items():
        result_gdf[attr] = pd.Series(values, index=result_gdf.index, dtype=object)
    result_gdf["breite"] = pd.to_numeric(result_gdf["breite"], errors="coerce").astype(float)
    # Länge in Metern, auf 10 cm gerundet (eine Nachkommastelle)
    result_gdf["Länge"] = result_gdf.geometry.length.round(1).astype(float)
    result_gdf["Kommentar"] = pd.Series(kommentare, index=result_gdf.index, dtype=object)
    
    # Logge Statistiken über nicht-gefundene Zuordnungen
    for attr, count in not_found_counts.items():
        if count > 0:
            percentage = (count / total) * 100
            logging.warning(f"{count} von {total} Features ({percentage:.1f}%) haben keine Zuordnung für '{attr}'")
    
    # Prüfe und logge die Längenberechnung
    if 'Länge' in result_gdf.columns:
        total_length = result_gdf['Länge'].sum()
        avg_length = result_gdf['Länge'].mean()
        logging.info(f"Längenstatistiken für {data_source}: Gesamtlänge={total_length:.0f}m, Durchschnitt={avg_length:.0f}m")
    
    # Höchstgeschwindigkeit der Fahrbahn (surface/smoothness bleiben als Rohwerte stehen)
    result_gdf = add_maxspeed_attributes(result_gdf, data_source, parent_roads)
    
    # Füge tilda_ Prefix zu ursprünglichen Attributen hinzu
    result_gdf = assign_prefix_and_remove_unnecessary_attrs(result_gdf)
    
    logging.info(f"✔ Übersetzung für {data_source} abgeschlossen")
    
    return result_gdf


# ============================================================ Routing-Netz ==

def join_source_attributes(routing: gpd.GeoDataFrame, raw_dir: Path, max_missing_share: float) -> tuple[gpd.GeoDataFrame, dict]:
    """Hängt an jede Routing-Kante die Attribute ihres Quellobjekts an.

    Routing-Attribute behalten das Präfix `routing_`. Fehlt das Quellobjekt, werden
    gleichnamige Routing-Attribute als Ersatz übernommen.
    """
    routing = routing.rename(columns={c: f"routing_{c}" for c in routing.columns if c != "geometry"})
    parts, stats = [], {}
    for source_table, (filename, _) in SOURCES.items():
        src = pyogrio.read_dataframe(raw_dir / filename, read_geometry=False)
        if src["id"].duplicated().any():
            raise ValueError(f"{filename}: `id` ist nicht eindeutig")
        sub = routing[routing["routing_source_table"] == source_table]
        joined = sub.merge(src, how="left", left_on="routing_source_id", right_on="id", indicator=True)
        missing = joined["_merge"] == "left_only"
        length = joined["routing_length"].astype(float)
        stats[source_table] = {
            "kanten": int(len(joined)),
            "ohne_quellobjekt": int(missing.sum()),
            "ohne_quellobjekt_km": round(float(length[missing].sum()) / 1000, 1),
            "beispiele": joined.loc[missing, "routing_source_id"].head(5).tolist(),
        }
        share = missing.mean() if len(joined) else 0.0
        if share > max_missing_share:
            raise ValueError(
                f"{source_table}: {share:.1%} der Kanten ohne Quellobjekt in {filename}. "
                "Stammen Routing- und Quelldaten aus demselben Verarbeitungslauf?"
            )
        if missing.any():
            logging.warning(f"{source_table}: {missing.sum()} Kanten ohne Quellobjekt, nutze Routing-Attribute als Ersatz")
            joined.loc[missing, "id"] = joined.loc[missing, "routing_source_id"]
            for col in src.columns:
                if f"routing_{col}" in joined.columns:
                    joined.loc[missing, col] = joined.loc[missing, f"routing_{col}"]
        # Wege/Straßen ohne `oneway`-Tag: Das Routing-`oneway` sagt, ob gegen die Linie gefahren werden darf.
        joined["oneway"] = joined["oneway"].fillna(joined["routing_oneway"]) if "oneway" in joined else joined["routing_oneway"]
        parts.append(joined.drop(columns="_merge"))
    out = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), geometry="geometry", crs=routing.crs)
    return out, stats


def split_at_shared_vertices(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Teilt jeden Weg an Stützpunkten, die Knoten sind (Endpunkt oder von mehreren Wegen genutzt)."""
    keyed = [[tuple(p) for p in np.round(np.asarray(g.coords), COORD_DECIMALS)] for g in gdf.geometry]
    usage: dict[tuple, int] = {}
    for coords in keyed:
        for p in set(coords):
            usage[p] = usage.get(p, 0) + 1
        for p in (coords[0], coords[-1]):
            usage[p] = usage.get(p, 0) + 1  # Endpunkte sind immer Knoten
    node_id: dict[tuple, int] = {}

    def node(p: tuple) -> int:
        return node_id.setdefault(p, len(node_id))

    rows, geoms = [], []
    for i, (coords, geom) in enumerate(zip(keyed, gdf.geometry)):
        raw = np.asarray(geom.coords)
        start, seg = 0, 0
        for j in range(1, len(coords)):
            if j == len(coords) - 1 or usage[coords[j]] > 1:
                if coords[start] != coords[j] or j - start > 1:
                    rows.append((i, seg, node(coords[start]), node(coords[j])))
                    geoms.append(LineString(raw[start : j + 1]))
                    seg += 1
                start = j
    idx, seg_idx, from_node, to_node = map(np.asarray, zip(*rows))
    out = gdf.iloc[idx].reset_index(drop=True)
    out["seg_idx"], out["from_node"], out["to_node"] = seg_idx, from_node, to_node
    return gpd.GeoDataFrame(out, geometry=geoms, crs=gdf.crs)


# Was ein Verbindungsstück von seiner Quelle übernimmt. Eigen bleiben ID, Fahrtrichtung (`verkehrsri`, das Matching
# nutzt sie), `fuehr` und `pflicht` je Richtung (`*_forward`/`*_backward` leer: der Wert gilt in beiden Richtungen, denn
# die Linie der Quelle kann andersherum laufen), Nutzungsbeschränkung (gilt je Weg), Tempo, Kommentar und `tilda_category` (zeigt, dass es ein Link ist).
LINK_INHERITED_ATTRIBUTES = [
    "fuehr", "pflicht", "breite", "ofm", "farbe", "protek", "trennstreifen",
    "tilda_traffic_sign", "tilda_traffic_sign_forward", "tilda_traffic_sign_backward",
    "tilda_width_source", "tilda_surface", "tilda_smoothness", "tilda_smoothness_source",
]
# Führungen abseits der Fahrbahn: die Quelle eines Verbindungsstücks
LINK_SOURCE_FUEHR = {
    "Radweg",
    "Gemeinsamer Geh- und Radweg mit Z240",
    "Gehweg mit Zusatzzeichen \"Radverkehr frei\" (Z239 mit Z1022-10)",
    "Fußgängerzone \"Radverkehr frei\" (Z242 mit Z1022-10)",
}


def link_source_rank(fuehr: str, data_source: str, tilda_id: str, tilda_category: str = "") -> int:
    """Rang eines anschließenden Wegs als Quelle eines Verbindungsstücks, kleiner ist besser: Radweg, Geh- und Radweg
    (auch ohne Schild) oder freigegebener Gehweg; Weg mit unklarer Führung; Sonstiger Weg; Kreuzungsweg;
    Radinfrastruktur auf der Fahrbahn (TILDA-ID `…/cycleway/…`, Fahrradstraße, Streifen); Fahrbahn."""
    if data_source == "streets":
        return 5
    if "/cycleway/" in tilda_id:
        return 4
    shared_without_sign = fuehr.startswith("Sonstige Wege") and tilda_category.startswith("footAndCyclewayShared")
    if fuehr in LINK_SOURCE_FUEHR or shared_without_sign:
        return 0
    if fuehr.startswith("[TODO]"):
        return 1
    if fuehr.startswith("Sonstige Wege"):
        return 2
    if fuehr == "Kreuzungsweg":
        return 3
    return 4


def inherit_link_attributes(parts: dict[str, gpd.GeoDataFrame]) -> dict[str, gpd.GeoDataFrame]:
    """Verbindungsstücke (`cyclewayLink`) übernehmen LINK_INHERITED_ATTRIBUTES von dem Weg, von dem sie kommen.

    Ein Verbindungsstück ist keine eigene Radinfrastruktur. Es endet meist auf der Fahrbahn, deshalb zählt das andere
    Ende: unter den Wegen, die an einem Knoten anschließen, gewinnt der beste nach link_source_rank, bei gleichem Rang
    der längste. Aneinanderhängende Verbindungsstücke zählen als eines. Ohne Anschluss bleibt „[TODO] Führung fehlt“.

    Args:
        parts: übersetzte Kanten je data_source ("bikelanes", "streets", "paths") mit from_node und to_node
    """
    bikelanes = parts["bikelanes"]
    is_link = (bikelanes["tilda_category"] == LINK_CATEGORY).to_numpy()
    if not is_link.any():
        return parts

    links = nx.Graph()
    links.add_edges_from(bikelanes.loc[is_link, ["from_node", "to_node"]].itertuples(index=False))
    group_of = {node: group for group, nodes in enumerate(nx.connected_components(links)) for node in nodes}

    # Beste Quelle je Gruppe: (Rang, -Länge, TILDA-ID) und wo sie steht
    best: dict[int, tuple] = {}
    for data_source, part in parts.items():
        touches = part["from_node"].isin(group_of) | part["to_node"].isin(group_of)
        if data_source == "bikelanes":
            touches &= ~is_link
        for position in np.flatnonzero(touches.to_numpy()):
            row = part.iloc[position]
            tilda_id = str(row["tilda_id"])
            rank = link_source_rank(str(row["fuehr"]), data_source, tilda_id, str(row["tilda_category"]))
            key = (rank, -row["Länge"], tilda_id)
            for node in (row["from_node"], row["to_node"]):
                group = group_of.get(node)
                if group is not None and (group not in best or key < best[group][0]):
                    best[group] = (key, data_source, position)

    bikelanes = bikelanes.copy()
    columns = [c for c in LINK_INHERITED_ATTRIBUTES if c in bikelanes.columns]
    values = {c: bikelanes[c].tolist() for c in columns}
    inherited = 0
    for position in np.flatnonzero(is_link):
        source = best.get(group_of[bikelanes["from_node"].iat[position]])
        if source is None:
            continue
        inherited += 1
        row = parts[source[1]].iloc[source[2]]
        for c in columns:
            values[c][position] = row.get(c)
    for c in columns:
        dtype = bikelanes[c].dtype if c == "breite" else object
        bikelanes[c] = pd.Series(values[c], index=bikelanes.index, dtype=dtype)
    logging.info(f"Verbindungsstücke: {inherited} von {int(is_link.sum())} Kanten übernehmen die Werte ihrer Quelle")
    return {**parts, "bikelanes": bikelanes}


def main_component(segments: gpd.GeoDataFrame) -> np.ndarray:
    """Maske der Kanten in der größten zusammenhängenden Komponente (nach Länge)."""
    graph = nx.Graph()
    graph.add_edges_from(zip(segments["from_node"], segments["to_node"]))
    comp_of = {n: c for c, nodes in enumerate(nx.connected_components(graph)) for n in nodes}
    comp = segments["from_node"].map(comp_of)
    largest = segments["_len_m"].groupby(comp).sum().idxmax()
    return (comp == largest).to_numpy()


def main():
    parser = argparse.ArgumentParser(description="Bereitet den TILDA-Routing-Datensatz für das Map-Matching vor")
    parser.add_argument("--routing", default="data/TILDA Routing Berlin.gpkg")
    parser.add_argument("--raw-dir", default="data-raw-tilda", help="Exporte bikelanes/roads/roadsPathClasses")
    parser.add_argument("--output-dir", help="Standard: output/TILDA-routing-ren")
    parser.add_argument("--max-missing-share", type=float, default=0.01, help="max. Anteil Kanten ohne Quellobjekt je Tabelle")
    parser.add_argument("--min-bikelane-share", type=float, default=0.95, help="min. Anteil Radinfrastruktur (km) im Hauptnetz")
    parser.add_argument("--alle-komponenten", action="store_true",
                        help="alle zusammenhängenden Teile behalten, nicht nur den größten (für Eingänge, die schon auf "
                             "einen schmalen Korridor um das Netz zugeschnitten sind und dadurch zerfallen)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    out_dir = Path(args.output_dir or TILDA_ROUTING_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    routing = gpd.read_file(args.routing)
    logging.info(f"Routing: {len(routing)} Kanten aus {args.routing}")
    joined, join_stats = join_source_attributes(routing, Path(args.raw_dir), args.max_missing_share)

    segments = split_at_shared_vertices(joined)
    segments["_len_m"] = segments.to_crs(DEFAULT_CRS).length
    logging.info(f"Topologie: {len(joined)} Wege -> {len(segments)} Kanten zwischen Knoten")

    in_main = np.ones(len(segments), dtype=bool) if args.alle_komponenten else main_component(segments)
    km = segments.groupby(["routing_source_table", in_main])["_len_m"].sum() / 1000
    topo_stats = {
        st: {"hauptnetz_km": round(float(km.get((st, True), 0)), 1), "ausserhalb_km": round(float(km.get((st, False), 0)), 1)}
        for st in SOURCES
    }
    bike = topo_stats["bikelanes"]
    bike_share = bike["hauptnetz_km"] / max(bike["hauptnetz_km"] + bike["ausserhalb_km"], 1e-9)
    logging.info(f"Hauptnetz: {json.dumps(topo_stats)}; Radinfrastruktur im Hauptnetz: {bike_share:.1%}")
    outside = segments.loc[~in_main, ["routing_id", "routing_source_table", "category", "road", "seg_idx", "_len_m", "geometry"]]
    if len(outside):
        outside.to_file(out_dir / "ausserhalb_hauptnetz.fgb", driver="FlatGeobuf")
    if bike_share < args.min_bikelane_share:
        raise SystemExit(f"Nur {bike_share:.1%} der Radinfrastruktur im Hauptnetz (min. {args.min_bikelane_share:.0%}). Abbruch.")

    segments = segments[in_main].to_crs(DEFAULT_CRS)
    segments = segments.drop(columns="_len_m")
    parent_roads = read_parent_conditionals(Path(args.raw_dir), segments.crs)
    parts = {}
    for source_table, (_, data_source) in SOURCES.items():
        part = segments[segments["routing_source_table"] == source_table].reset_index(drop=True)
        translated = translate_tilda_attributes(part, data_source, parent_roads)
        # Präfix-Doppelung aus der Übersetzung rückgängig machen (routing_* -> tilda_routing_*)
        translated = translated.rename(columns=lambda c: c.removeprefix("tilda_") if c.startswith("tilda_routing_") else c)
        translated = translated.rename(columns={"tilda_seg_idx": "seg_idx", "tilda_from_node": "from_node", "tilda_to_node": "to_node"})
        parts[data_source] = translated

    for data_source, translated in inherit_link_attributes(parts).items():
        path = out_dir / f"TILDA Routing {data_source.title()} Translated.fgb"
        path.unlink(missing_ok=True)
        translated.to_file(path, driver="FlatGeobuf")
        logging.info(f"✔ {path} ({len(translated)} Kanten)")

    report = {"join": join_stats, "topologie": topo_stats, "radinfrastruktur_im_hauptnetz": round(bike_share, 4)}
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
