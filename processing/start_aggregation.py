#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
start_aggregation.py
--------------------------------------------------------------------
Aggregiert mehrere Attributausprägungen innerhalb einer Kante auf eine finale Kante.
Erkennt signifikante Änderungen und führt regelbasierte Aggregation durch.

WICHTIG: Berücksichtigt die Linienrichtung (Attribut 'ri'). Kanten werden nur aggregiert,
wenn sie dieselbe element_nr UND dieselbe Richtung haben. Pro Straße entstehen normalerweise
zwei aggregierte Kanten (eine pro Fahrtrichtung), auch bei Einbahnstraßen.

Signifikante Änderungen:
- Jede Änderung der Benutzungspflicht und Nutzungsbeschränkung aufgrund baulicher Mängel
- Änderung der Ausprägung von Attributen auf mindestens 50m Länge: 
  Art der RVA, Breite (>30cm), Oberflächenmaterial, Protektion, Sicherheitstrennstreifen
  Diese Erkennung schreibt nur Log-Meldungen, in eine eigene Datei im Ordner logs/ der Ausgabe
  (logs/<Ausgabe>_signifikante_aenderungen.log). „Auf mindestens 50 m“ heißt wie bei der Aggregation: alle Abschnitte
  mit dem Wert zusammen (Regel 2).

Aggregationsregeln (Schema infravelo):
- Regel 1: Kreuzungswege (`fuehr` „Kreuzungsweg …“, aus OSM und an Knotenpunkten konvertiert) zählen bei keinem
  Attribut, außer die Kante besteht nur aus ihnen (segments_without_crossings); bei `fuehr` aggregate_fuehr_by_longest_section.
  Ausnahme `breite`: Eine Kante nur aus Kreuzungswegen hat keine Breite (Kommentar „Breite nicht ermittelbar“); nur ein
  einzelnes Segment „Kreuzungsweg (Konvertiert)“ behält seine.
- Radfahrstreifen in Mittellage (`tilda_category` cyclewayOnHighwayBetweenLanes, helpers/breite.py) zählen nicht für
  `breite` und `breite_fuehr`: eine fehlende Breite ist keine Lücke, eine vorhandene zählt nicht. Hat kein anderes Segment
  eine Breite, bleibt das Feld leer. Vorläufig. Alle anderen Attribute zählen.
- Regel 2: Ein Wert zählt nur, wenn alle Abschnitte mit diesem Wert zusammen mindestens 50 m (MIN_SIGNIFICANT_LENGTH)
  lang sind; erreicht keiner die Grenze, zählt der mit dem größten Längenanteil (worst_over_min_length).
- Längster Abschnitt: Bezirk (alle Segmente), Art der Radverkehrsführung, Benutzungspflicht,
  Oberflächenmaterial, farbliche Beschichtung, Art der Protektion
- Schlechteste Ausprägung nach Regel 2: Breite (kleinste), Sicherheitstrennstreifen, Tempo (höchstes)
- Schlechteste Ausprägung ohne Mindestlänge: Nutzungsbeschränkung (physische Sperre > Schadensschild > keine),
  weil dort jede Änderung signifikant ist
- Verkehrsrichtung: längster Wert unter den Segmenten mit der Führungsform der Kante
- `zustand_nach_osm_geschaetzt`: „ja“, wenn der gewählte Wert von `zustand_nach_osm` nicht in OSM selbst getaggt ist
  (smoothness_estimated); die Herkunft zählt nur bei den Segmenten mit dem gewählten Wert.
- Spalten `*_fuehr` (`breite_fuehr`, `trennstreifen_fuehr`, `ofm_fuehr`, `zustand_nach_osm_fuehr`,
  `tempolimit_nach_osm_fuehr`, mit infraVelo abgestimmt): dieselbe Regel wie bei der Spalte ohne Endung, aber nur
  über die Segmente ohne Kreuzungswege mit der Führungsform der Kante. Die Spalten ohne Endung bleiben unverändert.

INPUT:
- output/snapping_converted_bikelanes.fgb (konvertierte Radverkehrsanlagen mit element_nr und ri)
- data/Berlin Bezirke.gpkg (Berliner Bezirksgrenzen für Bezirkszuweisung), data/Berlin Bezirke Zusatzflächen.gpkg
  (Kanten außerhalb der Bezirksgrenzen, Bezirksnummer_hinweis; data/build_district_extensions.py)

OUTPUT:
- output/aggregated_rvn_final.gpkg (finale aggregierte Netzwerkdaten als GeoPackage, ein Layer
  `aggregated_rvn_final` mit beiden Richtungen, `ri` 0 = Hinrichtung, 1 = Gegenrichtung, wie Datensatz B)
- Datenstandardnummern `fuehr_nr` und `ofm_nr` (Text, Leistungsbeschreibung Attribut 13 und 18): in C nicht aus B
  übernommen, sondern am Ende (derive_datenstandard_numbers, helpers/datenstandard.py) aus dem aggregierten `fuehr`,
  `verkehrsri` und `ofm` neu abgeleitet, nach der NULL-Setzung bei „Keine Radinfrastruktur vorhanden“. Nur Schema infravelo.
- output/logs/aggregated_rvn_final_signifikante_aenderungen.log (eine Zeile je Kante mit signifikanten Änderungen)

SCHEMA (--schema, Standard auto):
- infravelo: Attribute und Regeln oben (Berlin). auto wählt es, wenn die Eingabe `fuehr` hat.
- tilda: Attribute mit Namen und Werten wie in TILDA (`category` aus dem Routing, `width`, `surface`, …, ohne Präfix), für Netze
  außerhalb Berlins. Das Map-Matching schreibt sie mit `assemble.schema = "tilda"` in der Rust-Konfiguration
  (map-matching/config/default.toml, [schemas.tilda]). Regeln: TILDA_* unten; ohne Infravelo-Nachbearbeitung
  und ohne Log der signifikanten Änderungen.
"""
import argparse, sys
from pathlib import Path
import os, logging
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.ops import linemerge
from shapely.geometry import LineString, MultiLineString
from helpers.progressbar import print_progressbar
from helpers.district_assignment import assign_district_with_note
from helpers.globals import DEFAULT_CRS
from helpers import netzattribut
from helpers import datenstandard
# Rule for a missing width, shared with the validation and the MAID width list
from helpers.breite import (
    MIN_SIGNIFICANT_LENGTH, MISSING_WIDTH, is_between_lanes, is_kreuzungsweg, needs_width, piece_needs_width,
)
from helpers.tilda_link_generator import generate_aggregation_tilda_link, generate_tilda_mapillary_link


# -------------------------------------------------------------- Konstanten --
# MIN_SIGNIFICANT_LENGTH (50 m, Regel 2) und MISSING_WIDTH („[TODO] Breite fehlt“, Hilfsspalte MISSING_WIDTH_COLUMN)
# kommen aus helpers/breite.py, ebenso is_between_lanes, is_kreuzungsweg, needs_width und piece_needs_width

# Minimale Breitenänderung für Signifikanz (in Metern)
MIN_SIGNIFICANT_WIDTH_CHANGE = 0.3

# Attribute die bei "Keine Radinfrastruktur vorhanden" auf NULL gesetzt werden
# (Segment-Attribute ohne 'ri' und 'fuehr')
NULL_ATTRIBUTES_KEINE_RADINFRA = [
    'ofm', 'protek', 'pflicht', 'breite', 'farbe', 
    'verkehrsri', 'trennstreifen', 'nutz_beschr', 'Kommentar',
    'breite_fuehr', 'trennstreifen_fuehr', 'ofm_fuehr',
]

# Attribute mit einer weiteren Spalte <attr>_fuehr: dieselbe Regel wie bei <attr>, aber nur über die Segmente ohne
# Kreuzungswege mit der Führungsform der Kante (Vorschlag 1). Ohne _anteile.
FUEHR_ATTRIBUTES = ["breite", "trennstreifen", "ofm", "zustand_nach_osm", "tempolimit_nach_osm"]
FUEHR_SUFFIX = "_fuehr"

# Attribute, die der längste Abschnitt bestimmt (ohne `fuehr` mit eigener Regel und `ofm`, siehe evaluation_values)
LONGEST_SECTION_ATTRIBUTES = [
    "bezirk", "pflicht", "farbe", "protek"
]


# Attribute mit einer weiteren Spalte <attr>_anteile: Aufteilung der Kante auf die Ausprägungen (siehe add_shares).
# Die Spalten ändern keinen Wert.
SHARE_ATTRIBUTES = [
    "fuehr", "verkehrsri", "pflicht", "breite", "ofm", "farbe", "protek", "trennstreifen", "nutz_beschr",
    "zustand_nach_osm", "tempolimit_nach_osm",
]
SHARE_SUFFIX = "_anteile"
# Attribute, bei denen Kreuzungswege nicht zählen, außer die Kante besteht nur aus Kreuzungswegen: alle außer `fuehr`
WITHOUT_CROSSINGS_ATTRIBUTES = [a for a in SHARE_ATTRIBUTES if a != "fuehr"]
# Name für Kreuzungswege (aus OSM und an Knotenpunkten konvertiert) in <attr>_anteile
CROSSING_LABEL = "Kreuzungsbereich"
BETWEEN_LANES_LABEL = "Radfahrstreifen in Mittellage"

# Netzattribute (helpers/netzattribut.py: radverkehrsnetz, routen_fernradweg, hauptverkehrsstrasse, kante_quelle, netz_aenderung), je
# Segment aus dem Netz durchgereicht. element_nr ist je Netzkante eindeutig (Netzvertrag), eine Kante hat also je
# Attribut genau einen Wert. Als Absicherung bekäme eine Kante mit verschiedenen Werten je Attribut den Wert mit dem
# größten Längenanteil, dazu <attr>_anteile, außer bei anteile=False (aggregate_netzattribute, beide Schemas). Die
# Regel ist vorläufig.
# Spaltenpaare der Netzattribute in der Reihenfolge der Leistungsbeschreibung, für beide Spaltenreihenfolgen
NETZATTRIBUT_COLUMNS = netzattribut.spalten_c(SHARE_SUFFIX)

# Hierarchie für Nutzungsbeschränkungen (schlechteste zuerst)
NUTZ_BESCHR_HIERARCHY = [
    "Physische Sperre",
    "Radverkehr nicht erlaubt",
    "Schadensschild/StVO Zusatzeichen (Straßenschäden, Gehwegschäden, Radwegschäden)",
    "keine"
]

# Hierarchie für Sicherheitstrennstreifen (schlechteste zuerst) 
TRENNSTREIFEN_HIERARCHY = [
    "nein",  # Worst case
    "ja",    # Best case
    "entfällt"
]

# Reihenfolge der Fahrqualität (beste zuerst) für `zustand_nach_osm` (Attribut 23 „Zustand nach OSM“, im
# Matching `tilda_smoothness`, umbenannt in start_bikelane_conversion.py) und `smoothness` (Schema tilda): die
# Werte von TILDA (topic-docs, `smoothness`);
# TILDA fasst horrible, very_horrible und impassable zu very_bad zusammen
SMOOTHNESS_ORDER = [
    "excellent", "good", "intermediate", "bad", "very_bad"
]

# Tempo aus dem Matching je Fahrtrichtung (map-matching/src/pipeline.rs, travel_maxspeed), Spalte in B -> Spalte in C.
# Die Spalten aus B stehen nicht in C. `tempolimit_nach_osm` (in B schon so benannt) ist das höchste Tempo der Woche.
MAXSPEED_COLUMNS_C = {
    "tilda_maxspeed_day": "tempolimit_tagsueber_nach_osm",   # Tempo werktags tagsüber
    "tilda_maxspeed_timed": "tempolimit_zeitweise_nach_osm",  # zweites Tempo zu einer Zeit, z. B. `30 (night)`
}
# Kategorien des zweiten Tempos nach dem Teil der Woche, in dem es gilt (bei gleichem Tempo zählt der größere)
TIMED_CATEGORY_ORDER = ["day", "weekend", "night", "night_and_weekend"]

# Herkunft von `tilda_smoothness_source` (TILDA, `smoothness_source`), bei der die Fahrqualität in OSM selbst steht;
# alle anderen Herkünfte (`surface_to_smoothness`, `parent_highway_tag`, …) sind aus Oberfläche oder Straße abgeleitet
TAGGED_SMOOTHNESS_SOURCES = ("tag", "tag_normalized")
# Spalte in C: „ja“, wenn der Wert von `zustand_nach_osm` geschätzt ist (siehe smoothness_estimated)
SMOOTHNESS_ESTIMATED_COLUMN = "zustand_nach_osm_geschaetzt"

# Hilfsspalten, die vor der Aggregation einmal berechnet und danach gelöscht werden (siehe add_helper_columns)
LENGTH_COLUMN = "_laenge_segment"
CROSSING_COLUMN = "_ist_kreuzungsweg"
WIDTH_COLUMN = "_breite_zahl"  # `breite` als Zahl, NaN ohne Zahl und bei Radfahrstreifen in Mittellage
BETWEEN_LANES_COLUMN = "_mittellage"  # Radfahrstreifen in Mittellage, die Breite zählt nicht
MISSING_WIDTH_COLUMN = "_breite_fehlt"  # Segment, das eine Breite braucht (piece_needs_width), ohne Breite
# Tempo-Spalten als Zahl (ganze km/h, NaN ohne Zahl oder über 200): Spalte in B -> Hilfsspalte
SPEED_COLUMNS = {
    "tempolimit_nach_osm": "_tempo_zahl",
    "tilda_maxspeed_day": "_tempo_tagsueber_zahl",
}
HELPER_COLUMNS = [LENGTH_COLUMN, CROSSING_COLUMN, WIDTH_COLUMN, BETWEEN_LANES_COLUMN, MISSING_WIDTH_COLUMN,
                  *SPEED_COLUMNS.values()]

# ---- Schema tilda: Attribute wie in TILDA (routing, bikelanes, roads, roadsPathClasses) --
SCHEMAS = ("infravelo", "tilda")
# `category` ist die Kategorie des TILDA-Routings (`routing_category`), das Gegenstück zu `fuehr`: jede Kante hat
# eine (Radwege ihre `category` aus bikelanes, Straßen `mixedTrafficMotor`, Wege `mixedTrafficFoot`). Regel wie
# bei `fuehr` (aggregate_fuehr_by_longest_section): längster Abschnitt, `crossing` zählt nur, wenn es nichts
# anderes gibt; dazu zählen Stücke ohne Weg mit, wie „Keine Radinfrastruktur vorhanden“ (aggregate_category).
# Längster Abschnitt über alle Segmente, jedes Attribut für sich (wie im Schema infravelo)
TILDA_LONGEST_SECTION_ATTRIBUTES = [
    "road", "oneway", "traffic_sign", "surface", "surface_color", "separation_left", "separation_right",
]
# Alle Attribute mit Regel, in der Reihenfolge der Ausgabe, ohne Präfix wie in TILDA. Das Matching liefert sie
# als TILDA_SOURCE_COLUMNS. Die übrigen `tilda_*` (z. B. `tilda_id`, `tilda_width_source`) werden mit `;`
# gesammelt und behalten den Präfix.
TILDA_ATTRIBUTES = ["category"] + TILDA_LONGEST_SECTION_ATTRIBUTES + ["width", "smoothness", "maxspeed"]
TILDA_SOURCE_COLUMNS = {a: "routing_category" if a == "category" else f"tilda_{a}" for a in TILDA_ATTRIBUTES}
# Ohne Kreuzungen, außer die Kante besteht nur aus Kreuzungen: `width` kleinster Wert, `smoothness` längster
# Abschnitt (longest_smoothness), `maxspeed` höchster Wert (highest_maxspeed)
TILDA_WITHOUT_CROSSINGS_ATTRIBUTES = ["width", "smoothness", "maxspeed"]
TILDA_SHARE_ATTRIBUTES = TILDA_ATTRIBUTES
# Kreuzungen in TILDA wie „Kreuzungsweg“ in Berlin: `category` crossing
TILDA_CROSSING_CATEGORY = "crossing"
# Felder mit `;`-Listen von TILDA-IDs, die beim Sammeln je Kante in einzelne IDs zerlegt werden
SPLIT_ID_ATTRIBUTES = ("tilda_ids", "tilda_id")
TILDA_COLUMN_ORDER = [
    "afid", "element_nr", "beginnt_bei_vp", "endet_bei_vp", "Länge", "ri", "Bezirksnummer", "Bezirksnummer_hinweis",
    "strassenname",
] + NETZATTRIBUT_COLUMNS
TILDA_COLUMN_ORDER += [c for attr in TILDA_ATTRIBUTES for c in (attr, attr + SHARE_SUFFIX)]

# Logger für signifikante Änderungen: schreibt in eine eigene Datei im Ordner logs/ der Ausgabe, nicht ins Terminal
CHANGES_LOGGER = logging.getLogger("signifikante_aenderungen")
# Nur open_changes_log schaltet ihn ein; ohne eigenes Level erbte er INFO vom Root-Logger, sobald ein Skript
# logging.basicConfig aufruft (im gemeinsamen Testlauf), und aggregate_edge_group suchte dann Änderungen
CHANGES_LOGGER.setLevel(logging.WARNING)
CHANGES_LOG_SUFFIX = "_signifikante_aenderungen.log"

# Spalten, die nach der Aggregation gelöscht werden sollen
COLUMNS_TO_DROP = [
    "okstra_id", "existenz", "elem_nr", "gisid", "gueltig_von", 
    "dnez__sdatenid", "str_bez", "Index", "strassenklasse", "sfid", "fid"
]

# Spaltenreihenfolge für finale Ausgabe (ohne geometry)
AGGREGATED_COLUMN_ORDER = [
    "afid",                   # 1. Aggregation FID
    "element_nr",             # 2. element_nr
    "beginnt_bei_vp",         # 3. beginnt_bei_vp
    "endet_bei_vp",           # 4. endet_bei_vp
    "Länge",                  # 5. Länge in Metern, auf 10 cm gerundet (eine Nachkommastelle)
    "ri",                     # 6. ri
    "verkehrsri",             # 7. verkehrsri
    "Bezirksnummer",          # 8. Bezirksnummer
    "Bezirksnummer_hinweis",  # 8a. "außerhalb der Bezirksgrenze (…)" when part of the edge lies outside Berlin
    "strassenname",           # 9. Straßenname
    *NETZATTRIBUT_COLUMNS,    # 9a. Netzattribute, die meisten mit _anteile (helpers/netzattribut.py)
    "fuehr",                  # 10. fuehr
    "pflicht",                # 11. pflicht
    "breite",                 # 12. breite
    "ofm",                    # 13. ofm
    "farbe",                  # 14. farbliche beschichtung
    "protek",                 # 15. protek
    "trennstreifen",          # 16. trennstreifen
    "nutz_beschr",            # 17. nutzungsbeschränkung
    "zustand_nach_osm",       # 17a. Zustand nach OSM (Leistungsbeschreibung Nr. 23)
    SMOOTHNESS_ESTIMATED_COLUMN,  # 17a1. „ja“, wenn dieser Wert geschätzt ist (nicht in OSM selbst getaggt)
    "tempolimit_nach_osm",    # 17b. Tempolimit nach OSM (höchstes Tempo der Woche)
    "tempolimit_tagsueber_nach_osm",  # 17c. Tempo werktags tagsüber
    "tempolimit_zeitweise_nach_osm",  # 17d. zweites Tempo zu einer Zeit mit Kategorie, z. B. „30 (night)“
    *[attr + FUEHR_SUFFIX for attr in FUEHR_ATTRIBUTES],  # 17e–17i. Werte nur über die Führungsform der Kante
    "Kommentar",              # 18. Kommentar
]


AGGREGATED_COLUMN_ORDER = [
    c for col in AGGREGATED_COLUMN_ORDER
    for c in ([col, col + SHARE_SUFFIX] if col in SHARE_ATTRIBUTES else [col])
]
# Datenstandardnummern (Text) hinter dem Attribut und seinen _anteile; nur Schema infravelo
for _attr, _nr in (("fuehr", datenstandard.FUEHR_NR_SPALTE), ("ofm", datenstandard.OFM_NR_SPALTE)):
    AGGREGATED_COLUMN_ORDER.insert(AGGREGATED_COLUMN_ORDER.index(_attr + SHARE_SUFFIX) + 1, _nr)


# --------------------------------------------------------- Hilfsfunktionen --
class EdgeGroup:
    """
    Segmente einer Kante als Zeilenpositionen in Spalten-Arrays des ganzen Netzes (numpy), statt als eigenes
    (Geo)DataFrame je Kante: pandas kostet bei rund 30 000 kleinen Gruppen fast die ganze Laufzeit (Spaltenzugriff,
    Filter, iloc), die Regeln selbst kaum. `group[spalte]` gibt die Werte der Segmente als numpy-Array in
    Zeilenreihenfolge, `group[bool_maske]` die Teilgruppe.
    """
    __slots__ = ("_arrays", "positions", "columns")

    def __init__(self, arrays, positions, columns):
        self._arrays = arrays
        self.positions = positions
        self.columns = columns

    @classmethod
    def from_frame(cls, df):
        arrays = {c: df[c].to_numpy() for c in df.columns}
        return cls(arrays, np.arange(len(df)), list(df.columns))

    def __len__(self):
        return len(self.positions)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._arrays[key][self.positions]
        return EdgeGroup(self._arrays, self.positions[key], self.columns)

    @property
    def geometry(self):
        return self["geometry"]


def as_edge_group(group):
    """EdgeGroup aus einem (Geo)DataFrame, eine EdgeGroup bleibt, wie sie ist."""
    return group if isinstance(group, EdgeGroup) else EdgeGroup.from_frame(group)


def notna_values(values):
    """Werte ohne fehlende (wie Series.dropna().tolist())."""
    return values[~pd.isna(values)].tolist()


def unique_notna(values):
    """Einzigartige Werte ohne fehlende in Reihenfolge des Auftretens (wie Series.dropna().unique())."""
    return list(dict.fromkeys(values[~pd.isna(values)].tolist()))


def numeric_notna(values):
    """Numerische Werte ohne fehlende (wie pd.to_numeric(Series, errors='coerce').dropna())."""
    numbers = pd.to_numeric(values, errors='coerce')
    return numbers[~pd.isna(numbers)]


def lines_from_geom(g):
    """
    Gibt alle Linien einer Geometrie als Liste von LineStrings zurück.
    Falls MultiLineString, werden alle Teile einzeln zurückgegeben.
    Falls LineString, wird eine Liste mit diesem einen Element zurückgegeben.
    """
    if isinstance(g, LineString):
        return [g]
    if isinstance(g, MultiLineString):
        return list(g.geoms)
    raise TypeError(f"Geometry {g.geom_type} nicht unterstützt")


def rounded_length(geometry):
    """
    Länge in Metern auf 10 cm gerundet (Attribut `Länge`, laut Leistungsbeschreibung), als float.
    """
    return round(float(geometry.length), 1)


def add_helper_columns(gdf, schema="infravelo"):
    """
    Berechnet Länge und Kreuzungsweg-Kennung je Segment einmal für das ganze Netz (Spalten LENGTH_COLUMN und
    CROSSING_COLUMN), statt sie je Kante und Attribut neu zu berechnen. Im Schema infravelo dazu Breite und Tempo
    als Zahl (WIDTH_COLUMN, SPEED_COLUMNS) und die Kennung „Breite fehlt“ (MISSING_WIDTH_COLUMN). Die Spalten werden
    nach der Aggregation wieder entfernt (HELPER_COLUMNS). Mit `breite` und `fuehr` ist `tilda_category` Pflicht
    (Radfahrstreifen in Mittellage, BETWEEN_LANES_COLUMN); fehlt sie, bricht der Schritt ab. Im Schema tilda ist ein
    Kreuzungsweg `category` crossing.
    """
    gdf = gdf.copy()
    gdf[LENGTH_COLUMN] = gdf.geometry.length
    if schema == "tilda":
        if "category" in gdf.columns:
            gdf[CROSSING_COLUMN] = (gdf["category"] == TILDA_CROSSING_CATEGORY).fillna(False).astype(bool)
        else:
            gdf[CROSSING_COLUMN] = False
    else:
        has_fuehr = 'fuehr' in gdf.columns
        if has_fuehr:
            gdf[CROSSING_COLUMN] = gdf['fuehr'].map(is_kreuzungsweg).astype(bool)
        if 'breite' in gdf.columns:
            gdf[WIDTH_COLUMN] = pd.to_numeric(gdf['breite'], errors='coerce').astype(float)
            if has_fuehr:
                if 'tilda_category' not in gdf.columns:
                    raise KeyError("Spalte 'tilda_category' fehlt: ohne sie sind Radfahrstreifen in Mittellage nicht "
                                   "erkennbar, deren Breite nicht zählt (helpers/breite.py)")
                gdf[BETWEEN_LANES_COLUMN] = is_between_lanes(gdf['tilda_category'])
                gdf[WIDTH_COLUMN] = gdf[WIDTH_COLUMN].mask(gdf[BETWEEN_LANES_COLUMN])
                gdf[MISSING_WIDTH_COLUMN] = (piece_needs_width(gdf['fuehr'], gdf['tilda_category'])
                                             & gdf[WIDTH_COLUMN].isna())
            else:
                gdf[MISSING_WIDTH_COLUMN] = False
        for source, column in SPEED_COLUMNS.items():
            if source in gdf.columns:
                speed = pd.to_numeric(gdf[source], errors='coerce').astype(float)
                gdf[column] = np.trunc(speed.where(speed <= 200))
    return gdf


def segment_lengths(segments_group):
    """Längen der Segmente (aus LENGTH_COLUMN, falls vorhanden) als numpy-Array in Zeilenreihenfolge."""
    if LENGTH_COLUMN in segments_group.columns:
        return segments_group[LENGTH_COLUMN]
    return np.array([geom.length for geom in segments_group.geometry], dtype=float)


def crossing_mask(segments_group):
    """Boolesches Array: Segment ist ein Kreuzungsweg (aus CROSSING_COLUMN, falls vorhanden)."""
    if CROSSING_COLUMN in segments_group.columns:
        return segments_group[CROSSING_COLUMN].astype(bool)
    if 'fuehr' not in segments_group.columns:
        return np.zeros(len(segments_group), dtype=bool)
    return np.array([is_kreuzungsweg(v) for v in segments_group['fuehr']], dtype=bool)


def format_values(values):
    """Werte für Log-Meldungen als einzeilige, kommagetrennte Liste."""
    return ", ".join(str(v) for v in values)


def find_worst_nutz_beschr(values):
    """
    Findet die schlechteste Nutzungsbeschränkung basierend auf der Hierarchie.
    """
    values = [v for v in values if pd.notna(v) and v is not None]
    if not values:
        return "keine"
    
    # Ein Wert kann mehrere Beschränkungen nebeneinander tragen ("…; Radverkehr nicht erlaubt (…)"):
    # der erste Wert, der die schlechteste Beschränkung enthält, gewinnt, mit allen seinen Teilen.
    for worst_option in NUTZ_BESCHR_HIERARCHY:
        for v in sorted(values, key=lambda x: (-str(x).count(";"), str(x))):
            if worst_option in str(v):
                return v
    
    # Fallback: Ersten verfügbaren Wert verwenden
    return values[0]


def find_worst_trennstreifen(values):
    """
    Findet die schlechteste Trennstreifen-Ausprägung basierend auf der Hierarchie.
    Regel: "nein" vor "ja" vor "entfällt"
    """
    values = [v for v in values if pd.notna(v) and v is not None]
    if not values:
        return "entfällt"
    
    for worst_option in TRENNSTREIFEN_HIERARCHY:
        if worst_option in values:
            return worst_option
    
    # Fallback: Ersten verfügbaren Wert verwenden
    return values[0]


def detect_significant_changes(segments_group):
    """
    Erkennt signifikante Änderungen innerhalb einer Kantengruppe.
    Gibt eine Liste von Änderungen zurück für Logging/Debugging.
    Bei Art der RVA, Breite, Oberflächenmaterial, Protektion und Trennstreifen zählt ein Wert, wenn alle
    Abschnitte mit diesem Wert zusammen mindestens MIN_SIGNIFICANT_LENGTH lang sind (Regel 2, wie bei der Aggregation).
    """
    changes = []
    
    # Prüfe Änderungen bei Benutzungspflicht
    pflicht_values = unique_notna(segments_group['pflicht'])
    if len(pflicht_values) > 1:
        changes.append(f"Benutzungspflicht-Änderung: {format_values(pflicht_values)}")

    # Prüfe Änderungen bei Nutzungsbeschränkung
    nutz_values = unique_notna(segments_group['nutz_beschr'])
    if len(nutz_values) > 1:
        changes.append(f"Nutzungsbeschränkung-Änderung: {format_values(nutz_values)}")

    def long_values(attribute):
        """Werte des Attributs mit zusammen mindestens MIN_SIGNIFICANT_LENGTH."""
        lengths = lengths_by_value(segments_group, attribute)
        return [value for value, length in lengths.items() if length >= MIN_SIGNIFICANT_LENGTH]

    # Art der Radverkehrsführung
    fuehr_values = long_values('fuehr')
    if len(fuehr_values) > 1:
        changes.append(f"RVA-Änderung auf mindestens {MIN_SIGNIFICANT_LENGTH:.0f} m: {format_values(fuehr_values)}")

    # Breite (Änderung >30cm)
    breite_values = long_values(WIDTH_COLUMN)
    if len(breite_values) > 1:
        breite_range = max(breite_values) - min(breite_values)
        if breite_range > MIN_SIGNIFICANT_WIDTH_CHANGE:
            changes.append(f"Breiten-Änderung >{MIN_SIGNIFICANT_WIDTH_CHANGE}m auf mindestens "
                           f"{MIN_SIGNIFICANT_LENGTH:.0f} m: {breite_range:.2f}m")

    # Oberflächenmaterial
    ofm_values = long_values('ofm')
    if len(ofm_values) > 1:
        changes.append(f"Oberflächenmaterial-Änderung: {format_values(ofm_values)}")

    # Protektion
    protek_values = long_values('protek')
    if len(protek_values) > 1:
        changes.append(f"Protektion-Änderung: {format_values(protek_values)}")

    # Sicherheitstrennstreifen
    trenn_values = long_values('trennstreifen')
    if len(trenn_values) > 1:
        changes.append(f"Trennstreifen-Änderung: {format_values(trenn_values)}")
    
    return changes


def aggregate_by_longest_section(segments_group, attribute):
    """
    Aggregiert ein Attribut basierend auf dem längsten Abschnitt.
    """
    if attribute not in segments_group.columns:
        return None
    
    # Gruppiere Segmente nach Attributwert und summiere Längen (in Zeilenreihenfolge, wie bisher)
    value_lengths = {}
    for value, length in zip(segments_group[attribute], segment_lengths(segments_group)):
        if pd.notna(value):
            if value not in value_lengths:
                value_lengths[value] = 0
            value_lengths[value] += length
    
    if not value_lengths:
        return None
    
    # Finde den Wert mit der längsten Gesamtlänge
    longest_value = max(value_lengths, key=value_lengths.get)
    return longest_value


def aggregate_fuehr_by_longest_section(segments_group):
    """
    Aggregiert das 'fuehr'-Attribut (Führungsform) basierend auf dem längsten Abschnitt.
    Spezielle Logik: "Kreuzungsweg" wird ausgeschlossen und nur gewählt, wenn keine
    andere Führungsform vorhanden ist.
    
    Args:
        segments_group: DataFrame-Gruppe mit Segmenten einer Kante
        
    Returns:
        String mit der dominanten Führungsform (exkl. Kreuzungsweg wenn möglich)
    """
    if 'fuehr' not in segments_group.columns:
        return None
    
    # Gruppiere Segmente nach Führungsform und summiere Längen (in Zeilenreihenfolge, wie bisher)
    value_lengths = {}
    for value, length in zip(segments_group['fuehr'], segment_lengths(segments_group)):
        if pd.notna(value):
            if value not in value_lengths:
                value_lengths[value] = 0
            value_lengths[value] += length
    
    if not value_lengths:
        return None
    
    # Entferne alle Kreuzungsweg-Varianten aus der Auswahl (falls andere Werte existieren)
    filtered_lengths = {k: v for k, v in value_lengths.items() if not is_kreuzungsweg(k)}
    
    # Falls nach Filterung noch Werte vorhanden sind, wähle längsten
    if filtered_lengths:
        longest_value = max(filtered_lengths, key=filtered_lengths.get)
        
        # Logging, wenn Kreuzungsweg ignoriert wurde
        kreuzungsweg_variants = {k: v for k, v in value_lengths.items() if is_kreuzungsweg(k)}
        if kreuzungsweg_variants:
            kreuzungsweg_total_length = sum(kreuzungsweg_variants.values())
            total_length = sum(value_lengths.values())
            logging.debug(
                f"Kreuzungsweg-Varianten ({kreuzungsweg_total_length:.1f}m) ignoriert, "
                f"gewählt: {longest_value} ({filtered_lengths[longest_value]:.1f}m) "
                f"von insgesamt {total_length:.1f}m"
            )
        
        return longest_value
    
    # Fallback: Wenn nur Kreuzungsweg-Varianten vorhanden sind, verwende die längste
    kreuzungsweg_variants = {k: v for k, v in value_lengths.items() if is_kreuzungsweg(k)}
    if kreuzungsweg_variants:
        longest_kreuzungsweg = max(kreuzungsweg_variants, key=kreuzungsweg_variants.get)
        logging.debug(f"Nur Kreuzungsweg-Varianten vorhanden - verwende: {longest_kreuzungsweg}")
        return longest_kreuzungsweg
    
    # Sollte nie erreicht werden, aber sicherheitshalber
    return None


def append_comment(existing_comment, new_comment):
    """
    Ergänzt einen bestehenden Kommentar um einen neuen Text.
    Fügt "; " als Trennzeichen ein, wenn bereits ein Kommentar existiert.
    
    Args:
        existing_comment: Bestehender Kommentar (kann None oder leer sein)
        new_comment: Neuer Kommentar-Text zum Anhängen
        
    Returns:
        Kombinierter Kommentar-String
    """
    if existing_comment and pd.notna(existing_comment) and str(existing_comment).strip():
        return f"{existing_comment}; {new_comment}"
    return new_comment


def segments_without_crossings(segments_group):
    """Segmente ohne Kreuzungswege; alle Segmente, wenn die Kante nur aus Kreuzungswegen besteht oder `fuehr`
    fehlt."""
    if 'fuehr' not in segments_group.columns:
        return segments_group
    non_crossings = segments_group[~crossing_mask(segments_group)]
    return non_crossings if len(non_crossings) > 0 else segments_group


def lengths_by_value(segments_group, attribute, convert=None):
    """Länge der Segmente je Wert von `attribute` (ohne leere Werte); convert wandelt den Wert vorher um
    (None = Wert zählt nicht)."""
    lengths = {}
    for value, length in zip(segments_group[attribute], segment_lengths(segments_group)):
        if convert is not None and pd.notna(value):
            value = convert(value)
        if value is None or pd.isna(value):
            continue
        lengths[value] = lengths.get(value, 0.0) + float(length)
    return lengths


def longest_value(segments_group, attribute):
    """Wert mit der größten Länge über die Segmente, None ohne Werte."""
    if attribute not in segments_group.columns:
        return None
    lengths = lengths_by_value(segments_group, attribute)
    return max(lengths, key=lengths.get) if lengths else None


def worst_over_min_length(segments_group, attribute, worst, convert=None):
    """
    Schlechtester Wert (worst: Liste → Wert) unter den Werten, die auf der Kante zusammen mindestens
    MIN_SIGNIFICANT_LENGTH lang sind; Segmente mit demselben Wert zählen zusammen, auch wenn sie nicht aneinander
    liegen. Erreicht kein Wert die Grenze, zählt der Wert mit der größten Länge, bei gleicher Länge der schlechtere.
    Ohne Werte None.
    """
    if attribute not in segments_group.columns:
        return None
    lengths = lengths_by_value(segments_group, attribute, convert)
    if not lengths:
        return None
    long_enough = [value for value, length in lengths.items() if length >= MIN_SIGNIFICANT_LENGTH]
    if not long_enough:
        # Bei gleicher Länge der schlechtere Wert
        longest = max(lengths.values())
        return worst([value for value, length in lengths.items() if length == longest])
    return worst(long_enough)


def _speed(text):
    """Tempo aus einem Text (z. B. das Tempo in `30 (night)`) als ganze km/h; None, wenn es keine Zahl ist. Werte
    über 200 sind Tippfehler in OSM und zählen nicht (wie highest_maxspeed und SPEED_COLUMNS)."""
    try:
        number = float(text)
    except ValueError:
        return None
    return None if number != number or number > 200 else int(number)


def _timed_speed(value):
    """`tilda_maxspeed_timed` wie `30 (night)` als Text; None, wenn es nicht so aussieht, die Kategorie unbekannt ist
    oder das Tempo über 200 liegt. `none (night)` heißt kein Tempolimit."""
    text = str(value).strip()
    speed, _, rest = text.partition(" (")
    category = rest.removesuffix(")")
    if category not in TIMED_CATEGORY_ORDER or not rest.endswith(")"):
        return None
    return text if speed == "none" or _speed(speed) is not None else None


def _timed_rank(value):
    """Sortierschlüssel für `_timed_speed`-Werte: höheres Tempo (kein Tempolimit am höchsten), dann der größere
    Teil der Woche."""
    speed, _, rest = value.partition(" (")
    return (float("inf") if speed == "none" else _speed(speed), TIMED_CATEGORY_ORDER.index(rest.removesuffix(")")))


def timed_maxspeed(segments_group, column="tilda_maxspeed_timed"):
    """
    Zweites Tempo zu einer Zeit (`tilda_maxspeed_timed`, z. B. `50 (night_and_weekend)`) für die Kante: unter den
    Werten mit zusammen mindestens 50 m das höchste Tempo (bei gleichem Tempo der größere Teil der Woche). Erreicht
    kein Wert die Grenze, zählt der längste, aber nur, wenn er länger ist als die Segmente ohne zweites Tempo.
    """
    if column not in segments_group.columns:
        return None
    lengths = lengths_by_value(segments_group, column, _timed_speed)
    if not lengths:
        return None
    long_enough = [value for value, length in lengths.items() if length >= MIN_SIGNIFICANT_LENGTH]
    if long_enough:
        return max(long_enough, key=_timed_rank)
    longest = max(lengths, key=lambda value: (lengths[value], _timed_rank(value)))
    without = float(np.sum(segment_lengths(segments_group))) - sum(lengths.values())
    return longest if lengths[longest] > without else None


def worst_nutz_beschr(segments_group):
    """Schlechteste Nutzungsbeschränkung der Segmente ohne Mindestlänge (jede Änderung ist signifikant), None ohne
    Werte."""
    values = notna_values(segments_group['nutz_beschr'])
    return find_worst_nutz_beschr(values) if values else None


def evaluation_values(segments_group, edge_fuehr=None):
    """
    Werte der Attribute, die Datensatz C auch als `<attr>_fuehr` führt, für die Segmente der Gruppe (Regeln 1 und 2
    wirkt, wer die Gruppe wählt: segments_without_crossings, bei `_fuehr` zusätzlich die Führungsform der Kante):
    - `breite`: kleinste Breite nach Regel 2; fehlt die Breite auf zusammen mindestens MIN_SIGNIFICANT_LENGTH bei
      Segmenten, die eine Breite haben sollten (MISSING_WIDTH_COLUMN), steht MISSING_WIDTH. Hat kein Segment eine
      Breite, steht MISSING_WIDTH auch, wenn sie kürzer fehlt, sofern die Führungsform der Kante (`edge_fuehr`, ohne
      Angabe die der Segmente) eine Breite braucht (needs_width); sonst None. None auch bei einer Gruppe nur aus
      Kreuzungswegen (Kreuzungswege haben keine ermittelbare Breite)
    - `trennstreifen`: schlechtester Wert nach Regel 2, ohne Wert „entfällt“
    - `ofm`, `zustand_nach_osm`: längster Abschnitt (bei `zustand_nach_osm` die schlechtere Fahrqualität bei gleicher
      Länge)
    - `tempolimit_nach_osm`: höchstes Tempo nach Regel 2
    Nur für Spalten, die in der Gruppe vorkommen.
    """
    columns = segments_group.columns
    values = {}
    if 'breite' in columns:
        missing = float(np.sum(segment_lengths(segments_group)[segments_group[MISSING_WIDTH_COLUMN].astype(bool)]))
        if bool(np.all(crossing_mask(segments_group))):
            values['breite'] = None
        elif missing >= MIN_SIGNIFICANT_LENGTH:
            # Fehlt die Breite auf zusammen mindestens 50 m, könnte dort die kleinste Breite liegen
            values['breite'] = MISSING_WIDTH
        else:
            width = worst_over_min_length(segments_group, WIDTH_COLUMN, min)
            if width is not None:
                values['breite'] = float(width)
            else:
                # Keine Breite gefunden: fehlt sie auf einem Segment, das eine haben sollte, ist sie nachzutragen,
                # außer die Kante ist Mischverkehr oder ohne Radinfrastruktur (dort gilt nur die 50-m-Regel oben)
                edge_needs_width = edge_fuehr is None or needs_width(edge_fuehr)
                values['breite'] = MISSING_WIDTH if missing > 0 and edge_needs_width else None
    if 'trennstreifen' in columns:
        trennstreifen = worst_over_min_length(segments_group, 'trennstreifen', find_worst_trennstreifen)
        # Ohne Wert „entfällt“ wie find_worst_trennstreifen
        values['trennstreifen'] = trennstreifen if trennstreifen is not None else find_worst_trennstreifen([])
    if 'ofm' in columns:
        values['ofm'] = aggregate_by_longest_section(segments_group, 'ofm')
    if 'zustand_nach_osm' in columns:
        values['zustand_nach_osm'] = longest_smoothness(segments_group)
    if 'tempolimit_nach_osm' in columns:
        speed = worst_over_min_length(segments_group, SPEED_COLUMNS['tempolimit_nach_osm'], max)
        values['tempolimit_nach_osm'] = None if speed is None else int(speed)
    return values


def fuehr_values(without_crossings, fuehr, plain_values=None):
    """
    Spalten `<attr>_fuehr` (FUEHR_ATTRIBUTES): dieselbe Regel wie bei der Spalte ohne Endung (evaluation_values), aber
    nur über die Segmente mit der Führungsform der Kante, ohne Kreuzungswege wie segments_without_crossings. Bei einer
    Kante nur aus Kreuzungswegen gilt dasselbe wie bei der Spalte ohne Endung: `breite_fuehr` bleibt leer.
    `plain_values` sind die schon berechneten Werte evaluation_values(without_crossings); haben alle Segmente die
    Führungsform der Kante, sind es dieselben.
    """
    same = without_crossings[np.array([value == fuehr for value in without_crossings['fuehr']], dtype=bool)]
    values = dict.fromkeys(attr + FUEHR_SUFFIX for attr in FUEHR_ATTRIBUTES)
    if len(same) == 0:
        return values
    evaluated = plain_values if plain_values is not None and len(same) == len(without_crossings) \
        else evaluation_values(same)
    values.update({attr + FUEHR_SUFFIX: value for attr, value in evaluated.items()})
    return values


def aggregate_tilda_attributes(segments_group, attribute):
    """
    Aggregiert TILDA-Attribute durch Kombination aller einzigartigen Werte mit Semikolon.
    Wird für alle Attribute verwendet, die mit 'tilda_' beginnen.
    
    Args:
        segments_group: DataFrame-Gruppe mit Segmenten einer Kante
        attribute: Name des TILDA-Attributs
        
    Returns:
        String mit allen einzigartigen Werten getrennt durch Semikolon, oder None
    """
    if attribute not in segments_group.columns:
        return None
    
    # Einzigartige nicht-leere Werte als Text; leere Strings sowie 'nan'/'none' (in jeder Schreibweise) zählen nicht.
    # Einfaches Python statt pandas-Operationen je Spalte: die Gruppen sind klein, pandas kostet hier nur Overhead.
    # `tilda_ids` eines Stücks ist schon eine `;`-Liste aus dem Matching: in Teile zerlegt, damit jeder Weg nur einmal
    # vorkommt. Andere Werte bleiben ganz, bei `tilda_traffic_sign` gehört das `;` zum OSM-Wert.
    unique_values = set()
    for value in segments_group[attribute]:
        if pd.isna(value):
            continue
        for text in (str(value).split(';') if attribute in SPLIT_ID_ATTRIBUTES else [str(value)]):
            text = text.strip()
            if text != '' and text.lower() not in ('nan', 'none'):
                unique_values.add(text)

    # Sortiert mit Semikolon kombinieren
    return ';'.join(sorted(unique_values)) if unique_values else None


def longest_smoothness(segments_group, column='zustand_nach_osm'):
    """
    Fahrqualität (`zustand_nach_osm`) mit dem größten Längenanteil an der Kante, wie die Bewertung des
    Radvorrangnetzes (infravelo-radnetz-bewertung, Annahme A17). Bei gleicher Länge zählt die schlechtere nach
    SMOOTHNESS_ORDER. Unbekannte Werte werden ignoriert.
    """
    if column not in segments_group.columns:
        return None
    rank = {value: index for index, value in enumerate(SMOOTHNESS_ORDER)}
    lengths = {}
    for value, length in zip(segments_group[column], segment_lengths(segments_group)):
        if value in rank:
            lengths[value] = lengths.get(value, 0) + length
    if not lengths:
        return None
    return max(lengths, key=lambda value: (lengths[value], rank[value]))


def smoothness_estimated(segments_group, column='zustand_nach_osm', source_column='tilda_smoothness_source'):
    """
    Ob der Wert von `zustand_nach_osm`, den longest_smoothness für die Kante wählt, geschätzt ist: „ja“, wenn er nicht
    in OSM selbst getaggt ist, sondern aus Oberfläche oder Straße abgeleitet (Herkunft nicht in
    TAGGED_SMOOTHNESS_SOURCES), sonst „nein“. Die Herkunft zählt nur bei den Segmenten mit dem gewählten Wert: Ein
    Segment mit anderem Wert ändert die Antwort nicht, auch wenn es getaggt ist. Hat der gewählte Wert Segmente beider
    Herkünfte, entscheidet der größere Längenanteil; bei Gleichstand gilt er als getaggt. Ohne Wert oder ohne Spalte
    mit der Herkunft None.
    """
    if column not in segments_group.columns or source_column not in segments_group.columns:
        return None
    winner = longest_smoothness(segments_group, column)
    if winner is None:
        return None
    lengths = segment_lengths(segments_group)
    chosen = np.array([value == winner for value in segments_group[column]], dtype=bool)
    tagged = np.array([isinstance(source, str) and source in TAGGED_SMOOTHNESS_SOURCES
                       for source in segments_group[source_column]], dtype=bool)
    tagged_length = float(np.sum(lengths[chosen & tagged]))
    return 'nein' if 2 * tagged_length >= float(np.sum(lengths[chosen])) else 'ja'


def highest_maxspeed(segments_group, column='tempolimit_nach_osm'):
    """Höchste numerische `tempolimit_nach_osm` der Segmente einer Kante (km/h), sonst None.
    Werte über 200 sind Tippfehler in OSM (z. B. eine Telefonnummer im Tag) und zählen nicht."""
    if column not in segments_group.columns:
        return None
    speeds = numeric_notna(segments_group[column])
    speeds = speeds[speeds <= 200]
    return int(speeds.max()) if len(speeds) > 0 else None

def _share_label(attr, value):
    if pd.isna(value):
        return "ohne Wert"
    if attr in ("breite", "width"):
        number = pd.to_numeric(value, errors="coerce")
        if pd.notna(number):
            return f"{float(number):.2f} m".replace(".", ",")
    if attr in ("tempolimit_nach_osm", "maxspeed"):
        return f"{value} km/h"
    if attr == "fuehr" and is_kreuzungsweg(value):
        return CROSSING_LABEL
    return str(value)


# Ausprägungen unter diesem Anteil an der Länge fallen aus <attr>_anteile weg (bei Kanten bis rund 1,5 km
# unter 15 m), außer es ist der Wert der Kante. Die Liste summiert dann nicht immer auf 100 %.
MIN_SHARE = 0.01


def _share_percent(share):
    # Ab 1 %; nur der Wert der Kante kann darunter liegen und zählt dann als 1 %
    return f"{max(1, round(share * 100))} %"


def add_shares(aggregated, edge_group, share_attributes=SHARE_ATTRIBUTES,
               without_crossings_attributes=WITHOUT_CROSSINGS_ATTRIBUTES, context_column="fuehr",
               context_crossing_label=CROSSING_LABEL, no_context_attributes=("fuehr",)):
    """
    Ergänzt je Attribut aus SHARE_ATTRIBUTES `<attr>_anteile`: je Ausprägung der Anteil an der Länge der Segmente,
    in Klammern die Führungsformen bzw. „nicht gewertet, da Kreuzungsbereich“ bei Kreuzungswegen, wo sie nicht zählen
    (WITHOUT_CROSSINGS_ATTRIBUTES), und bei `breite` „nicht gewertet, da Radfahrstreifen in Mittellage“ (auch ohne Wert).
    Der Wert der Kante steht vorne, danach die übrigen Ausprägungen nach Anteil; Ausprägungen unter MIN_SHARE (1 %)
    entfallen, außer dem Wert der Kante. Z. B. für `breite`:
    „86 % 1,50 m (Radweg); 8 % 0,90 m (Radweg); 6 % 2,00 m (nicht gewertet, da Kreuzungsbereich)“.
    Die Parameter gelten für das Schema tilda (`category` statt `fuehr`, Kreuzungen mit ihrem
    TILDA-Wert bei context_crossing_label=None); die Standardwerte sind das Schema infravelo.
    """
    lengths = segment_lengths(edge_group).tolist()
    total = sum(lengths)
    has_fuehr = context_column in edge_group.columns
    segment_is_crossing = (crossing_mask(edge_group) if has_fuehr
                           else np.zeros(len(edge_group), dtype=bool)).tolist()
    no_crossing = [False] * len(edge_group)
    segment_between_lanes = (edge_group[BETWEEN_LANES_COLUMN].astype(bool).tolist()
                             if BETWEEN_LANES_COLUMN in edge_group.columns else no_crossing)
    context_values = edge_group[context_column] if has_fuehr else [None] * len(edge_group)
    for attr in share_attributes:
        if attr not in edge_group.columns:
            continue
        if total <= 0:
            aggregated[attr + SHARE_SUFFIX] = None
            continue
        chosen = aggregated.get(attr)
        # Wie segments_without_crossings: Werte von Kreuzungswegen zählen nicht, außer es gibt nur Kreuzungswege
        # (dann bleibt die Breite leer, bei einem einzelnen konvertierten Segment bleibt sie stehen)
        crossing = segment_is_crossing if attr in without_crossings_attributes else no_crossing
        if all(crossing):
            crossing = no_crossing
        between_lanes = segment_between_lanes if attr == "breite" else no_crossing
        entries = {}
        for length, value, fuehr, fuehr_is_crossing, is_crossing, is_between in zip(
            lengths, edge_group[attr], context_values, segment_is_crossing, crossing, between_lanes,
        ):
            # Grund, aus dem der Wert nicht zählt, sonst None. Ohne Wert steht nur die Mittellage da: Dort ist die
            # fehlende Breite keine Lücke.
            excluded = None
            if is_crossing:
                excluded = CROSSING_LABEL if pd.notna(value) else None
            elif is_between:
                excluded = BETWEEN_LANES_LABEL
            entry = entries.setdefault((_share_label(attr, value), excluded), {"length": 0.0, "fuehr": []})
            entry["length"] += length
            fuehr_label = context_crossing_label if fuehr_is_crossing and context_crossing_label else fuehr
            if attr not in no_context_attributes and pd.notna(fuehr) and fuehr_label not in entry["fuehr"]:
                entry["fuehr"] = sorted(entry["fuehr"] + [fuehr_label])
        parts = []
        chosen_label = _share_label(attr, chosen) if pd.notna(chosen) else None
        for (label, excluded), entry in sorted(
            entries.items(), key=lambda item: (item[0] != (chosen_label, None), -item[1]["length"])
        ):
            if entry["length"] / total < MIN_SHARE and (label, excluded) != (chosen_label, None):
                continue
            details = [" / ".join(entry["fuehr"])] if entry["fuehr"] and not excluded else []
            if excluded:
                details.append(f"nicht gewertet, da {excluded}")
            text = f"{_share_percent(entry['length'] / total)} {label}"
            parts.append(f"{text} ({', '.join(details)})" if details else text)
        aggregated[attr + SHARE_SUFFIX] = "; ".join(parts)
    return aggregated


def aggregate_netzattribute(aggregated, edge_group):
    """
    Netzattribute der Kante (helpers/netzattribut.py): je Attribut der Wert mit dem größten Längenanteil, dazu
    <attr>_anteile (z. B. „100 % Radvorrangnetz“; nicht bei anteile=False). Mehrere Werte je Kante gibt es nur, wenn eine
    element_nr doch mehrere Netzkanten umfasste (der Netzvertrag verhindert das; dann z. B. „70 % Radergänzungsnetz;
    30 % Radvorrangnetz“). Fehlt die Spalte
    (älteres Matching), bleibt das Attribut weg; ist sie überall leer (hauptverkehrsstrasse beim RVN 2025), bleiben
    beide Spalten leer.
    """
    for netzattr in netzattribut.alle():
        attr = netzattr.name
        if attr not in edge_group.columns:
            continue
        if not any(pd.notna(v) and v != "" for v in edge_group[attr]):
            aggregated[attr] = None
            if netzattr.anteile:
                aggregated[attr + SHARE_SUFFIX] = None
            continue
        aggregated[attr] = aggregate_by_longest_section(edge_group, attr)
        if not netzattr.anteile:
            werte = {v for v in edge_group[attr] if pd.notna(v) and v != ""}
            if len(werte) > 1:
                logging.warning(f"{attr}: Kante {aggregated.get('element_nr')} hat mehrere Werte {sorted(werte)}, "
                                f"ohne {attr}{SHARE_SUFFIX} gilt nur {aggregated[attr]}")
            continue
        aggregated = add_shares(aggregated, edge_group, share_attributes=[attr], without_crossings_attributes=(),
                                no_context_attributes=(attr,))
    return aggregated


def first_row(edge_group):
    """
    Erste Zeile einer Kante als dict (Spalte → Wert, Werte unverändert wie in edge_group.iloc[0]).
    Ein dict statt einer Series, weil die Aggregation viele neue Felder ergänzt und jedes neue Feld eine Series
    kopiert.
    """
    first = edge_group.positions[0]
    return {c: edge_group._arrays[c][first] for c in edge_group.columns}


def aggregate_edge_group(edge_group):
    """
    Aggregiert alle Segmente einer Kante (gleiche element_nr und ri) zu einer finalen Kante.
    Wendet die definierten Aggregationsregeln an, auch bei einem einzelnen Segment, damit alle Kanten gleich
    behandelt werden. Gibt die Kante als dict zurück (Spalte → Wert).
    edge_group: EdgeGroup oder (Geo)DataFrame; fehlen die Hilfsspalten (Aufruf ohne process), werden sie hier berechnet.
    """
    if isinstance(edge_group, pd.DataFrame) and LENGTH_COLUMN not in edge_group.columns:
        edge_group = add_helper_columns(edge_group, "infravelo")
    edge_group = as_edge_group(edge_group)

    # Basis-Informationen der Kante übernehmen (erste Zeile)
    aggregated = first_row(edge_group)

    if len(edge_group) > 1:
        # Extrahiere alle LineString-Komponenten und führe die Geometrie zusammen
        all_lines = []
        for geom in edge_group.geometry:
            all_lines.extend(lines_from_geom(geom))
        aggregated['geometry'] = linemerge(all_lines)

        # Signifikante Änderungen erkennen
        # Nur ins Log der signifikanten Änderungen (Datei), nicht ins Terminal
        if CHANGES_LOGGER.isEnabledFor(logging.INFO):
            changes = detect_significant_changes(edge_group)
            if changes:
                element_nr = aggregated.get('element_nr', 'unknown')
                ri = aggregated.get('ri', 'unknown')
                CHANGES_LOGGER.info(f"Kante {element_nr} (Richtung: {ri}): {'; '.join(changes)}")

        # TILDA-Attribute durch Semikolon-Kombination aggregieren (dynamisch erkannt)
        tilda_attributes = [col for col in edge_group.columns
                            if col.startswith('tilda_')]
        for attr in tilda_attributes:
            aggregated[attr] = aggregate_tilda_attributes(edge_group, attr)

    # Ein Wert je Kante und Richtung (auch bei Einzelsegmenten). Regel 1: Kreuzungswege zählen nicht, außer die Kante
    # besteht nur aus ihnen; `fuehr` hat seine eigene Regel mit demselben Ergebnis.
    only_crossings = bool(crossing_mask(edge_group).all())
    counted = segments_without_crossings(edge_group)

    raw_fuehr = aggregated.get('fuehr')
    if 'fuehr' in edge_group.columns:
        aggregated['fuehr'] = aggregate_fuehr_by_longest_section(edge_group)

    # Längster Abschnitt, ohne Kreuzungswege; der Bezirk über alle Segmente
    for attr in LONGEST_SECTION_ATTRIBUTES:
        if attr in edge_group.columns:
            aggregated[attr] = aggregate_by_longest_section(edge_group if attr == 'bezirk' else counted, attr)

    # Breite, Trennstreifen, Oberflächenmaterial, Zustand und Tempo (Regel 2, siehe evaluation_values), dazu die
    # Spalten `<attr>_fuehr`
    raw_breite = aggregated.get('breite')
    evaluated = evaluation_values(counted, aggregated.get('fuehr'))
    aggregated.update(evaluated)
    if 'zustand_nach_osm' in edge_group.columns:
        aggregated[SMOOTHNESS_ESTIMATED_COLUMN] = smoothness_estimated(counted)
    if 'fuehr' in edge_group.columns:
        aggregated.update(fuehr_values(counted, aggregated.get('fuehr'), evaluated))
    if only_crossings and 'breite' in edge_group.columns:
        # Eine Kante nur aus Kreuzungswegen hat keine ermittelbare Breite, der Kommentar sagt es. Ausnahme: ein einzelnes
        # Segment „Kreuzungsweg (Konvertiert)“ behält seine Breite (nicht in Mittellage, dort zählt sie nie).
        if len(edge_group) == 1 and raw_fuehr != 'Kreuzungsweg':
            aggregated['breite'] = None if bool(edge_group[BETWEEN_LANES_COLUMN].any()) else raw_breite
        else:
            aggregated['Kommentar'] = append_comment(
                aggregated.get('Kommentar', None), "Breite nicht ermittelbar (nur Kreuzungswege vorhanden)")

    # Nutzungsbeschränkung: schlechtester Wert ohne Mindestlänge, ohne Kreuzungswege
    if 'nutz_beschr' in edge_group.columns:
        aggregated['nutz_beschr'] = worst_nutz_beschr(counted)

    if 'tilda_maxspeed_day' in edge_group.columns:
        # Tempo werktags tagsüber: wie `tempolimit_nach_osm`
        speed = worst_over_min_length(counted, SPEED_COLUMNS['tilda_maxspeed_day'], max)
        aggregated[MAXSPEED_COLUMNS_C['tilda_maxspeed_day']] = None if speed is None else int(speed)
    if 'tilda_maxspeed_timed' in edge_group.columns:
        aggregated[MAXSPEED_COLUMNS_C['tilda_maxspeed_timed']] = timed_maxspeed(counted)
    for column in MAXSPEED_COLUMNS_C:
        aggregated.pop(column, None)
    if 'verkehrsri' in edge_group.columns and 'fuehr' in edge_group.columns:
        # Längster Wert unter den Segmenten mit der Führungsform der Kante; ohne Wert dort der längste Wert unter den
        # Segmenten, die zählen (Regel 1)
        fuehr = aggregated.get('fuehr')
        same_fuehr = counted[np.array([value == fuehr for value in counted['fuehr']], dtype=bool)]
        verkehrsri = longest_value(same_fuehr, 'verkehrsri')
        aggregated['verkehrsri'] = verkehrsri if verkehrsri is not None else longest_value(counted, 'verkehrsri')

    aggregated = add_shares(aggregated, edge_group)
    aggregated = aggregate_netzattribute(aggregated, edge_group)

    # Berechne die Länge für ALLE Kanten (Einzelsegmente und aggregierte Kanten)
    aggregated['Länge'] = rounded_length(aggregated['geometry'])
    
    # Regeneriere tilda_link für die aggregierte Geometrie
    # (tilda_link sollte auf den Mittelpunkt der aggregierten Geometrie zeigen)
    if 'tilda_id' in aggregated and aggregated['tilda_id']:
        tilda_id_value = str(aggregated['tilda_id'])
        # Nur generieren wenn tilda_id vorhanden und nicht leer/None
        if tilda_id_value and tilda_id_value.lower() not in ['none', 'nan', '']:
            aggregated['tilda_link'] = generate_aggregation_tilda_link(tilda_id_value, aggregated['geometry'])
    
    # Generiere tilda_link_mapillary basierend auf verfügbaren Mapillary-Attributen
    aggregated['tilda_link_mapillary'] = generate_tilda_mapillary_link(aggregated, aggregated['geometry'])
    
    return aggregated


def aggregate_category(segments_group):
    """
    `category` im Schema tilda, wie `fuehr` (aggregate_fuehr_by_longest_section): der Wert mit der größten Länge,
    `crossing` nur, wenn es nichts anderes gibt. Stücke ohne Weg zählen als eigener Wert, wie „Keine
    Radinfrastruktur vorhanden“ in Berlin; überwiegen sie, bleibt `category` leer. Bei gleicher Länge gewinnt der
    Wert, der zuerst vorkommt.
    """
    if "category" not in segments_group.columns:
        return None
    crossing = crossing_mask(segments_group)
    pool = segments_group[~crossing] if (~crossing).any() else segments_group
    lengths = {}
    for value, length in zip(pool["category"], segment_lengths(pool)):
        key = value if pd.notna(value) else None
        lengths[key] = lengths.get(key, 0.0) + length
    return max(lengths, key=lengths.get) if lengths else None


def smallest_width(segments_group, column):
    """Kleinster numerischer Wert der Spalte (m), sonst None."""
    if column not in segments_group.columns:
        return None
    widths = numeric_notna(segments_group[column])
    return float(widths.min()) if len(widths) > 0 else None


def aggregate_edge_group_tilda(edge_group):
    """
    Aggregiert alle Segmente einer Kante (gleiche element_nr und ri) im Schema tilda (Regeln: TILDA_* oben).
    Gibt die Kante als dict zurück (Spalte → Wert). Fehlen die Hilfsspalten (Aufruf ohne process), werden sie
    hier berechnet.
    """
    if CROSSING_COLUMN not in edge_group.columns:
        edge_group = add_helper_columns(edge_group, "tilda")
    edge_group = as_edge_group(edge_group)
    aggregated = first_row(edge_group)
    aggregated['category'] = aggregate_category(edge_group)
    if len(edge_group) > 1:
        all_lines = []
        for geom in edge_group.geometry:
            all_lines.extend(lines_from_geom(geom))
        aggregated['geometry'] = linemerge(all_lines)
        for attr in TILDA_LONGEST_SECTION_ATTRIBUTES:
            aggregated[attr] = aggregate_by_longest_section(edge_group, attr)
        for attr in [col for col in edge_group.columns if col.startswith('tilda_')]:
            aggregated[attr] = aggregate_tilda_attributes(edge_group, attr)

    # Ein Wert je Kante und Richtung (auch bei Einzelsegmenten), ohne Kreuzungen, außer es gibt nur Kreuzungen
    non_crossings = edge_group[~crossing_mask(edge_group)]
    without_crossings = non_crossings if len(non_crossings) > 0 else edge_group
    aggregated['width'] = smallest_width(without_crossings, 'width')
    aggregated['smoothness'] = longest_smoothness(without_crossings, 'smoothness')
    aggregated['maxspeed'] = highest_maxspeed(without_crossings, 'maxspeed')

    aggregated = add_shares(
        aggregated, edge_group, share_attributes=TILDA_SHARE_ATTRIBUTES,
        without_crossings_attributes=TILDA_WITHOUT_CROSSINGS_ATTRIBUTES, context_column="category",
        context_crossing_label=None, no_context_attributes=("category",),
    )
    aggregated = aggregate_netzattribute(aggregated, edge_group)
    aggregated['Länge'] = rounded_length(aggregated['geometry'])
    tilda_id_value = str(aggregated.get('tilda_id') or '')
    if tilda_id_value and tilda_id_value.lower() not in ['none', 'nan']:
        aggregated['tilda_link'] = generate_aggregation_tilda_link(tilda_id_value, aggregated['geometry'])
    aggregated['tilda_link_mapillary'] = generate_tilda_mapillary_link(aggregated, aggregated['geometry'])
    return aggregated


def detect_schema(gdf):
    """
    Schema der Eingabe für --schema auto: tilda, wenn das Matching kein `fuehr`, aber `routing_category`
    geschrieben hat (schema = "tilda" in der Rust-Konfiguration), sonst infravelo.
    """
    return "tilda" if "fuehr" not in gdf.columns and "routing_category" in gdf.columns else "infravelo"


def aggregate_network(gdf, aggregate_edge=aggregate_edge_group):
    """
    Aggregiert das gesamte Netzwerk nach element_nr und Richtung (ri).
    Jede Kombination aus element_nr und ri wird zu einer finalen Kante zusammengeführt.
    Berücksichtigt die Linienrichtung, sodass pro Straße zwei aggregierte Kanten entstehen
    (eine pro Fahrtrichtung), auch bei Einbahnstraßen.
    """
    aggregated_edges = []
    
    # Prüfen, ob Richtungsattribut vorhanden ist
    if 'ri' not in gdf.columns:
        logging.warning("Attribut 'ri' (Richtung) fehlt! Aggregiere nur nach element_nr.")
        # Fallback: Gruppiere nur nach element_nr
        keys = ['element_nr']
    else:
        # Gruppiere nach element_nr UND Richtung (ri)
        keys = ['element_nr', 'ri']

    # Gruppen als Zeilenpositionen (EdgeGroup) in der Reihenfolge von groupby (nach Schlüssel sortiert, Zeilen in
    # Eingabereihenfolge, ohne fehlende Schlüssel), statt je Gruppe ein GeoDataFrame zu bauen
    group_numbers = gdf.groupby(keys).ngroup().to_numpy()
    order = np.argsort(group_numbers, kind='stable')
    order = order[group_numbers[order] >= 0]
    bounds = np.flatnonzero(np.diff(group_numbers[order])) + 1
    arrays = {c: gdf[c].to_numpy() for c in gdf.columns}
    columns = list(gdf.columns)
    grouped = [EdgeGroup(arrays, positions, columns) for positions in np.split(order, bounds) if len(positions)]

    total_groups = len(grouped)
    
    logging.info(f"Aggregiere {len(gdf)} Segmente in {total_groups} Richtungs-Kanten...")

    # Fortschrittsanzeige etwa alle 1 % statt nach jeder Kante (Ausgabe ins Terminal kostet Zeit)
    progress_step = max(1, total_groups // 100)
    debug_enabled = logging.getLogger().isEnabledFor(logging.DEBUG)

    for idx, edge_group in enumerate(grouped, 1):
        # Aggregiere die Segmente der aktuellen Kante mit gleicher Richtung
        aggregated_edge = aggregate_edge(edge_group)
        aggregated_edges.append(aggregated_edge)

        # Erweiterte Logging-Info bei Richtungsgruppierung
        if debug_enabled and 'ri' in gdf.columns:
            first = edge_group.positions[0]
            element_nr, ri = arrays['element_nr'][first], arrays['ri'][first]
            logging.debug(f"Aggregiere element_nr={element_nr}, ri={ri}: {len(edge_group)} Segmente")

        if idx % progress_step == 0 or idx == total_groups:
            print_progressbar(idx, total_groups, prefix="Aggregiere: ")
    
    # Erstelle neues GeoDataFrame aus aggregierten Kanten
    result_gdf = gpd.GeoDataFrame(aggregated_edges, geometry="geometry", crs=gdf.crs)
    
    # Entferne unerwünschte Spalten (Hilfsspalten werden in process entfernt)
    columns_to_drop = [col for col in COLUMNS_TO_DROP if col in result_gdf.columns]
    if columns_to_drop:
        result_gdf = result_gdf.drop(columns=columns_to_drop)
        logging.info(f"Entfernte Spalten: {columns_to_drop}")
    
    # Prüfe und logge die Längenberechnung
    if 'Länge' in result_gdf.columns:
        total_length = result_gdf['Länge'].sum()
        avg_length = result_gdf['Länge'].mean()
        logging.info(f"Längenstatistiken: Gesamtlänge={total_length:.1f}m, Durchschnitt={avg_length:.1f}m")
    
    # Statistiken über Richtungsverteilung
    if 'ri' in result_gdf.columns:
        ri_counts = result_gdf['ri'].value_counts()
        logging.info(f"Richtungsverteilung nach Aggregation: {dict(ri_counts)}")
    
    logging.info(f"Aggregation abgeschlossen: {len(gdf)} Segmente → {len(result_gdf)} Richtungs-Kanten")
    
    return result_gdf


def normalize_radfahrstreifen_types(gdf):
    """
    Vereinheitlicht alle Varianten von Radfahrstreifen zu einem einzigen Typ "Radfahrstreifen".
    
    Konvertiert folgende Typen:
    - "Radfahrstreifen (OSM:Schutzstreifen an Haltestelle)" → "Radfahrstreifen"
    - "Radfahrstreifen (OSM:Kurzer Schutzstreifen)" → "Radfahrstreifen"
    - "Radfahrstreifen" bleibt unverändert
    
    Args:
        gdf: GeoDataFrame mit aggregierten Kanten
        
    Returns:
        GeoDataFrame mit vereinheitlichten Radfahrstreifen-Typen
    """
    if 'fuehr' not in gdf.columns:
        logging.warning("Spalte 'fuehr' nicht gefunden - überspringe Normalisierung der Radfahrstreifen-Typen")
        return gdf
    
    # Arbeite mit einer Kopie
    gdf = gdf.copy()
    
    # Definiere die zu normalisierenden Radfahrstreifen-Varianten
    radfahrstreifen_variants = datenstandard.RADFAHRSTREIFEN_VARIANTEN
    
    # Zähle Vorkommen vor der Konvertierung
    variant_counts = {}
    for variant in radfahrstreifen_variants:
        count = (gdf['fuehr'] == variant).sum()
        if count > 0:
            variant_counts[variant] = count
    
    # Konvertiere alle Varianten zu "Radfahrstreifen"
    if variant_counts:
        logging.info("Vereinheitliche Radfahrstreifen-Typen zu 'Radfahrstreifen':")
        for variant, count in variant_counts.items():
            logging.info(f"  - {count}× '{variant}' → 'Radfahrstreifen'")
            gdf.loc[gdf['fuehr'] == variant, 'fuehr'] = 'Radfahrstreifen'
        
        # Zähle Gesamtzahl der Radfahrstreifen nach Normalisierung
        total_radfahrstreifen = (gdf['fuehr'] == 'Radfahrstreifen').sum()
        logging.info(f"Gesamt nach Normalisierung: {total_radfahrstreifen}× 'Radfahrstreifen'")
    else:
        logging.info("Keine Radfahrstreifen-Varianten zur Normalisierung gefunden")
    
    return gdf


def normalize_mischverkehr_types(gdf):
    """
    Entfernt die Breite bei allen Mischverkehr-Segmenten vor der Aggregation.
    
    WICHTIG: Mischverkehr-Segmente sollen keine Breitenangabe haben; so zählt bei der Aggregation keine Breite
    von Mischverkehr, und eine fehlende Breite dort ist kein Datenfehler (needs_width).
    
    Args:
        gdf: GeoDataFrame mit den Segmenten (Datensatz B)
        
    Returns:
        GeoDataFrame ohne Breite bei Mischverkehr-Segmenten
    """
    if 'fuehr' not in gdf.columns:
        logging.warning("Spalte 'fuehr' nicht gefunden - überspringe Mischverkehr-Verarbeitung")
        return gdf
    
    # Arbeite mit einer Kopie
    gdf = gdf.copy()
    
    # Entferne die Breite bei allen Mischverkehr-Segmenten
    if 'breite' in gdf.columns:
        mischverkehr_mask = gdf['fuehr'].str.contains('Mischverkehr', case=False, na=False)
        mischverkehr_with_breite = (mischverkehr_mask & gdf['breite'].notna()).sum()
        if mischverkehr_with_breite > 0:
            logging.info(f"Entferne Breite bei {mischverkehr_with_breite} Mischverkehr-Segmenten")
            gdf.loc[mischverkehr_mask, 'breite'] = None
    
    return gdf


def derive_datenstandard_numbers(gdf):
    """
    Leitet `fuehr_nr` und `ofm_nr` aus den finalen Werten von `fuehr`, `verkehrsri` und `ofm` ab.

    Muss nach der Aggregation, den normalize_*-Schritten und der NULL-Setzung bei „Keine Radinfrastruktur
    vorhanden“ laufen, damit die Nummer zum Wert in C passt. Vorhandene Spalten (aus B) werden überschrieben.
    """
    return datenstandard.ergaenze(gdf)


def add_afid_column(gdf):
    """
    Fügt eine AFID-Spalte (Aggregation FID) mit fortlaufender Nummerierung hinzu.
    
    Args:
        gdf: GeoDataFrame mit den aggregierten Kanten
        
    Returns:
        GeoDataFrame mit AFID-Spalte
    """
    # Arbeite mit einer Kopie
    gdf = gdf.copy()
    
    # Füge AFID-Spalte hinzu (fortlaufende Nummer)
    gdf['afid'] = range(1, len(gdf) + 1)
    
    logging.info(f"AFID-Spalte hinzugefügt: {len(gdf)} Kanten nummeriert")
    
    return gdf


def reorder_aggregated_columns(gdf, column_order=AGGREGATED_COLUMN_ORDER):
    """
    Ordnet die Spalten gemäß der definierten Reihenfolge für aggregierte Daten.
    
    Args:
        gdf: GeoDataFrame mit den aggregierten Kanten
        
    Returns:
        GeoDataFrame mit geordneten Spalten
    """
    # Arbeite mit einer Kopie
    gdf = gdf.copy()
    
    # Bestimme verfügbare Spalten in der gewünschten Reihenfolge (ohne geometry)
    available_columns = []
    for col in column_order:
        if col in gdf.columns and col != 'geometry':
            available_columns.append(col)
    
    # Füge alle anderen Spalten hinzu, die nicht in AGGREGATED_COLUMN_ORDER definiert sind (ohne geometry)
    for col in gdf.columns:
        if col not in available_columns and col != 'geometry':
            available_columns.append(col)
    
    # Erstelle neues GeoDataFrame mit geordneten Spalten
    # Behalte die originale geometry-Spalte bei
    ordered_data = {}
    for col in available_columns:
        ordered_data[col] = gdf[col]
    
    # Erstelle GeoDataFrame mit originaler geometry
    result_gdf = gpd.GeoDataFrame(ordered_data, geometry=gdf.geometry, crs=gdf.crs)
    
    logging.info(f"Spalten für aggregierte Ausgabe geordnet: {len(available_columns) + 1} Spalten (inkl. geometry)")
    logging.debug(f"Aggregierte Spaltenreihenfolge: {available_columns + ['geometry']}")
    
    return result_gdf


# ------------------------------------------------------------- Hauptablauf --
def regional_output_file(p, clip_region):
    """Hängt bei regionalem Zuschnitt die Region an den Dateinamen an (vor der Endung)."""
    if not clip_region:
        return p
    p_parts = p.split('.')
    if len(p_parts) > 1:
        return f"{'.'.join(p_parts[:-1])}_{clip_region}.{p_parts[-1]}"
    return f"{p}_{clip_region}"


class _CountingFilter(logging.Filter):
    """Zählt die Meldungen, die durch einen Handler gehen."""
    def __init__(self):
        super().__init__()
        self.count = 0

    def filter(self, record):
        self.count += 1
        return True


def open_changes_log(output_file):
    """
    Leitet CHANGES_LOGGER in eine Datei im Ordner logs/ des Ausgabeverzeichnisses um
    (logs/<Ausgabe ohne Endung>_signifikante_aenderungen.log, wird überschrieben).
    Gibt Pfad, Handler und Zähler zurück.
    """
    out_dir = os.path.dirname(output_file) or "."
    base = os.path.splitext(os.path.basename(output_file))[0]
    log_path = os.path.join(out_dir, "logs", f"{base}{CHANGES_LOG_SUFFIX}")
    os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
    handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    counter = _CountingFilter()
    handler.addFilter(counter)
    CHANGES_LOGGER.setLevel(logging.INFO)
    CHANGES_LOGGER.propagate = False
    CHANGES_LOGGER.addHandler(handler)
    return log_path, handler, counter


def process(input_path, output_path, crs, clip_region=None, data_dir="./data", assign_districts=True, schema="auto"):
    """
    Hauptfunktion: Lädt angereicherte Netzwerkdaten und führt finale Aggregation durch.
    
    Args:
        input_path: Pfad zu angereicherten Netzwerkdaten
        output_path: Pfad für finale aggregierte Daten  
        crs: Ziel-Koordinatensystem (EPSG)
        clip_region: Regionale Beschränkung ('neukoelln', 'norden', 'sueden')
        data_dir: Verzeichnis mit den Eingabedateien
        assign_districts: Ob Bezirksnummern zugewiesen werden sollen
        schema: infravelo, tilda oder auto (aus der Eingabe, siehe detect_schema)
    """
    # Logging konfigurieren
    logging.basicConfig(
        level=logging.INFO, 
        format='%(asctime)s - %(levelname)s: %(message)s',
        datefmt='%H:%M:%S'
    )
    
    # ---------- Daten laden -------------------------------------------------
    def read(path):
        f, *layer = path.split(":")
        return gpd.read_file(f, layer=layer[0] if layer else None)

    logging.info("Lade angereicherte Netzwerkdaten...")
    gdf = read(input_path).to_crs(crs)
    
    logging.info(f"Eingangsdaten: {len(gdf)} Segmente geladen")

    if schema == "auto":
        schema = detect_schema(gdf)
    logging.info(f"Schema: {schema}")
    tilda = schema == "tilda"

    if tilda:
        # Attribute mit Regel ohne Präfix, wie in TILDA (routing_category -> category, tilda_width -> width)
        clash = [a for a, src in TILDA_SOURCE_COLUMNS.items() if a in gdf.columns and src in gdf.columns]
        if clash:
            raise SystemExit(f"Abbruch: Eingabe hat {clash} schon ohne Präfix neben {TILDA_SOURCE_COLUMNS}")
        gdf = gdf.rename(columns={src: a for a, src in TILDA_SOURCE_COLUMNS.items()})
    else:
        # ---------- Führungstypen vereinheitlichen vor Aggregation -------------
        logging.info("Vereinheitliche Radfahrstreifen-Typen vor Aggregation...")
        gdf = normalize_radfahrstreifen_types(gdf)

        logging.info("Vereinheitliche Mischverkehr-Typen vor Aggregation...")
        gdf = normalize_mischverkehr_types(gdf)
    
    # Optional: Auf Gebiet zuschneiden
    if clip_region:
        from helpers.clipping import clip_to_region
        logging.info(f"Schneide Daten auf Region {clip_region} zu")
        gdf = clip_to_region(gdf, data_dir, crs, clip_region)
        logging.info(f"Nach {clip_region}-Clipping: {len(gdf)} Segmente")

    if gdf.empty:
        raise SystemExit("Abbruch: Keine Daten nach Clipping vorhanden")

    # Prüfen, ob Pflichtfelder vorhanden sind
    if 'element_nr' not in gdf.columns:
        sys.exit("Pflichtfeld 'element_nr' fehlt in den Eingangsdaten!")
    
    if 'ri' not in gdf.columns:
        logging.warning("Attribut 'ri' (Richtung) fehlt in den Eingangsdaten! Aggregation erfolgt nur nach element_nr.")
    else:
        logging.info(f"Richtungsattribut 'ri' gefunden. Verfügbare Richtungen: {sorted(gdf['ri'].dropna().unique())}")

    # ---------- Aggregation durchführen ------------------------------------
    logging.info("Starte finale Aggregation...")
    gdf = add_helper_columns(gdf, schema)
    if tilda:
        result_gdf = aggregate_network(gdf, aggregate_edge_group_tilda)
    else:
        output_file = regional_output_file(output_path.split(":")[0], clip_region)
        level, propagate = CHANGES_LOGGER.level, CHANGES_LOGGER.propagate
        changes_log_path, changes_handler, changes_counter = open_changes_log(output_file)
        try:
            result_gdf = aggregate_network(gdf)
        finally:
            CHANGES_LOGGER.removeHandler(changes_handler)
            changes_handler.close()
            # Logger zurücksetzen, sonst sucht jeder spätere Aufruf im selben Prozess (Tests) signifikante Änderungen
            CHANGES_LOGGER.setLevel(level)
            CHANGES_LOGGER.propagate = propagate
        logging.info(f"Signifikante Änderungen in {changes_counter.count} Kanten → {changes_log_path}")
    result_gdf = result_gdf.drop(columns=[c for c in HELPER_COLUMNS if c in result_gdf.columns])

    # ---------- Bezirkszuweisung durchführen -------------------------------
    if assign_districts:
        districts_path = os.path.join(data_dir, "Berlin Bezirke.gpkg")
        if os.path.exists(districts_path):
            logging.info("Starte Bezirkszuweisung...")
            result_gdf = assign_district_with_note(result_gdf, districts_path, crs)
        else:
            logging.warning(f"Bezirksdatei nicht gefunden: {districts_path}. Überspringe Bezirkszuweisung.")

    # ---------- FID hinzufügen ----------------------------------------------
    logging.info("Füge AFID-Spalte hinzu...")
    result_gdf = add_afid_column(result_gdf)
    
    # ---------- NULL-Werte für "Keine Radinfrastruktur vorhanden" setzen ---
    if tilda:
        pass  # Ohne zugeordneten TILDA-Weg sind die Attribute schon leer
    elif 'fuehr' in result_gdf.columns:
        logging.info("Setze alle relevanten Attribute auf NULL bei 'Keine Radinfrastruktur vorhanden'...")
        keine_radinfra_mask = result_gdf['fuehr'] == 'Keine Radinfrastruktur vorhanden'
        keine_radinfra_count = keine_radinfra_mask.sum()
        
        if keine_radinfra_count > 0:
            logging.info(f"  {keine_radinfra_count} Features mit 'Keine Radinfrastruktur vorhanden' gefunden")
            
            # Setze alle Attribute auf NULL und zähle Änderungen
            null_attrs = NULL_ATTRIBUTES_KEINE_RADINFRA + [
                a + SHARE_SUFFIX for a in SHARE_ATTRIBUTES if a in NULL_ATTRIBUTES_KEINE_RADINFRA
            ]
            for attr in null_attrs:
                if attr in result_gdf.columns:
                    attr_changes = (keine_radinfra_mask & result_gdf[attr].notna()).sum()
                    if attr_changes > 0:
                        result_gdf.loc[keine_radinfra_mask, attr] = None
                        logging.info(f"  → {attr}: {attr_changes} Werte auf NULL gesetzt")
        else:
            logging.info("  Keine Features mit 'Keine Radinfrastruktur vorhanden' gefunden")
    else:
        logging.warning("Attribut 'fuehr' nicht gefunden - überspringe NULL-Setzung bei 'Keine Radinfrastruktur vorhanden'")

    # ---------- Datenstandardnummern ----------------------------------------
    # Aus dem finalen fuehr/verkehrsri/ofm, also nach der NULL-Setzung; die Werte aus B werden überschrieben
    if not tilda and 'fuehr' in result_gdf.columns:
        logging.info("Leite fuehr_nr und ofm_nr aus den aggregierten Werten ab...")
        result_gdf = derive_datenstandard_numbers(result_gdf)

    # ---------- Spalten ordnen ----------------------------------------------
    logging.info("Ordne Spalten für finale Ausgabe...")
    result_gdf = reorder_aggregated_columns(result_gdf, TILDA_COLUMN_ORDER if tilda else AGGREGATED_COLUMN_ORDER)

    # ---------- Ergebnis speichern ------------------------------------------
    write_output(result_gdf, output_path, clip_region)


def write_output(result_gdf, output_path, clip_region=None):
    """
    Schreibt Datensatz C in eine Datei mit genau einem Layer, wie Datensatz B: beide Richtungen zusammen, `ri`
    unterscheidet sie. Der Layer heißt wie die Datei
    ohne Endung, außer `output_path` nennt ihn (Pfad:Layer). Treiber nach Endung: .fgb FlatGeoBuf, sonst GeoPackage.
    """
    p, *layer = output_path.split(":")
    p = regional_output_file(p, clip_region)
    layer = layer[0] if layer else Path(p).stem
    driver = "FlatGeoBuf" if p.endswith(".fgb") else "GPKG"

    # Datei ganz ersetzen, sonst blieben in einem GeoPackage alte Layer stehen
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    Path(p).unlink(missing_ok=True)
    result_gdf.to_file(p, layer=layer, driver=driver)
    print(f"✔  {len(result_gdf)} finale Kanten → {p}:{layer}")

    if 'ri' in result_gdf.columns:
        ri_counts = result_gdf['ri'].value_counts()
        logging.info(f"Richtungsverteilung: ri=0 (Hinrichtung): {ri_counts.get(0, 0)}, ri=1 (Gegenrichtung): {ri_counts.get(1, 0)}")


# ------------------------------------------------------------- CLI Wrapper --
if __name__ == "__main__":
    # Kommandozeilenargumente parsen
    ap = argparse.ArgumentParser(description="Finale Aggregation des angereicherten Radvorrangsnetz")
    ap.add_argument("--input", default="./output/snapping_converted_bikelanes.fgb", 
                    help="Konvertierte Radverkehrsanlagen (Pfad[:Layer]) - Default: ./output/snapping_converted_bikelanes.fgb")
    ap.add_argument("--output", default="./output/aggregated_rvn_final.gpkg", 
                    help="Finale aggregierte Daten (Pfad[:Layer]), ein Layer mit beiden Richtungen (ri) - Default: "
                         "./output/aggregated_rvn_final.gpkg, Layer wie die Datei. Endung .fgb schreibt FlatGeoBuf")
    ap.add_argument("--crs", type=int, default=DEFAULT_CRS,
                    help=f"Ziel-EPSG (default {DEFAULT_CRS})")
    ap.add_argument("--clip", type=str, choices=['neukoelln', 'norden', 'sueden'],
                    help="Regionaler Zuschnitt: 'neukoelln', 'norden' oder 'sueden'.")
    ap.add_argument("--data-dir", default="./data", 
                    help="Pfad zum Datenverzeichnis (default: ./data)")
    ap.add_argument("--no-districts", action="store_true",
                    help="Überspringe Bezirkszuweisung (optional)")
    ap.add_argument("--schema", choices=("auto",) + SCHEMAS, default="auto",
                    help="Attribute von Datensatz C: infravelo (Berlin) oder tilda (Namen und Werte wie in TILDA). "
                         "Standard auto: infravelo, wenn die Eingabe `fuehr` hat (Map-Matching mit assemble.schema)")
    args = ap.parse_args()
    
    # Automatische Anpassung des Input-Pfads für regionale Clipping
    if args.clip and args.input == "./output/snapping_converted_bikelanes.fgb":
        args.input = f"./output/snapping_converted_bikelanes_{args.clip}.fgb"
        logging.info(f"Automatische Eingabedatei-Anpassung für {args.clip}: {args.input}")

    # Hauptfunktion aufrufen
    process(args.input, args.output, args.crs, args.clip, args.data_dir, not args.no_districts, args.schema)
