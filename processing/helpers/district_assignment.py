#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
district_assignment.py
--------------------------------------------------------------------
Hilfsfunktionen für die Zuweisung von Bezirksnummern zu Kanten
basierend auf räumlichen Überschneidungen.

Diese Funktionen werden sowohl im Snapping- als auch im Aggregations-Prozess verwendet.
"""
import logging
import os
import pandas as pd
import geopandas as gpd
from helpers.progressbar import print_progressbar

# Ring areas around Berlin, one per district (data/build_district_extensions.py), next to "Berlin Bezirke.gpkg".
# They only hold the areas outside Berlin; inside, the official districts apply.
EXTENSIONS_FILE = "Berlin Bezirke Zusatzflächen.gpkg"
# Second field next to the district field: <district field>_hinweis
NOTE_SUFFIX = "_hinweis"
NOTE_OUTSIDE = "außerhalb der Bezirksgrenze"
# Edges with at least this share of their length outside the official districts get the note
NOTE_MIN_OUTSIDE_SHARE = 0.1


def extensions_path(districts_path):
    """Path of the district extensions next to the official districts."""
    return os.path.join(os.path.dirname(str(districts_path)), EXTENSIONS_FILE)


def format_distance(meters):
    """'850 m' below 1 km, else '5,1 km' (German decimal comma)."""
    if meters < 1000:
        return f"{meters:.0f} m"
    return f"{meters / 1000:.1f} km".replace(".", ",")


def edge_note(outside_m, length_m):
    """'außerhalb der Bezirksgrenze (5,1 km, 99 %)', or None when less than NOTE_MIN_OUTSIDE_SHARE lies outside."""
    if length_m <= 0 or outside_m / length_m < NOTE_MIN_OUTSIDE_SHARE:
        return None
    return f"{NOTE_OUTSIDE} ({format_distance(outside_m)}, {round(100 * outside_m / length_m)} %)"


def point_note(distance_m):
    """'außerhalb der Bezirksgrenze (120 m)' for a point outside the official districts."""
    return f"{NOTE_OUTSIDE} ({format_distance(distance_m)})"


def outside_notes(geometries, districts_path):
    """edge_note for every line: how much of it lies outside the official districts."""
    berlin = gpd.read_file(districts_path).to_crs(geometries.crs).union_all()
    length = geometries.length
    outside = length - geometries.intersection(berlin).length
    return pd.Series([edge_note(o, total) for o, total in zip(outside, length)], index=geometries.index, dtype=object)


def assign_district_with_note(edges_gdf, districts_path, crs, column="Bezirksnummer"):
    """assign_district_to_edges on the official districts; edges entirely outside them get the district of the
    district extensions (largest share there). `<column>_hinweis` gives the length and share outside the official
    boundary (edge_note) when that share is at least NOTE_MIN_OUTSIDE_SHARE, else it stays empty."""
    edges_gdf = assign_district_to_edges(edges_gdf, districts_path, crs)
    missing = edges_gdf['Bezirksnummer'].isna()
    if missing.any():
        extended = assign_district_to_edges(edges_gdf.loc[missing, ['geometry']].copy(),
                                            extensions_path(districts_path), crs)
        edges_gdf.loc[missing, 'Bezirksnummer'] = extended['Bezirksnummer']
        logging.info(f"{missing.sum()} edges outside the district boundaries: district from {EXTENSIONS_FILE}")
    if column != 'Bezirksnummer':
        edges_gdf[column] = edges_gdf.pop('Bezirksnummer')
    edges_gdf[column + NOTE_SUFFIX] = outside_notes(edges_gdf.geometry, districts_path)
    logging.info(f"{edges_gdf[column + NOTE_SUFFIX].notna().sum()} edges partly outside the district boundaries "
                 f"({column + NOTE_SUFFIX})")
    return edges_gdf


def add_segment_districts_outside(segments, districts_path, column="Bezirksnummer"):
    """Datensatz B: the matching gives each section the official district at its midpoint, so sections outside the
    official districts have none. Every edge direction (all sections of an element_nr and ri, as Datensatz C
    aggregates them) with a part outside the official districts goes through assign_district_with_note as in C:
    sections without district get the district of the edge direction, all its sections get `<column>_hinweis` of it
    (placed right after `<column>`). Sections with a district keep it."""
    note = column + NOTE_SUFFIX
    berlin = gpd.read_file(districts_path).to_crs(segments.crs).union_all()
    outside = ~segments.geometry.covered_by(berlin) | segments[column].isna()
    keys = ['element_nr', 'ri']
    edge_index = pd.MultiIndex.from_frame(segments[keys])
    affected = edge_index.isin(edge_index[outside.to_numpy()])
    edges = segments.loc[affected, keys + ['geometry']].dissolve(by=keys).reset_index()
    edges = assign_district_with_note(edges, districts_path, segments.crs, column).set_index(keys)
    district = pd.Series(edges[column].reindex(edge_index).to_numpy(), index=segments.index)
    notes = pd.Series(edges[note].reindex(edge_index).to_numpy(), index=segments.index, dtype=object)
    missing = segments[column].isna()
    segments.loc[missing, column] = district[missing]
    segments.insert(segments.columns.get_loc(column) + 1, note, notes.where(notes.notna(), None))
    logging.info(f"{missing.sum()} sections outside the district boundaries: district of the edge; "
                 f"{segments[note].notna().sum()} sections with {note}")
    return segments


def _district_gem(points, districts):
    hits = gpd.sjoin(points[["geometry"]], districts, how="left", predicate="covered_by")
    return hits["gem"].groupby(level=0).first().reindex(points.index)


def assign_district_to_points(points, districts_path, column="Bezirksnummer"):
    """`<column>` (two digits from gem, e.g. '08') for points: the official district, outside of it the district
    extension, beyond that the nearest extension. `<column>_hinweis` gives the distance to the official boundary
    for points outside (point_note), else it stays empty."""
    districts = gpd.read_file(districts_path).to_crs(points.crs)[["gem", "geometry"]]
    gem = _district_gem(points, districts)
    outside = gem.isna()
    notes = [None] * len(points)
    if outside.any():
        extensions = gpd.read_file(extensions_path(districts_path)).to_crs(points.crs)[["gem", "geometry"]]
        gem.loc[outside] = _district_gem(points.loc[outside], extensions)
        beyond = outside & gem.isna()
        if beyond.any():
            nearest = gpd.sjoin_nearest(points.loc[beyond, ["geometry"]], extensions)
            gem.loc[beyond] = nearest["gem"].groupby(level=0).first()
        berlin = districts.union_all()
        notes = [point_note(geometry.distance(berlin)) if out else None
                 for geometry, out in zip(points.geometry, outside)]
    points[column] = [None if pd.isna(value) else str(value)[-2:] for value in gem]
    points[column + NOTE_SUFFIX] = pd.Series(notes, index=points.index, dtype=object)
    return points


def assign_district_to_edges(edges_gdf, districts_path, crs):
    """
    Weist den Kanten Bezirksnummern basierend auf dem größten räumlichen Anteil zu.
    Kanten, die sich über mehrere Bezirke erstrecken, erhalten den Bezirk,
    in dem sie den größten Anteil haben.
    
    Args:
        edges_gdf: GeoDataFrame mit den Kanten
        districts_path: Pfad zur Bezirks-Datei
        crs: Koordinatensystem für Berechnungen
        
    Returns:
        GeoDataFrame mit zusätzlicher 'Bezirksnummer'-Spalte
    """
    logging.info(f"Lade Bezirksgrenzen von {districts_path}")
    districts_gdf = gpd.read_file(districts_path).to_crs(crs)
    
    # Sicherstellen, dass die CRS übereinstimmen
    if edges_gdf.crs != districts_gdf.crs:
        logging.info("Projiziere Bezirke auf das CRS der Kanten")
        districts_gdf = districts_gdf.to_crs(edges_gdf.crs)
    
    logging.info("Berechne Bezirkszuweisungen basierend auf größtem räumlichen Anteil...")
    
    # Initialisiere Bezirksnummer-Spalte
    edges_gdf['Bezirksnummer'] = None
    
    total_edges = len(edges_gdf)
    processed_edges = 0
    
    for idx, edge in edges_gdf.iterrows():
        edge_geom = edge.geometry
        max_intersection_length = 0
        assigned_district = None
        
        # Prüfe Überschneidung mit allen Bezirken
        for _, district in districts_gdf.iterrows():
            try:
                # Berechne Überschneidung zwischen Kante und Bezirk
                intersection = edge_geom.intersection(district.geometry)
                
                if intersection.is_empty:
                    continue
                
                # Berechne Länge der Überschneidung
                if hasattr(intersection, 'length'):
                    intersection_length = intersection.length
                else:
                    # Falls Punkt oder andere Geometrie
                    intersection_length = 0
                
                # Speichere Bezirk mit größter Überschneidung
                if intersection_length > max_intersection_length:
                    max_intersection_length = intersection_length
                    # Extrahiere zweistellige Bezirksnummer aus 'gem'-Spalte
                    if 'gem' in district and pd.notna(district['gem']):
                        assigned_district = str(district['gem'])[-2:]
                    else:
                        assigned_district = None
                        
            except Exception as e:
                logging.warning(f"Fehler bei Überschneidungsberechnung für Kante {idx}: {e}")
                continue
        
        # Weise Bezirksnummer zu
        edges_gdf.at[idx, 'Bezirksnummer'] = assigned_district
        
        processed_edges += 1
        if processed_edges % 100 == 0:
            print_progressbar(processed_edges, total_edges, prefix="Bezirkszuweisung: ")
    
    # Finale Fortschrittsanzeige
    print_progressbar(total_edges, total_edges, prefix="Bezirkszuweisung: ")
    
    # Statistiken
    assigned_count = edges_gdf['Bezirksnummer'].notna().sum()
    logging.info(f"Bezirkszuweisung abgeschlossen: {assigned_count}/{total_edges} Kanten haben eine Bezirksnummer erhalten")
    
    if assigned_count > 0:
        district_counts = edges_gdf['Bezirksnummer'].value_counts()
        logging.info(f"Verteilung nach Bezirken: {dict(district_counts)}")
    
    return edges_gdf
