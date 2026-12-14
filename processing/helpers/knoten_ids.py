# -*- coding: utf-8 -*-
"""
knoten_ids.py
Knotenpunkt-IDs und element_nr aus den Knoten an den Kantenenden. Genutzt von ren-network/merge_networks.py (Schritt 1
des REN+) und knotenpunkte/build_knotenpunkte.py.

- assign_node_ids_to_points: gibt Punkten (Verbindungspunkte des Detailnetzes) die Knotenpunkt‐ID aus beginnt_bei_vp
  und endet_bei_vp der Kanten, die dort beginnen oder enden.
- assign_element_numbers: gibt Kanten beginnt_bei_vp, endet_bei_vp und element_nr aus den Knoten an ihren Enden; liegt
  an einem Ende kein Knoten, sucht es entlang der verbundenen Kanten weiter. Virtuelle Knoten (ist_virtuell = 1)
  beenden die Suche.

Bis 2026-12 lagen beide Funktionen in scripts/assign_node_ids.py und scripts/assign_element_nr_to_rvn.py.
"""

import logging
import time

import geopandas as gpd
import networkx as nx
import pandas as pd
from shapely.geometry import MultiLineString, Point

from helpers.progressbar import print_progressbar

NODE_SEARCH_TOLERANCE = 3.0  # Suchtoleranz in Metern für Knotenpunkte


def _line_start(line):
    """Startpunkt einer LineString oder MultiLineString (erste Teillinie)."""
    if isinstance(line, MultiLineString):
        line = line.geoms[0]
    return Point(line.coords[0])



def _line_end(line):
    """Endpunkt einer LineString oder MultiLineString (letzte Teillinie)."""
    if isinstance(line, MultiLineString):
        line = line.geoms[-1]
    return Point(line.coords[-1])



def assign_node_ids_to_points(nodes_gdf, segments_gdf):
    """
    Ordnet Verbindungspunkten die Knotenpunkt‐ID aus beginnt_bei_vp / endet_bei_vp
    der Straßenabschnitte zu, deren Start- bzw. Endpunkt auf dem Verbindungspunkt liegt.

    Args:
        nodes_gdf (GeoDataFrame): Verbindungspunkte
        segments_gdf (GeoDataFrame): Straßenabschnitte mit beginnt_bei_vp und endet_bei_vp

    Returns:
        GeoDataFrame: Verbindungspunkte mit Spalte 'Knotenpunkt‐ID'
    """
    nodes_gdf = nodes_gdf.copy()

    # Sicherstellen, dass die CRS übereinstimmen
    if nodes_gdf.crs != segments_gdf.crs:
        print("CRS stimmen nicht überein. Projiziere Knotenpunkte auf das CRS der Segmente.")
        nodes_gdf = nodes_gdf.to_crs(segments_gdf.crs)

    # Extrahieren der Start- und Endpunkte der Segmente
    start_points = segments_gdf.copy()
    start_points['geometry'] = segments_gdf.geometry.apply(_line_start)
    start_points['Knotenpunkt‐ID'] = start_points['beginnt_bei_vp']

    end_points = segments_gdf.copy()
    end_points['geometry'] = segments_gdf.geometry.apply(_line_end)
    end_points['Knotenpunkt‐ID'] = end_points['endet_bei_vp']

    # Kombinieren der Start- und Endpunkte
    segment_nodes = pd.concat([
        start_points[['geometry', 'Knotenpunkt‐ID']],
        end_points[['geometry', 'Knotenpunkt‐ID']]
    ], ignore_index=True)

    # Entfernen von Duplikaten, um die Leistung zu verbessern
    # segment_nodes = segment_nodes.drop_duplicates(subset=['geometry'])

    # Räumlicher Join, um die Knotenpunkt‐ID den Knotenpunkten zuzuordnen
    # Wir verwenden einen kleinen Puffer, um Ungenauigkeiten bei den Koordinaten zu berücksichtigen
    # Wichtig: Buffer verwenden, da Verbindungspunkte als MultiPoint-Geometrien vorliegen
    nodes_gdf_buffered = nodes_gdf.copy()
    nodes_gdf_buffered['geometry'] = nodes_gdf.geometry.buffer(0.1) # 10 cm Puffer, anpassbar

    joined_gdf = gpd.sjoin(nodes_gdf_buffered, segment_nodes, how="left", predicate="intersects")

    # Da ein Knotenpunkt mit mehreren Segment-Endpunkten verbunden sein kann,
    # gruppieren wir nach der ursprünglichen Knoten-ID und nehmen die erste gefundene Knotenpunkt‐ID.
    # Normalerweise sollten sie für einen gegebenen Knotenpunkt identisch sein.
    # Wir behalten den ersten Treffer für jeden ursprünglichen Knotenpunkt-Index
    joined_gdf = joined_gdf[~joined_gdf.index.duplicated(keep='first')]
    
    # Umbenennen der Spalte für die Ausgabe
    nodes_gdf['Knotenpunkt‐ID'] = joined_gdf['Knotenpunkt‐ID']
    return nodes_gdf



def find_node_at_point(point, nodes_gdf, tolerance=NODE_SEARCH_TOLERANCE):
    """
    Findet den nächstgelegenen Knotenpunkt zu einem gegebenen Punkt.
    
    Args:
        point (Point): Punkt, an dem nach einem Knotenpunkt gesucht wird
        nodes_gdf (GeoDataFrame): GeoDataFrame mit Knotenpunkten
        tolerance (float): Suchtoleranz in Metern (default: NODE_SEARCH_TOLERANCE)
        
    Returns:
        str or None: Knotenpunkt-ID falls gefunden, sonst None
    """
    # Erstelle einen Buffer um den Punkt
    point_buffer = point.buffer(tolerance)

    # Finde alle Knotenpunkte innerhalb des Buffers (über den räumlichen Index)
    candidates = nodes_gdf.sindex.query(point_buffer, predicate='intersects')
    intersecting_nodes = nodes_gdf.iloc[candidates]
    
    if len(intersecting_nodes) > 0:
        # Nimm den nächstgelegenen Knotenpunkt
        distances = intersecting_nodes.geometry.distance(point)
        closest_idx = distances.idxmin()
        node_id = intersecting_nodes.loc[closest_idx, 'Knotenpunkt‐ID']
        return str(node_id)
    
    return None



def virtual_node_ids(nodes_gdf):
    """IDs der virtuellen Knotenpunkte (ist_virtuell = 1) als Text; ohne Spalte keine."""
    if 'ist_virtuell' not in nodes_gdf.columns:
        return set()
    return set(nodes_gdf.loc[nodes_gdf['ist_virtuell'] == 1, 'Knotenpunkt‐ID'].astype(str))



def get_line_endpoints(line_geom):
    """
    Extrahiert Start- und Endpunkt einer Linie.
    Behandelt sowohl SingleLineString als auch MultiLineString-Geometrien.
    
    Args:
        line_geom (LineString oder MultiLineString): Liniengeometrie
        
    Returns:
        tuple: (start_point, end_point) als Point-Objekte
    """
    from shapely.geometry import MultiLineString
    
    if isinstance(line_geom, MultiLineString):
        # Bei MultiLineString nehme den ersten und letzten Punkt aller Teillinien
        all_coords = []
        for line_part in line_geom.geoms:
            all_coords.extend(list(line_part.coords))
        
        start_point = Point(all_coords[0])
        end_point = Point(all_coords[-1])
    else:
        # SingleLineString
        coords = list(line_geom.coords)
        start_point = Point(coords[0])
        end_point = Point(coords[-1])
    
    return start_point, end_point



def create_network_graph(rvn_gdf):
    """
    Erstellt einen NetworkX-Graph aus dem Radvorrangsnetz für die Pfadfindung.
    Behandelt sowohl SingleLineString als auch MultiLineString-Geometrien.
    
    Args:
        rvn_gdf (GeoDataFrame): Radvorrangsnetz
        
    Returns:
        nx.Graph: NetworkX-Graph
    """
    
    G = nx.Graph()
    
    for idx, row in rvn_gdf.iterrows():
        try:
            start_point, end_point = get_line_endpoints(row.geometry)
            
            # Konvertiere Punkte zu Tupeln für NetworkX
            start_coord = (start_point.x, start_point.y)
            end_coord = (end_point.x, end_point.y)
            
            # Füge Kante zum Graph hinzu
            G.add_edge(start_coord, end_coord, segment_id=idx, geometry=row.geometry)
        except Exception as e:
            logging.warning(f"Fehler beim Verarbeiten von Segment {idx}: {e}")
            continue
    
    logging.info(f"NetworkX-Graph erstellt mit {len(G.nodes)} Knoten und {len(G.edges)} Kanten")
    return G



def assign_element_numbers(rvn_gdf, nodes_gdf):
    """
    Weist jedem Segment im Radvorrangsnetz eine element_nr zu.
    Optimierte Version, die den Graph nur einmal erstellt.
    
    WICHTIG: Virtuelle Knotenpunkte (ist_virtuell = 1 in nodes_gdf) werden speziell behandelt:
    - Segmente MIT virtuellen Knotenpunkten: Jedes Segment bekommt seine eigenen,
      korrekten beginnt_bei_vp und endet_bei_vp Werte (keine Propagierung)
    - Segmente OHNE virtuelle Knotenpunkte: Verbundene Segmente können gemeinsame
      element_nr bekommen (alte Logik für zusammenhängende Abschnitte)
    
    Args:
        rvn_gdf (GeoDataFrame): Radvorrangsnetz
        nodes_gdf (GeoDataFrame): Knotenpunkte mit IDs (inkl. virtueller Knotenpunkte)
        
    Returns:
        GeoDataFrame: Anreichertes Radvorrangsnetz mit element_nr (Index zurückgesetzt)
    """
    logging.info("Starte Zuweisung der Element-Nummern (optimiert)...")

    # Positionen und Index-Labels müssen übereinstimmen (iloc und loc werden gemischt genutzt)
    rvn_gdf = rvn_gdf.reset_index(drop=True)
    result_gdf = rvn_gdf.copy()
    
    # Initialisiere neue Spalten
    result_gdf['beginnt_bei_vp'] = None
    result_gdf['endet_bei_vp'] = None
    result_gdf['element_nr'] = None
    
    # Erstelle NetworkX-Graph nur einmal
    logging.info("Erstelle NetworkX-Graph...")
    G = create_network_graph(rvn_gdf)
    
    virtual_ids = virtual_node_ids(nodes_gdf)

    processed_segments = set()
    element_counter = 1
    segments_with_virtual_nodes = 0  # Zähler für Segmente mit virtuellen Knotenpunkten
    
    total_segments = len(result_gdf)
    start_time = time.time()
    logging.disable(logging.WARNING)  # Warnungen der Schleife nicht anzeigen, Fortschrittsbalken bleibt sauber
    for idx in range(total_segments):
        if idx % 100 == 0 or idx == total_segments - 1:
            print_progressbar(idx + 1, total_segments, prefix="Element-Nummern: ", start_time=start_time)

        if idx in processed_segments:
            continue
        
        # Finde Endpunkte des aktuellen Segments
        current_segment = rvn_gdf.iloc[idx]
        start_point, end_point = get_line_endpoints(current_segment.geometry)
        
        # Prüfe beide Endpunkte auf Knotenpunkte
        start_node_id = find_node_at_point(start_point, nodes_gdf)
        end_node_id = find_node_at_point(end_point, nodes_gdf)
        
        # Prüfe SOFORT, ob virtuelle Knotenpunkte direkt an den Endpunkten sind
        # Falls ja: explore_direction NICHT aufrufen (keine Propagierung über virtuelle Knotenpunkte hinweg)
        start_is_virtual = start_node_id in virtual_ids
        end_is_virtual = end_node_id in virtual_ids
        
        # Initialisiere die verbundenen Segmente mit dem aktuellen Segment
        connected_segments = [idx]
        beginnt_bei_vp = start_node_id
        endet_bei_vp = end_node_id
        
        # Wenn am Startpunkt kein Knotenpunkt ist, gehe rückwärts
        # ABER: Bei virtuellen Knotenpunkten KEINE Propagierung (sie sind echte Grenzen)
        if not start_is_virtual:
            if not start_node_id:
                start_coord = (start_point.x, start_point.y)
                backward_segments, backward_node = explore_direction(
                    G, start_coord, idx, rvn_gdf, nodes_gdf, processed_segments
                )
                connected_segments.extend(backward_segments)
                beginnt_bei_vp = backward_node
        
        # Wenn am Endpunkt kein Knotenpunkt ist, gehe vorwärts
        # ABER: Bei virtuellen Knotenpunkten KEINE Propagierung (sie sind echte Grenzen)
        if not end_is_virtual:
            if not end_node_id:
                end_coord = (end_point.x, end_point.y)
                forward_segments, forward_node = explore_direction(
                    G, end_coord, idx, rvn_gdf, nodes_gdf, processed_segments
                )
                connected_segments.extend(forward_segments)
                endet_bei_vp = forward_node
        
        # Erstelle element_nr
        if beginnt_bei_vp and endet_bei_vp:
            element_nr = f"{beginnt_bei_vp}_{endet_bei_vp}.01"
        elif beginnt_bei_vp:
            element_nr = f"{beginnt_bei_vp}_UNKNOWN.01"
        elif endet_bei_vp:
            element_nr = f"UNKNOWN_{endet_bei_vp}.01"
        else:
            element_nr = f"UNKNOWN_UNKNOWN_{element_counter:03d}.01"
            element_counter += 1
        
        # Prüfe ob virtuelle Knotenpunkte beteiligt sind
        has_virtual_node = start_is_virtual or end_is_virtual
        
        # Weise Werte allen verbundenen Segmenten zu
        # (Bei virtuellen Knotenpunkten ist connected_segments garantiert nur [idx])
        for segment_idx in set(connected_segments):
            if segment_idx < len(result_gdf):
                result_gdf.loc[segment_idx, 'beginnt_bei_vp'] = beginnt_bei_vp
                result_gdf.loc[segment_idx, 'endet_bei_vp'] = endet_bei_vp
                result_gdf.loc[segment_idx, 'element_nr'] = element_nr
                processed_segments.add(segment_idx)
        
        # Zähle Segmente mit virtuellen Knotenpunkten
        if has_virtual_node:
            segments_with_virtual_nodes += 1
            logging.debug(f"Segment {idx}: Virtueller Knotenpunkt erkannt - keine Propagierung an verbundene Segmente")
    
    # Zähle nachträglich alle Segmente mit virtuellen Knotenpunkten
    v_in_beginnt = result_gdf['beginnt_bei_vp'].isin(virtual_ids)
    v_in_endet = result_gdf['endet_bei_vp'].isin(virtual_ids)
    segments_with_v_in_beginnt = result_gdf[v_in_beginnt]
    segments_with_v_in_endet = result_gdf[v_in_endet]
    segments_with_any_v = result_gdf[v_in_beginnt | v_in_endet]
    
    logging.disable(logging.NOTSET)
    logging.info(f"Element-Nummern zugewiesen. {len(processed_segments)} Segmente verarbeitet.")
    logging.info(f"  Davon {segments_with_virtual_nodes} Segmente mit virtuellen Knotenpunkten (keine Propagierung)")
    logging.info(f"\n📊 VIRTUELLE KNOTENPUNKTE STATISTIK:")
    logging.info(f"  Segmente mit virtuellem Knoten in beginnt_bei_vp: {len(segments_with_v_in_beginnt)}")
    logging.info(f"  Segmente mit virtuellem Knoten in endet_bei_vp: {len(segments_with_v_in_endet)}")
    logging.info(f"  Segmente mit mind. einem virtuellen Knoten: {len(segments_with_any_v)} ({len(segments_with_any_v)/max(len(result_gdf), 1)*100:.2f}%)")
    
    return result_gdf



def explore_direction(G, start_coord, exclude_idx, rvn_gdf, nodes_gdf, processed_segments, max_depth=50):
    """
    Erkundet eine Richtung im Graph bis zu einem Knotenpunkt.
    
    WICHTIG: Diese Funktion prüft auch bereits verarbeitete Segmente auf Knotenpunkte,
    fügt sie aber nicht zur Rückgabeliste hinzu. Dadurch können Knotenpunkte gefunden
    werden, die durch bereits verarbeitete Segmente hindurch liegen.
    
    Args:
        G (nx.Graph): NetworkX-Graph
        start_coord (tuple): Startkoordinate
        exclude_idx (int): Index des Segments, das ausgeschlossen werden soll
        rvn_gdf (GeoDataFrame): Radvorrangsnetz
        nodes_gdf (GeoDataFrame): Knotenpunkte
        processed_segments (set): Bereits verarbeitete Segmente
        max_depth (int): Maximale Suchtiefe
        
    Returns:
        tuple: (segment_indices, found_node_id)
    """
    found_segments = []
    visited_coords = set()
    queue = [(start_coord, 0)]  # (coord, depth)
    
    while queue and len(found_segments) < max_depth:
        current_coord, depth = queue.pop(0)
        
        if current_coord in visited_coords or depth >= max_depth:
            continue
            
        visited_coords.add(current_coord)
        
        # Prüfe Nachbarn
        if current_coord in G:
            neighbors = list(G.neighbors(current_coord))
            
            for neighbor_coord in neighbors:
                edge_data = G.get_edge_data(current_coord, neighbor_coord)
                neighbor_idx = edge_data['segment_id']
                
                # Überspringe nur das ursprüngliche Segment
                if neighbor_idx == exclude_idx:
                    continue
                
                # Prüfe, ob an dieser Position ein Knotenpunkt ist
                neighbor_point = Point(neighbor_coord)
                node_id = find_node_at_point(neighbor_point, nodes_gdf)
                
                if node_id:
                    # Knotenpunkt gefunden!
                    return found_segments, node_id
                
                # Füge Segment zur Liste hinzu (nur wenn noch nicht verarbeitet)
                # und setze Suche fort (auch durch bereits verarbeitete Segmente)
                if neighbor_idx not in processed_segments and neighbor_idx not in found_segments:
                    found_segments.append(neighbor_idx)
                
                # Setze Suche fort, auch durch bereits verarbeitete Segmente
                if neighbor_coord not in visited_coords:
                    queue.append((neighbor_coord, depth + 1))
    
    return found_segments, None


def tatsaechliche_endknoten(kanten):
    """(Anfang, Ende) je Kante: die Knoten, an denen die Kante wirklich beginnt und endet.

    Eine Kante, die ihre element_nr behält, nennt mit von_knoten/bis_knoten die Knoten dieser Nummer; liegt ein Ende
    woanders (die Kante ist verkürzt und endet an einem virtuellen oder einem anderen Knoten), steht der tatsächliche
    Knoten in knoten_anfang/knoten_ende (ren-network/auto_nodes.py), sonst sind diese leer. Gilt für beginnt_bei_vp
    und endet_bei_vp in Datensatz C und für die Knotenliste; die element_nr bleibt.
    """
    def ende(spalte, benannt):
        if spalte not in kanten.columns:
            return kanten[benannt]
        wert = kanten[spalte]
        gesetzt = wert.notna() & (wert.astype(str).str.strip() != "")
        return wert.where(gesetzt, kanten[benannt])
    return ende("knoten_anfang", "von_knoten"), ende("knoten_ende", "bis_knoten")

