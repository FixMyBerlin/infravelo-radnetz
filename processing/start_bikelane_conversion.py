#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
start_bikelane_conversion.py
--------------------------------------------------------------------
Konvertiert Schutzstreifen zu anderen Infrastrukturtypen basierend auf verschiedenen Kriterien:
1. Schutzstreifen an Bushaltestellen werden zu Radfahrstreifen konvertiert
2. Kurze Schutzstreifen (< 50m) an Radfahrstreifen werden zu Radfahrstreifen konvertiert
3. Kurze Segmente an Knotenpunkten werden zu Kreuzungswegen konvertiert

Dies ist ein eigenständiger Verarbeitungsschritt zwischen Snapping und finaler Aggregation.

INPUT:
- output/snapping_network_enriched.fgb (angereicherte Netzwerkdaten nach Snapping)
- output/bus_stops_on_ren.fgb (Bushaltestellen am REN+, scripts/prepare_bus_stops.py)
- Knotenpunkte des REN+ (helpers/knotenpunkte.py): knotenpunkte/output/knotenpunkte_abgabe.gpkg (mit den
  Bewertungen der Knotenpunkt-App, knotenpunkte/merge_bewertungen.py), solange es sie nicht gibt
  knotenpunkte_gesamt.gpkg (knotenpunkte/build_knotenpunkte.py, nur die Bewertungen von 2025). Konvertiert wird an allen Knoten außer denen mit KP_Nichtbetrachten = 1;
  noch nicht bewertete Knoten (leer) zählen mit. Fehlen beide Dateien, bricht der Schritt ab.

OUTPUT:
- output/snapping_converted_bikelanes.fgb (nach allen Konvertierungen)
(Bei Neukölln-Clipping: snapping_converted_bikelanes_neukoelln.fgb)
Zusätzlich die Spalten `fuehr_nr` und `ofm_nr` (Datenstandardnummern nach Leistungsbeschreibung, Text, aus den
finalen Werten von fuehr/verkehrsri/ofm abgeleitet; helpers/datenstandard.py).
Abschnitte außerhalb der Bezirksgrenzen (das Matching vergibt dort keinen Bezirk) bekommen den Bezirk ihrer Kante (je Richtung),
alle Abschnitte einer Kante teils außerhalb `Bezirksnummer_hinweis` der Kante, beides wie in Datensatz C
(data/Berlin Bezirke.gpkg und Berlin Bezirke Zusatzflächen.gpkg, helpers/district_assignment.py).
"""
import argparse
import sys
from pathlib import Path
import os
import logging
import geopandas as gpd
from helpers import datenstandard
from helpers.globals import DEFAULT_CRS
from helpers.netz import BUSHALTESTELLEN
from helpers.clipping import clip_to_region
from helpers.district_assignment import add_segment_districts_outside
from helpers.convert_schutzstreifen import convert_short_schutzstreifen_to_radfahrstreifen
from helpers.convert_schutzstreifen_at_bus_stops import (
    convert_schutzstreifen_at_bus_stops_with_gdf,
    load_bus_stops as load_bus_stops_from_path,
)
from helpers.convert_segments_near_intersections import convert_segments_near_intersections
from helpers.knotenpunkte import knotenpunkte_pfad, load_knotenpunkte

# Spalten des Matchings, die in Datensatz B (und damit C) den Namen aus der Leistungsbeschreibung bekommen.
# `tilda_smoothness` ist Attribut 23 „Zustand nach OSM“, `tilda_maxspeed` das Tempolimit nach OSM (höchstes Tempo der
# Woche in Fahrtrichtung); die übrigen `tilda_*`-Spalten (auch `tilda_smoothness_source`, `tilda_maxspeed_source`,
# `tilda_maxspeed_day`, `tilda_maxspeed_timed`) behalten ihren Namen.
# Nur Schema infravelo: das Schema tilda (ohne `fuehr`) läuft nicht durch diesen Schritt.
OUTPUT_RENAMES = {"tilda_smoothness": "zustand_nach_osm", "tilda_maxspeed": "tempolimit_nach_osm"}


def read_input_file(file_path):
    """
    Lädt die Eingabedatei und konvertiert sie zum gewünschten CRS.
    """
    try:
        gdf = gpd.read_file(file_path)
        if gdf.crs != f"EPSG:{DEFAULT_CRS}":
            gdf = gdf.to_crs(DEFAULT_CRS)
        return gdf
    except Exception as e:
        logging.error(f"Fehler beim Laden der Datei {file_path}: {e}")
        sys.exit(1)


def process_bikelane_conversion(input_path, output_path, clip_region=None, data_dir="./data", knotenpunkte=None):
    """
    Hauptfunktion: Konvertiert Schutzstreifen zu Radfahrstreifen.
    
    Args:
        input_path: Pfad zur Eingabedatei (snapping_network_enriched.fgb)
        output_path: Pfad zur Ausgabedatei (snapping_converted_bikelanes.fgb)
        clip_region: Regionaler Zuschnitt ('neukoelln', 'norden', 'sueden')
        data_dir: Verzeichnis mit den Eingabedateien
        knotenpunkte: Knotenpunkte mit KP_Nichtbetrachten (Pfad); Standard siehe knotenpunkte_pfad()
    """
    # Logging konfigurieren
    log_level = logging.DEBUG if clip_region else logging.INFO
    logging.basicConfig(
        level=log_level, 
        format='%(asctime)s - %(levelname)s: %(message)s',
        datefmt='%H:%M:%S'
    )
    
    logging.info("Starte Schutzstreifen-Konvertierung...")
    
    # ---------- Eingabedaten laden ------------------------------------------
    logging.info(f"Lade angereicherte Netzwerkdaten von: {input_path}")
    gdf = read_input_file(input_path)
    
    if len(gdf) == 0:
        logging.error("Abbruch: Keine Daten in der Eingabedatei gefunden")
        sys.exit(1)
    
    logging.info(f"Eingabedaten geladen: {len(gdf)} Kanten")
    
    # Räumliche Filter anwenden (falls erforderlich)
    if clip_region:
        logging.info(f"Schneide Daten auf Region {clip_region} zu...")
        gdf = clip_to_region(gdf, data_dir, f"EPSG:{DEFAULT_CRS}", clip_region)
        logging.info(f"Nach {clip_region}-Zuschnitt: {len(gdf)} Kanten")
    
    # Zähle Schutzstreifen vor allen Konvertierungen
    schutzstreifen_initial = len(gdf[gdf['fuehr'] == 'Schutzstreifen'])
    logging.info(f"Anzahl Schutzstreifen vor Konvertierung: {schutzstreifen_initial}")
    
    # ---------- Schutzstreifen-Konvertierung 1: An Bushaltestellen ---------
    logging.info("Konvertiere Schutzstreifen an Bushaltestellen zu Radfahrstreifen...")
    
    # Zähle Schutzstreifen vor der Radfahrstreifen-Konvertierung
    schutzstreifen_before = schutzstreifen_initial
    logging.info(f"Anzahl Schutzstreifen vor Radfahrstreifen-Konvertierung: {schutzstreifen_before}")
    
    # Lade Bushaltestellen-Datei
    bus_stops_path = BUSHALTESTELLEN
    bus_stops_gdf = load_bus_stops_from_path(bus_stops_path)
    if bus_stops_gdf is None:
        logging.warning(f"Bushaltestellen-Datei '{bus_stops_path}' nicht gefunden oder leer; fahre fort ohne Haltestellen-Konvertierung")
    else:
        logging.info(f"Bushaltestellen geladen: {len(bus_stops_gdf)} Haltestellen")
    
    gdf = convert_schutzstreifen_at_bus_stops_with_gdf(
        gdf,
        bus_stops_gdf,
        buffer_distance=20.0,
        tolerance=1.0,
    )
    
    # Zähle Schutzstreifen nach der ersten Konvertierung
    schutzstreifen_after_bus_stops = len(gdf[gdf['fuehr'] == 'Schutzstreifen'])
    converted_bus_stops = schutzstreifen_before - schutzstreifen_after_bus_stops
    logging.info(f"Schutzstreifen an Bushaltestellen konvertiert: {converted_bus_stops}")
    
    # ---------- Schutzstreifen-Konvertierung 2: Kurze Schutzstreifen -------
    logging.info("Konvertiere kurze Schutzstreifen zu Radfahrstreifen...")
    
    gdf = convert_short_schutzstreifen_to_radfahrstreifen(
        gdf, 
        length_threshold=50.0, 
        tolerance=0.1
    )
    
    # Zähle Schutzstreifen nach der zweiten Konvertierung
    schutzstreifen_after_short = len(gdf[gdf['fuehr'] == 'Schutzstreifen'])
    converted_short = schutzstreifen_after_bus_stops - schutzstreifen_after_short
    logging.info(f"Kurze Schutzstreifen zu Radfahrstreifen konvertiert: {converted_short}")
    
    # ---------- Führungsformen-Konvertierung 3: An Knotenpunkten -----------
    logging.info("Konvertiere kurze Segmente an Knotenpunkten zu Kreuzungswegen...")
    
    knotenpunkte_gdf = load_knotenpunkte(Path(knotenpunkte) if knotenpunkte else knotenpunkte_pfad())
    segments_before = len(gdf)
    kreuzungsweg_before = len(gdf[gdf['fuehr'] == 'Kreuzungsweg (Konvertiert)'])

    gdf = convert_segments_near_intersections(
        gdf=gdf,
        knotenpunkte_gdf=knotenpunkte_gdf
    )

    segments_after = len(gdf)
    kreuzungsweg_after = len(gdf[gdf['fuehr'] == 'Kreuzungsweg (Konvertiert)'])
    converted_knotenpunkte = kreuzungsweg_after - kreuzungsweg_before
    logging.info(f"✔  Segmente zu 'Kreuzungsweg (Konvertiert)' konvertiert: {converted_knotenpunkte}")
    if segments_before != segments_after:
        logging.info(f"   Anzahl Segmente geändert: {segments_before} → {segments_after} (Δ {segments_after - segments_before} durch MultiLineString-Auflösung)")

    # ---------- Finale Statistik --------------------------------------------
    schutzstreifen_final = len(gdf[gdf['fuehr'] == 'Schutzstreifen'])
    total_converted = schutzstreifen_initial - schutzstreifen_final
    
    logging.info(f"Gesamt konvertierte Schutzstreifen: {total_converted}")
    logging.info(f"Verbleibende Schutzstreifen: {schutzstreifen_final}")
    
    # ---------- Länge neu berechnen -----------------------------------------
    # Die Konvertierungen teilen Segmente (Haltestellen, MultiLineString-Auflösung) und übernehmen dabei die
    # Länge des ursprünglichen Segments. Daher hier für alle Segmente aus der Geometrie: Meter, auf 10 cm gerundet.
    gdf["Länge"] = gdf.geometry.length.round(1).astype(float)

    # ---------- Bezirk außerhalb der Bezirksgrenzen -------------------------
    # Das Matching vergibt den Bezirk am Mittelpunkt des Abschnitts; außerhalb Berlins gilt der Bezirk der Kante,
    # dazu Bezirksnummer_hinweis der Kante, beides wie in Datensatz C (helpers/district_assignment.py)
    districts_path = os.path.join(data_dir, "Berlin Bezirke.gpkg")
    if os.path.exists(districts_path):
        gdf = add_segment_districts_outside(gdf, districts_path)
    else:
        logging.warning(f"Bezirksdatei nicht gefunden: {districts_path}. Abschnitte außerhalb bleiben ohne Bezirk.")

    # ---------- Ausgabe speichern -------------------------------------------
    # Stelle sicher, dass das Ausgabeverzeichnis existiert
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Lösche existierende Ausgabedatei
    Path(output_path).unlink(missing_ok=True)
    
    # Datenstandardnummern aus den finalen Werten (Attribute 13 und 18 der Leistungsbeschreibung)
    datenstandard.ergaenze(gdf)

    # Namen der Leistungsbeschreibung (OUTPUT_RENAMES)
    gdf = gdf.rename(columns=OUTPUT_RENAMES)

    # Speichere Ergebnis
    gdf.to_file(output_path, driver="FlatGeoBuf")
    
    logging.info(f"✔  Schutzstreifen-Konvertierung abgeschlossen: {len(gdf)} Kanten → {output_path}")
    
    # Zusammenfassung der Konvertierung
    logging.info("=" * 60)
    logging.info("ZUSAMMENFASSUNG FÜHRUNGSFORM-KONVERTIERUNGEN:")
    logging.info(f"  Schutzstreifen initial: {schutzstreifen_initial}")
    logging.info(f"  → An Bushaltestellen zu Radfahrstreifen: {converted_bus_stops}")
    logging.info(f"  → Kurze Schutzstreifen zu Radfahrstreifen: {converted_short}")
    logging.info(f"  Gesamt konvertierte Schutzstreifen: {total_converted}")
    logging.info(f"  Verbleibende Schutzstreifen: {schutzstreifen_final}")
    logging.info(f"")
    logging.info(f"WEITERE KONVERTIERUNGEN:")
    try:
        kreuzungsweg_count = len(gdf[gdf['fuehr'] == 'Kreuzungsweg (Konvertiert)'])
        logging.info(f"  Segmente zu 'Kreuzungsweg (Konvertiert)': {kreuzungsweg_count}")
    except:
        logging.info(f"  Segmente zu 'Kreuzungsweg (Konvertiert)': (siehe Log oben)")
    logging.info("=" * 60)


if __name__ == "__main__":
    # Kommandozeilenargumente parsen
    ap = argparse.ArgumentParser(description="Konvertierung von Schutzstreifen zu Radfahrstreifen")
    ap.add_argument("--input", default="./output/snapping_network_enriched.fgb", 
                    help="Eingabedatei (Pfad) - Default: ./output/snapping_network_enriched.fgb")
    ap.add_argument("--output", default="./output/snapping_converted_bikelanes.fgb", 
                    help="Ausgabedatei (Pfad) - Default: ./output/snapping_converted_bikelanes.fgb")
    ap.add_argument("--clip", type=str, choices=['neukoelln', 'norden', 'sueden'],
                    help="Regionaler Zuschnitt: 'neukoelln', 'norden' oder 'sueden'.")
    ap.add_argument("--data-dir", default="./data", 
                    help="Pfad zum Datenverzeichnis (default: ./data)")
    ap.add_argument("--knotenpunkte", type=Path,
                    help="Knotenpunkte mit KP_Nichtbetrachten; Standard: ../knotenpunkte/output/knotenpunkte_abgabe.gpkg, "
                         "ohne sie knotenpunkte_gesamt.gpkg")
    args = ap.parse_args()

    # Anpassung der Pfade für regionales Clipping
    if args.clip:
        # Für regionale Clipping: Standardpfade mit _{region} Suffix anpassen
        if args.input == "./output/snapping_network_enriched.fgb":
            args.input = f"./output/snapping_network_enriched_{args.clip}.fgb"
        if args.output == "./output/snapping_converted_bikelanes.fgb":
            args.output = f"./output/snapping_converted_bikelanes_{args.clip}.fgb"

    # Hauptfunktion aufrufen
    process_bikelane_conversion(
        args.input, 
        args.output, 
        args.clip, 
        args.data_dir,
        args.knotenpunkte,
    )
