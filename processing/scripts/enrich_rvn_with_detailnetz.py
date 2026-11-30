# -*- coding: utf-8 -*-
"""
enrich_rvn_with_detailnetz.py
Anreicherung des Radvorrangnetzes mit Detailnetz-Informationen.

Dieses Skript kombiniert das Berliner Radvorrangnetz mit dem Straßendetailnetz,
um detaillierte Informationen wie Straßennamen und -klassen zu ergänzen.

Mit --netz ren für das REN+ (Pfade je Netz in helpers/netz.py).

INPUT:
- output/rvn/Berlin Vorrangnetz_with_element_nr.fgb
- output/rvn/Berlin Detailnetz_mit_virtuellen-knotenpunkten.fgb (gesplittet an virtuellen Knotenpunkten)
- --netz ren: Spalte verkehrsrichtung des Eingangsnetzes (ren_netz.gpkg und ren_netz_korrigiert.gpkg, aus der
  App Netzanpassungen): überschreibt die verkehrsrichtung des Detailnetzes
- Netzattribute des Zielnetzes (helpers/netzattribut.py: radverkehrsnetz, routen_fernradweg, hauptverkehrsstrasse):
  gehen je Kante auf die Detailnetz-Kanten über, vom selben Netzstück wie die element_nr, sonst vom Netzstück mit
  der größten Überdeckung. Leere Werte bekommen Netzattribut.leer_wert (routen_fernradweg: „Kein Radfernweg
  vorhanden“). Das RVN 2025 hat die Spalten nicht: dort ist jede Kante Radvorrangnetz, routen_fernradweg und
  hauptverkehrsstrasse bleiben leer (Netzattribut.ohne_spalte).
- --netz rvn: ../netzanpassungen/one_time_import/2025/rvn_korrekturen.csv (Korrekturliste von 2025, im
  Archiv; gilt bis zur Lieferung des RVN)

OUTPUT:
- output/rvn/vorrangnetz_details_combined_rvn.fgb
"""

import argparse
import geopandas as gpd
import pandas as pd
import logging
import sys
import os
from pathlib import Path
import shapely
from shapely.geometry import MultiLineString

# Pfad zur processing-Verzeichnis hinzufügen
processing_path = Path(__file__).parent.parent
sys.path.append(str(processing_path))

try:
    from helpers.globals import DEFAULT_CRS
except ImportError:
    DEFAULT_CRS = 25833
from helpers.netz import DEFAULT_NETZ, PFADE, add_netz_argument
from helpers import netzattribut

# Korrekturliste von 2025 (Archiv), nur für das RVN bis zu dessen Lieferung
RVN_CORRECTIONS_PATH = str(Path(__file__).resolve().parents[2] / "netzanpassungen" / "one_time_import" / "2025"
                           / "rvn_korrekturen.csv")

# Konfiguration: Auszuschließende element_nr
EXCLUDED_ELEMENT_NRS = [
    "48500463_49500011.01"
]

# Logging konfigurieren
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def load_input_data(netz=DEFAULT_NETZ):
    """
    Lädt die Input-Dateien und überprüft deren Struktur.
    
    Returns:
        tuple: (vorrangnetz_gdf, detailnetz_gdf)
    """
    logger.info("Lade Input-Dateien...")
    
    # Vorrangnetz laden
    vorrangnetz_path = PFADE[netz]["mit_element_nr"]
    if not os.path.exists(vorrangnetz_path):
        raise FileNotFoundError(f"Vorrangnetz-Datei nicht gefunden: {vorrangnetz_path}")
    
    vorrangnetz = gpd.read_file(vorrangnetz_path)
    logger.info(f"Vorrangnetz geladen: {len(vorrangnetz)} Kanten")
    
    # Detailnetz laden (gesplittet an virtuellen Knotenpunkten)
    detailnetz_path = PFADE[netz]["detailnetz_geteilt"]
    if not os.path.exists(detailnetz_path):
        raise FileNotFoundError(f"Detailnetz-Datei nicht gefunden: {detailnetz_path}")
    
    detailnetz = gpd.read_file(detailnetz_path)
    logger.info(f"Detailnetz geladen: {len(detailnetz)} Kanten")
    
    # CRS überprüfen
    if vorrangnetz.crs != f"EPSG:{DEFAULT_CRS}":
        logger.warning(f"Vorrangnetz CRS: {vorrangnetz.crs}, transformiere zu EPSG:{DEFAULT_CRS}")
        vorrangnetz = vorrangnetz.to_crs(f"EPSG:{DEFAULT_CRS}")
    
    if detailnetz.crs != f"EPSG:{DEFAULT_CRS}":
        logger.warning(f"Detailnetz CRS: {detailnetz.crs}, transformiere zu EPSG:{DEFAULT_CRS}")
        detailnetz = detailnetz.to_crs(f"EPSG:{DEFAULT_CRS}")
    
    return vorrangnetz, detailnetz


def prepare_datasets(vorrangnetz, detailnetz):
    """
    Bereitet die Datensätze vor und wählt relevante Spalten aus.
    Erstellt eindeutige IDs für jede Geometrie um Duplikate korrekt zu handhaben.
    
    Args:
        vorrangnetz (GeoDataFrame): Vorrangnetz
        detailnetz (GeoDataFrame): Detailnetz
        
    Returns:
        tuple: (vorrangnetz_prepared, detailnetz_prepared)
    """
    logger.info("Bereite Datensätze vor...")
    
    # Vorrangnetz: Relevante Spalten auswählen und eindeutige ID erstellen
    vorrangnetz_cols = ['element_nr', 'beginnt_bei_vp', 'endet_bei_vp', 'geometry']
    vorrangnetz_prepared = vorrangnetz[vorrangnetz_cols].copy()
    # Netzattribute je Kante; dem RVN 2025 fehlen die Spalten (Wert dann Netzattribut.ohne_spalte)
    for attr in netzattribut.alle():
        if attr.name in vorrangnetz.columns:
            vorrangnetz_prepared[attr.name] = attr.fuelle_leer(vorrangnetz[attr.name])
        else:
            logger.info(f"Zielnetz ohne Spalte {attr.name}: alle Kanten {attr.ohne_spalte}")
            vorrangnetz_prepared[attr.name] = attr.ohne_spalte
    
    # Erstelle eindeutige ID basierend auf Index (da element_nr nicht eindeutig ist)
    vorrangnetz_prepared['unique_id'] = vorrangnetz_prepared.index.astype(str) + '_' + vorrangnetz_prepared['element_nr'].astype(str)
    
    # Detailnetz: Relevante Spalten auswählen und eindeutige ID erstellen
    detailnetz_cols = ['element_nr', 'strassenname', 'strassenklasse', 'beginnt_bei_vp', 'endet_bei_vp', 'verkehrsrichtung', 'geometry']
    detailnetz_prepared = detailnetz[detailnetz_cols].copy()
    
    # Erstelle eindeutige ID für Detailnetz
    detailnetz_prepared['unique_id'] = detailnetz_prepared.index.astype(str) + '_' + detailnetz_prepared['element_nr'].astype(str)
    
    # Leere oder None-Werte behandeln
    detailnetz_prepared['strassenname'] = detailnetz_prepared['strassenname'].fillna('')
    detailnetz_prepared['strassenklasse'] = detailnetz_prepared['strassenklasse'].fillna('')
    
    # Verkehrsrichtung: None-Werte bleiben None (werden später zu NULL)
    # Mögliche Werte: B (beide Richtungen), G (Gegenrichtung), R (Richtung)
    
    logger.info(f"Vorrangnetz vorbereitet: {len(vorrangnetz_prepared)} Kanten")
    logger.info(f"Detailnetz vorbereitet: {len(detailnetz_prepared)} Kanten")
    
    # Prüfe auf doppelte element_nr im Vorrangnetz
    duplicate_elements = vorrangnetz_prepared['element_nr'].value_counts()
    duplicates = duplicate_elements[duplicate_elements > 1]
    if len(duplicates) > 0:
        logger.info(f"Gefunden: {len(duplicates)} element_nr mit mehreren Geometrien (wird durch unique_id gelöst)")
    
    return vorrangnetz_prepared, detailnetz_prepared


def find_detailnetz_in_buffer(vorrangnetz, detailnetz, buffer_meters=5):
    """
    Findet alle Detailnetz-Kanten, die sich vollständig im Buffer des Vorrangnetzes befinden.
    
    Args:
        vorrangnetz (GeoDataFrame): Vorrangnetz
        detailnetz (GeoDataFrame): Detailnetz
        buffer_meters (int): Buffer-Radius in Metern
        
    Returns:
        GeoDataFrame: Detailnetz-Kanten im Buffer
    """
    logger.info(f"Erstelle {buffer_meters}m Buffer um Vorrangnetz...")
    
    # Buffer um Vorrangnetz erstellen
    vorrangnetz_buffered = vorrangnetz.copy()
    vorrangnetz_buffered['geometry'] = vorrangnetz_buffered.geometry.buffer(buffer_meters)
    
    # Vereinigten Buffer erstellen für effiziente Spatial Query
    try:
        unified_buffer = vorrangnetz_buffered.geometry.union_all()
    except AttributeError:
        # Fallback für ältere GeoPandas-Versionen
        unified_buffer = vorrangnetz_buffered.geometry.unary_union
    
    logger.info("Suche Detailnetz-Kanten im Buffer...")
    
    # Spatial Index für Performance
    detailnetz_sindex = detailnetz.sindex
    
    # Mögliche Kandidaten über Bounding Box finden
    possible_matches_index = list(detailnetz_sindex.intersection(unified_buffer.bounds))
    possible_matches = detailnetz.iloc[possible_matches_index]
    
    # Exakte Überprüfung: Detailnetz-Geometrie vollständig im Buffer?
    detailnetz_in_buffer = []
    
    for idx, detail_row in possible_matches.iterrows():
        detail_geom = detail_row.geometry
        
        # Prüfe ob Geometrie vollständig im Buffer liegt
        if unified_buffer.contains(detail_geom):
            detailnetz_in_buffer.append(idx)
    
    result = detailnetz.loc[detailnetz_in_buffer].copy()
    logger.info(f"Gefunden: {len(result)} Detailnetz-Kanten im {buffer_meters}m Buffer")
    
    return result


def transfer_element_nr_from_vorrangnetz(detailnetz_in_buffer, vorrangnetz):
    """
    Überträgt die element_nr (mit virtuellen Knotenpunkten) vom Vorrangnetz auf die Detailnetz-Kanten.
    Das Matching erfolgt über räumliche Nähe - die Detailnetz-Geometrie muss nahe der Vorrangnetz-Geometrie liegen.
    
    Args:
        detailnetz_in_buffer (GeoDataFrame): Detailnetz-Kanten im Buffer
        vorrangnetz (GeoDataFrame): Vorrangnetz mit element_nr (inkl. virtueller Knotenpunkte)
        
    Returns:
        GeoDataFrame: Detailnetz mit übertragenen element_nr
    """
    logger.info("Übertrage element_nr vom Vorrangnetz auf Detailnetz...")
    
    result = detailnetz_in_buffer.copy()
    attrs = netzattribut.namen()
    for attr in attrs:
        result[attr] = None
    
    # Erstelle Spatial Index für Vorrangnetz
    vorrangnetz_sindex = vorrangnetz.sindex
    
    transferred_count = 0
    
    for idx, detail_row in result.iterrows():
        detail_geom = detail_row.geometry
        
        # Finde Vorrangnetz-Kanten in der Nähe
        possible_matches_idx = list(vorrangnetz_sindex.intersection(detail_geom.bounds))
        
        if not possible_matches_idx:
            continue
        
        possible_matches = vorrangnetz.iloc[possible_matches_idx]
        
        # Finde die beste Übereinstimmung basierend auf Hausdorff-Distanz
        best_match = None
        best_distance = float('inf')
        
        for rvn_idx, rvn_row in possible_matches.iterrows():
            rvn_geom = rvn_row.geometry
            
            # Berechne die Distanz zwischen den Geometrien
            distance = detail_geom.hausdorff_distance(rvn_geom)
            
            # Wenn sehr ähnliche Geometrie gefunden (< 5m Hausdorff-Distanz)
            if distance < 5.0 and distance < best_distance:
                best_match = rvn_row
                best_distance = distance
        
        if best_match is not None:
            # Übertrage element_nr und VP-Informationen vom Vorrangnetz
            result.at[idx, 'element_nr'] = best_match['element_nr']
            result.at[idx, 'beginnt_bei_vp'] = best_match['beginnt_bei_vp']
            result.at[idx, 'endet_bei_vp'] = best_match['endet_bei_vp']
            for attr in attrs:
                result.at[idx, attr] = best_match[attr]
            transferred_count += 1
    
    logger.info(f"element_nr übertragen: {transferred_count} von {len(result)} Detailnetz-Kanten")
    
    return result


def assign_netzattribute_by_overlap(detailnetz, vorrangnetz, buffer_meters=5):
    """
    Netzattribute für Detailnetz-Kanten, auf die keine element_nr übertragen wurde (kein Netzstück unter
    5 m Hausdorff-Abstand): Werte des Netzstücks, in dessen Puffer der längste Teil der Kante liegt.
    Jede Kante liegt im Puffer des Netzes (find_detailnetz_in_buffer), hat also einen Treffer.

    Args:
        detailnetz (GeoDataFrame): Detailnetz-Kanten mit den Netzattributen (ohne Treffer alle leer)
        vorrangnetz (GeoDataFrame): Zielnetz mit den Netzattributen
        buffer_meters (int): Buffer-Radius in Metern

    Returns:
        GeoDataFrame: Detailnetz mit Netzattributen für alle Kanten
    """
    attrs = netzattribut.namen()
    result = detailnetz.copy()
    # Ohne übertragene element_nr sind alle Netzattribute leer (transfer_element_nr_from_vorrangnetz)
    missing = result[attrs].isna().all(axis=1)
    if not missing.any():
        return result
    lines = result.loc[missing, ['geometry']]
    buffers = vorrangnetz[attrs + ['geometry']].copy()
    buffers['geometry'] = buffers.geometry.buffer(buffer_meters)
    hits = gpd.sjoin(lines, buffers, predicate='intersects', how='inner')
    hits['ueberdeckung'] = shapely.length(shapely.intersection(
        lines.geometry.loc[hits.index].values, buffers.geometry.loc[hits['index_right']].values))
    best = hits.sort_values('ueberdeckung', ascending=False)
    best = best[~best.index.duplicated(keep='first')][attrs]
    result.loc[best.index, attrs] = best
    logger.info(f"Netzattribute über die größte Überdeckung: {len(best)} von {missing.sum()} Detailnetz-Kanten ohne "
                f"übertragene element_nr")
    for attr in attrs:
        logger.info(f"  {attr}: {best[attr].value_counts(dropna=False).to_dict()}")
    return result


def identify_gaps_in_coverage(vorrangnetz, detailnetz_in_buffer, buffer_meters=5):
    """
    Identifiziert Bereiche im Vorrangnetz, die nicht durch Detailnetz-Kanten abgedeckt sind.
    
    Args:
        vorrangnetz (GeoDataFrame): Vorrangnetz
        detailnetz_in_buffer (GeoDataFrame): Detailnetz-Kanten im Buffer
        buffer_meters (int): Buffer-Radius in Metern
        
    Returns:
        GeoDataFrame: Vorrangnetz-Kanten ohne Detailnetz-Abdeckung
    """
    logger.info("Identifiziere Lücken in der Detailnetz-Abdeckung...")
    
    if len(detailnetz_in_buffer) == 0:
        logger.warning("Keine Detailnetz-Kanten im Buffer gefunden - verwende gesamtes Vorrangnetz")
        return vorrangnetz.copy()
    
    # Buffer um Detailnetz-Kanten erstellen
    detailnetz_buffered = detailnetz_in_buffer.copy()
    detailnetz_buffered['geometry'] = detailnetz_buffered.geometry.buffer(buffer_meters)
    
    # Vereinigten Buffer der Detailnetz-Kanten erstellen
    try:
        detailnetz_coverage = detailnetz_buffered.geometry.union_all()
    except AttributeError:
        # Fallback für ältere GeoPandas-Versionen
        detailnetz_coverage = detailnetz_buffered.geometry.unary_union
    
    # Vorrangnetz-Kanten finden, die NICHT vollständig im Detailnetz-Buffer liegen
    vorrangnetz_gaps = []
    
    for idx, rvn_row in vorrangnetz.iterrows():
        rvn_geom = rvn_row.geometry
        
        # Wenn Vorrangnetz-Geometrie NICHT vollständig im Detailnetz-Coverage liegt
        if not detailnetz_coverage.contains(rvn_geom):
            vorrangnetz_gaps.append(idx)
    
    result = vorrangnetz.loc[vorrangnetz_gaps].copy()
    logger.info(f"Gefunden: {len(result)} Vorrangnetz-Kanten ohne Detailnetz-Abdeckung")
    
    return result


def reverse_geometry_for_gegenrichtung(detailnetz_in_buffer):
    """
    Dreht die Geometrie von Kanten mit verkehrsrichtung='G' (Gegenrichtung) um.
    Bei Gegenrichtung läuft die Verkehrsrichtung entgegen der Digitalisierungsrichtung
    der Geometrie, daher muss die Geometrie umgedreht werden.
    
    Args:
        detailnetz_in_buffer (GeoDataFrame): Detailnetz-Kanten im Buffer
        
    Returns:
        GeoDataFrame: Detailnetz mit korrigierter Geometrie für Gegenrichtung
    """
    logger.info("Überprüfe und korrigiere Geometrien bei verkehrsrichtung='G'...")
    
    result = detailnetz_in_buffer.copy()
    reversed_count = 0
    
    for idx, row in result.iterrows():
        if row.get('verkehrsrichtung') == 'G':
            # Geometrie umdrehen (reverse)
            original_geom = row.geometry
            
            # MultiLineString oder LineString behandeln
            if original_geom.geom_type == 'LineString':
                reversed_geom = type(original_geom)(list(original_geom.coords)[::-1])
            elif original_geom.geom_type == 'MultiLineString':
                reversed_lines = [
                    type(line)(list(line.coords)[::-1])
                    for line in original_geom.geoms
                ]
                reversed_geom = MultiLineString(reversed_lines)
            else:
                logger.warning(f"Unerwarteter Geometrietyp {original_geom.geom_type} bei element_nr {row['element_nr']}")
                continue
            
            result.at[idx, 'geometry'] = reversed_geom
            reversed_count += 1
            
            logger.info(
                f"Geometrie umgedreht für element_nr {row['element_nr']} "
                f"(verkehrsrichtung='G', Kante läuft entgegen Digitalisierungsrichtung)"
            )
    
    if reversed_count > 0:
        logger.info(f"Insgesamt {reversed_count} Geometrien mit verkehrsrichtung='G' umgedreht")
    else:
        logger.info("Keine Kanten mit verkehrsrichtung='G' gefunden")
    
    return result


def combine_datasets(detailnetz_in_buffer, vorrangnetz_gaps):
    """
    Kombiniert Detailnetz-Kanten und Vorrangnetz-Lücken zu einem finalen Datensatz.
    
    Args:
        detailnetz_in_buffer (GeoDataFrame): Detailnetz-Kanten im Buffer
        vorrangnetz_gaps (GeoDataFrame): Vorrangnetz-Kanten ohne Abdeckung
        
    Returns:
        GeoDataFrame: Kombinierter finaler Datensatz
    """
    logger.info("Kombiniere Datensätze...")
    
    # Für Vorrangnetz-Kanten: Fehlende Spalten mit leeren Werten ergänzen
    if len(vorrangnetz_gaps) > 0:
        vorrangnetz_enhanced = vorrangnetz_gaps.copy()
        vorrangnetz_enhanced['strassenname'] = ''
        vorrangnetz_enhanced['strassenklasse'] = ''
        vorrangnetz_enhanced['verkehrsrichtung'] = None  # NULL für Vorrangnetz-Kanten
        vorrangnetz_enhanced['edge_source'] = 'rvn'
        
        # Spalten in gleicher Reihenfolge wie Detailnetz
        target_columns = ['unique_id', 'element_nr', 'strassenname', 'strassenklasse', 'verkehrsrichtung', 'beginnt_bei_vp', 'endet_bei_vp', 'edge_source', *netzattribut.namen(), 'geometry']
        vorrangnetz_enhanced = vorrangnetz_enhanced[target_columns]
    else:
        vorrangnetz_enhanced = gpd.GeoDataFrame(columns=['unique_id', 'element_nr', 'strassenname', 'strassenklasse', 'verkehrsrichtung', 'beginnt_bei_vp', 'endet_bei_vp', 'edge_source', *netzattribut.namen(), 'geometry'])
    
    # Detailnetz-Kanten: Spalten in richtiger Reihenfolge und Quelle hinzufügen
    if len(detailnetz_in_buffer) > 0:
        detailnetz_selected = detailnetz_in_buffer.copy()
        detailnetz_selected['edge_source'] = 'detailnetz'
        target_columns = ['unique_id', 'element_nr', 'strassenname', 'strassenklasse', 'verkehrsrichtung', 'beginnt_bei_vp', 'endet_bei_vp', 'edge_source', *netzattribut.namen(), 'geometry']
        detailnetz_selected = detailnetz_selected[target_columns]
    else:
        detailnetz_selected = gpd.GeoDataFrame(columns=['unique_id', 'element_nr', 'strassenname', 'strassenklasse', 'verkehrsrichtung', 'beginnt_bei_vp', 'endet_bei_vp', 'edge_source', *netzattribut.namen(), 'geometry'])
    
    # Kombinieren
    combined = pd.concat([detailnetz_selected, vorrangnetz_enhanced], ignore_index=True)
    combined_gdf = gpd.GeoDataFrame(combined, crs=f"EPSG:{DEFAULT_CRS}")
    
    logger.info(f"Finaler Datensatz: {len(combined_gdf)} Kanten")
    logger.info(f"  - Detailnetz-Kanten: {len(detailnetz_selected)}")
    logger.info(f"  - Vorrangnetz-Lücken: {len(vorrangnetz_enhanced)}")
    
    return combined_gdf


def check_for_duplicates(combined_gdf):
    """
    Überprüft auf doppelte Kanten im finalen Datensatz.
    Verwendet unique_id für exakte Duplikat-Erkennung.
    
    Args:
        combined_gdf (GeoDataFrame): Kombinierter Datensatz
        
    Returns:
        GeoDataFrame: Datensatz ohne Duplikate
    """
    logger.info("Überprüfe auf Duplikate...")
    
    initial_count = len(combined_gdf)
    
    # Duplikate basierend auf unique_id entfernen (eindeutige Geometrie-basierte ID)
    combined_unique = combined_gdf.drop_duplicates(
        subset=['unique_id'], 
        keep='first'
    )
    
    duplicates_removed = initial_count - len(combined_unique)
    
    if duplicates_removed > 0:
        logger.warning(f"Entfernt: {duplicates_removed} doppelte Kanten basierend auf unique_id")
    else:
        logger.info("Keine Duplikate gefunden")
    
    # Entferne unique_id aus finaler Ausgabe (wird nur intern benötigt)
    if 'unique_id' in combined_unique.columns:
        combined_unique = combined_unique.drop(columns=['unique_id'])
    
    return combined_unique


def filter_excluded_elements(gdf):
    """
    Filtert ausgeschlossene element_nr aus dem GeoDataFrame.
    
    Args:
        gdf (GeoDataFrame): Eingabe-GeoDataFrame
        
    Returns:
        GeoDataFrame: Gefilterter GeoDataFrame ohne ausgeschlossene Elemente
    """
    if not EXCLUDED_ELEMENT_NRS:
        logger.info("Keine element_nr zum Ausschließen konfiguriert")
        return gdf
    
    initial_count = len(gdf)
    
    # Filtere Kanten mit ausgeschlossenen element_nr heraus
    filtered_gdf = gdf[~gdf['element_nr'].isin(EXCLUDED_ELEMENT_NRS)].copy()
    
    excluded_count = initial_count - len(filtered_gdf)
    
    if excluded_count > 0:
        logger.info(f"Ausgeschlossen: {excluded_count} Kanten mit element_nr in {EXCLUDED_ELEMENT_NRS}")
        # Zeige welche element_nr tatsächlich gefunden und ausgeschlossen wurden
        found_excluded = gdf[gdf['element_nr'].isin(EXCLUDED_ELEMENT_NRS)]['element_nr'].unique()
        if len(found_excluded) > 0:
            logger.info(f"  - Gefundene und ausgeschlossene element_nr: {list(found_excluded)}")
    else:
        logger.info(f"Keine der konfigurierten element_nr ({EXCLUDED_ELEMENT_NRS}) im Datensatz gefunden")
    
    return filtered_gdf


def reverse_geometry(geom):
    """Dreht einen LineString oder MultiLineString um."""
    if geom.geom_type == 'LineString':
        return type(geom)(list(geom.coords)[::-1])
    if geom.geom_type == 'MultiLineString':
        return MultiLineString([type(line)(list(line.coords)[::-1]) for line in list(geom.geoms)[::-1]])
    raise ValueError(f"Unerwarteter Geometrietyp {geom.geom_type}")


def apply_verkehrsrichtung_korrekturen(gdf, vorrangnetz):
    """
    Übernimmt die in der App Netzanpassungen korrigierte verkehrsrichtung (B, R, G) aus dem Zielnetz.

    ren_netz.gpkg und ren_netz_korrigiert.gpkg tragen verkehrsrichtung für alle Kanten (aktueller Wert)
    und verkehrsrichtung_korrigiert (ja/nein). Übernommen werden nur die Kanten mit ja; ohne die Spalte
    (ältere Netze) gelten alle gefüllten Werte. Wechselt eine Kante von oder nach G, wird die
    Geometrie gedreht, damit die Fahrtrichtung wie bei allen R/G-Kanten der Digitalisierungsrichtung
    entspricht.

    Args:
        gdf (GeoDataFrame): Kombinierter Datensatz
        vorrangnetz (GeoDataFrame): Zielnetz mit element_nr (nach assign_element_nr_to_rvn.py)

    Returns:
        GeoDataFrame: Datensatz mit angewendeten Korrekturen
    """
    if 'verkehrsrichtung' not in vorrangnetz.columns:
        logger.info("Zielnetz ohne Spalte verkehrsrichtung: keine Richtungskorrekturen")
        return gdf

    is_set = vorrangnetz['verkehrsrichtung'].isin(['B', 'R', 'G'])
    if 'verkehrsrichtung_korrigiert' in vorrangnetz.columns:
        is_set &= vorrangnetz['verkehrsrichtung_korrigiert'] == 'ja'
    corrections = vorrangnetz.loc[is_set, ['element_nr', 'verkehrsrichtung']]
    corrections = corrections.dropna(subset=['element_nr']).drop_duplicates('element_nr').set_index('element_nr')['verkehrsrichtung']
    result = gdf.copy()
    applied = 0

    for idx in result.index[result['element_nr'].isin(corrections.index)]:
        new = corrections[result.at[idx, 'element_nr']]
        old = result.at[idx, 'verkehrsrichtung']
        if old == new:
            continue
        if (old == 'G') != (new == 'G'):
            result.at[idx, 'geometry'] = reverse_geometry(result.at[idx, 'geometry'])
        result.at[idx, 'verkehrsrichtung'] = new
        logger.info(f"Korrektur: {result.at[idx, 'element_nr']} verkehrsrichtung {old} -> {new}")
        applied += 1

    logger.info(f"Richtungskorrekturen angewendet: {applied} Kanten (von {len(corrections)} korrigierten element_nr)")
    return result


def apply_rvn_corrections(gdf, corrections_path):
    """
    Wendet die Korrekturliste von 2025 an (RVN_CORRECTIONS_PATH, nur --netz rvn).

    Die Liste liegt seit 2026-11 im Archiv netzanpassungen/one_time_import/2025/; ihre Fälle sind für
    das REN+ in die App Netzanpassungen übernommen. Das RVN liest sie bis zur Lieferung des RVN weiter.

    Unterstützt wird bisher das Attribut verkehrsrichtung (B, R, G). Wechselt eine Kante von oder
    nach G, wird die Geometrie gedreht, damit die Fahrtrichtung wie bei allen R/G-Kanten der
    Digitalisierungsrichtung entspricht.

    Args:
        gdf (GeoDataFrame): Kombinierter RVN-Datensatz
        corrections_path (str): Pfad zur Korrekturliste

    Returns:
        GeoDataFrame: Datensatz mit angewendeten Korrekturen
    """
    if not os.path.exists(corrections_path):
        logger.info(f"Keine Korrekturliste gefunden: {corrections_path}")
        return gdf

    corrections = pd.read_csv(corrections_path, comment='#', dtype=str).fillna('')
    allowed = {'verkehrsrichtung': {'B', 'R', 'G'}}
    result = gdf.copy()
    applied = 0

    for _, c in corrections.iterrows():
        if c.attribut not in allowed:
            raise ValueError(f"Korrektur für {c.element_nr}: Attribut '{c.attribut}' wird nicht unterstützt")
        if c.wert not in allowed[c.attribut]:
            raise ValueError(f"Korrektur für {c.element_nr}: Wert '{c.wert}' für {c.attribut} ungültig")
        mask = result['element_nr'] == c.element_nr
        if not mask.any():
            logger.warning(f"Korrektur: element_nr {c.element_nr} nicht im RVN gefunden")
            continue
        for idx in result.index[mask]:
            old = result.at[idx, c.attribut]
            if (old == 'G') != (c.wert == 'G'):
                result.at[idx, 'geometry'] = reverse_geometry(result.at[idx, 'geometry'])
            result.at[idx, c.attribut] = c.wert
            logger.info(f"Korrektur: {c.element_nr} {c.attribut} {old} -> {c.wert} ({c.begruendung})")
            applied += 1

    logger.info(f"Korrekturen angewendet: {applied} Kanten aus {corrections_path}")
    return result


def save_result(combined_gdf, output_path):
    """
    Speichert den finalen Datensatz.
    
    Args:
        combined_gdf (GeoDataFrame): Finaler Datensatz
        output_path (str): Ausgabepfad
    """
    logger.info(f"Speichere Ergebnis nach: {output_path}")
    
    # Ausgabeverzeichnis erstellen falls nicht vorhanden
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Speichern
    combined_gdf.to_file(output_path, driver='FlatGeobuf')
    
    logger.info(f"Erfolgreich gespeichert: {len(combined_gdf)} Kanten")


def main(netz=DEFAULT_NETZ):
    """
    Hauptfunktion des Skripts.
    """
    try:
        logger.info("=== Starte Anreicherung des Radvorrangnetzes ===")
        
        # 1. Input-Daten laden
        vorrangnetz, detailnetz = load_input_data(netz)
        
        # 2. Datensätze vorbereiten
        vorrangnetz_prep, detailnetz_prep = prepare_datasets(vorrangnetz, detailnetz)
        
        # 3. Detailnetz-Kanten im Buffer finden
        detailnetz_in_buffer = find_detailnetz_in_buffer(vorrangnetz_prep, detailnetz_prep, buffer_meters=5)
        
        # 4. Geometrien bei verkehrsrichtung='G' umdrehen
        detailnetz_corrected = reverse_geometry_for_gegenrichtung(detailnetz_in_buffer)
        
        # 5. element_nr vom Vorrangnetz auf Detailnetz übertragen (inkl. virtueller Knotenpunkte)
        detailnetz_with_element_nr = transfer_element_nr_from_vorrangnetz(detailnetz_corrected, vorrangnetz_prep)
        
        # 5b. Netzattribute für Kanten ohne übertragene element_nr
        detailnetz_with_element_nr = assign_netzattribute_by_overlap(detailnetz_with_element_nr, vorrangnetz_prep)

        # 6. Lücken im Vorrangnetz identifizieren
        vorrangnetz_gaps = identify_gaps_in_coverage(vorrangnetz_prep, detailnetz_with_element_nr, buffer_meters=5)
        
        # 7. Datensätze kombinieren
        combined_gdf = combine_datasets(detailnetz_with_element_nr, vorrangnetz_gaps)
        
        # 8. Duplikate entfernen
        final_gdf = check_for_duplicates(combined_gdf)
        
        # 9. Ausgeschlossene element_nr entfernen
        final_gdf = filter_excluded_elements(final_gdf)
        
        # 10. Korrekturen der Verkehrsrichtung: RVN aus der Liste von 2025, REN+ aus der App Netzanpassungen
        if netz == 'rvn':
            final_gdf = apply_rvn_corrections(final_gdf, RVN_CORRECTIONS_PATH)
        else:
            final_gdf = apply_verkehrsrichtung_korrekturen(final_gdf, vorrangnetz)

        # 11. Netzattribute vollständig? Sie gehen von hier bis in Datensatz B und C. Ohne Spalte im Zielnetz
        #     und ohne Ersatzwert (hauptverkehrsstrasse beim RVN 2025) bleiben sie leer und werden nicht geprüft.
        for attr in netzattribut.alle():
            if attr.name in vorrangnetz.columns or attr.ohne_spalte is not None:
                attr.pruefe(final_gdf, PFADE[netz]["kombiniert"])
            logger.info(f"{attr.name}: {final_gdf[attr.name].value_counts(dropna=False).to_dict()}")

        # 12. Ergebnis speichern
        output_path = PFADE[netz]["kombiniert"]
        save_result(final_gdf, output_path)
        
        logger.info("=== Anreicherung erfolgreich abgeschlossen ===")
        
    except Exception as e:
        logger.error(f"\033[91m❌ Fehler beim Ausführen des Skripts: {str(e)}\033[0m")
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reichert das Zielnetz mit dem Detailnetz an")
    add_netz_argument(parser)
    main(parser.parse_args().netz)
