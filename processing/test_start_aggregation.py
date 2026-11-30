#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für start_aggregation.py, Schema tilda und Netzklasse (synthetische Kanten; nur der Ausgabetest schreibt
in ein temporäres Verzeichnis).

    .venv/bin/python processing/test_start_aggregation.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pyogrio
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent))
import start_aggregation as agg  # noqa: E402
from helpers.datensatz_c import read_datensatz_c  # noqa: E402


def segments(rows):
    """Teilsegmente einer Kante (element_nr 1, ri 0) hintereinander auf der x-Achse, je Zeile (Länge, Attribute)."""
    x = 0.0
    records, geoms = [], []
    for length, attrs in rows:
        records.append({"element_nr": "1", "ri": 0, **attrs})
        geoms.append(LineString([(x, 0), (x + length, 0)]))
        x += length
    return gpd.GeoDataFrame(records, geometry=geoms, crs=25833)


def aggregate(rows):
    """Aggregiert die Segmente wie process() im Schema tilda."""
    gdf = segments(rows).rename(columns={src: a for a, src in agg.TILDA_SOURCE_COLUMNS.items()})
    gdf = agg.add_helper_columns(gdf, "tilda")
    return agg.aggregate_edge_group_tilda(gdf)


class TildaSchemaTest(unittest.TestCase):
    def test_detect_schema(self):
        self.assertEqual(agg.detect_schema(segments([(10, {"fuehr": "Radweg"})])), "infravelo")
        self.assertEqual(agg.detect_schema(segments([(10, {"routing_category": "cycleway_adjoining"})])), "tilda")
        # Ohne fuehr und ohne routing_category bleibt es beim bisherigen Verhalten
        self.assertEqual(agg.detect_schema(segments([(10, {"tilda_id": "way/1"})])), "infravelo")

    def test_rules_skip_crossings_and_write_shares(self):
        edge = aggregate([
            (60, {"routing_category": "cycleway_adjoining", "tilda_width": "2.0", "tilda_surface": "asphalt",
                  "tilda_maxspeed": "50", "tilda_id": "way/1"}),
            (30, {"routing_category": "cycleway_adjoining", "tilda_width": "1.5", "tilda_surface": "paving_stones",
                  "tilda_maxspeed": "30", "tilda_id": "way/2"}),
            # Kreuzung: zählt nicht für category, width und maxspeed, aber für surface
            (100, {"routing_category": "crossing", "tilda_width": "0.8", "tilda_surface": "paving_stones",
                   "tilda_maxspeed": "60", "tilda_id": "way/3"}),
        ])
        self.assertEqual(edge["category"], "cycleway_adjoining")
        self.assertEqual(edge["width"], 1.5)
        self.assertEqual(edge["maxspeed"], 50)
        self.assertEqual(edge["surface"], "paving_stones")
        self.assertEqual(edge["tilda_id"], "way/1;way/2;way/3")
        self.assertEqual(edge["Länge"], 190.0)
        self.assertIsInstance(edge["Länge"], float)
        self.assertEqual(edge["category_anteile"], "47 % cycleway_adjoining; 53 % crossing")
        self.assertEqual(
            edge["width_anteile"],
            "16 % 1,50 m (cycleway_adjoining); 53 % 0,80 m (nicht gewertet, da Kreuzungsbereich); "
            "32 % 2,00 m (cycleway_adjoining)",
        )
        self.assertEqual(
            edge["surface_anteile"],
            "68 % paving_stones (crossing / cycleway_adjoining); 32 % asphalt (cycleway_adjoining)",
        )

    def test_category_like_fuehr(self):
        # Straße überwiegt: Mischverkehr, wie „Mischverkehr mit motorisiertem Verkehr“ in Berlin
        edge = aggregate([
            (80, {"routing_category": "mixedTrafficMotor", "tilda_road": "residential", "tilda_width": "6.0"}),
            (20, {"routing_category": "cyclewayOnHighway_advisory", "tilda_road": "secondary", "tilda_width": "1.2"}),
        ])
        self.assertEqual(edge["category"], "mixedTrafficMotor")
        self.assertEqual(edge["road"], "residential")
        self.assertEqual(edge["category_anteile"], "80 % mixedTrafficMotor; 20 % cyclewayOnHighway_advisory")
        self.assertEqual(edge["width_anteile"], "20 % 1,20 m (cyclewayOnHighway_advisory); 80 % 6,00 m (mixedTrafficMotor)")
        # Kreuzung zählt nur, wenn es nichts anderes gibt
        edge = aggregate([
            (20, {"routing_category": "mixedTrafficFoot"}),
            (80, {"routing_category": "crossing"}),
        ])
        self.assertEqual(edge["category"], "mixedTrafficFoot")
        edge = aggregate([(10, {"routing_category": "crossing"}), (5, {"routing_category": "crossing"})])
        self.assertEqual(edge["category"], "crossing")

    def test_missing_ways_count_like_keine_radinfrastruktur(self):
        edge = aggregate([
            (90, {"routing_category": None}),
            (10, {"routing_category": "mixedTrafficFoot", "tilda_road": "footway"}),
        ])
        self.assertIsNone(edge["category"])
        self.assertEqual(edge["category_anteile"], "90 % ohne Wert; 10 % mixedTrafficFoot")
        edge = aggregate([
            (40, {"routing_category": None}),
            (60, {"routing_category": "mixedTrafficFoot", "tilda_road": "footway"}),
        ])
        self.assertEqual(edge["category"], "mixedTrafficFoot")

    def test_aggregation_without_helper_columns(self):
        gdf = segments([(10, {"routing_category": "crossing"}), (5, {"routing_category": "cycleway_adjoining"})])
        gdf = gdf.rename(columns={src: a for a, src in agg.TILDA_SOURCE_COLUMNS.items()})
        self.assertEqual(agg.aggregate_edge_group_tilda(gdf)["category"], "cycleway_adjoining")

    def test_length_rounded_to_10_cm(self):
        # Länge in Metern auf 10 cm gerundet: 12,34 + 7,77 = 20,11 m -> 20,1; 3,26 + 0,6 = 3,86 m -> 3,9
        edge = aggregate([(12.34, {"routing_category": "crossing"}), (7.77, {"routing_category": "crossing"})])
        self.assertEqual(edge["Länge"], 20.1)
        edge = aggregate([(3.26, {"routing_category": "crossing"}), (0.6, {"routing_category": "crossing"})])
        self.assertEqual(edge["Länge"], 3.9)

    def test_segment_without_way_stays_empty(self):
        edge = aggregate([(10, {"routing_category": None, "tilda_width": None, "tilda_id": None})])
        self.assertIsNone(edge["category"])
        self.assertIsNone(edge["width"])
        self.assertEqual(edge["category_anteile"], "100 % ohne Wert")
        self.assertNotIn("tilda_link", edge)



class ZustandNachOsmTest(unittest.TestCase):
    """Attribut 23 „Zustand nach OSM“ (`zustand_nach_osm`, im Matching `tilda_smoothness`), Schema infravelo."""

    def test_longest_section_without_crossings(self):
        edge = agg.aggregate_edge_group(segments([
            (60, {"fuehr": "Radweg", "zustand_nach_osm": "good", "tilda_smoothness_source": "tag"}),
            (40, {"fuehr": "Radweg", "zustand_nach_osm": "bad", "tilda_smoothness_source": "surface_to_smoothness"}),
            (200, {"fuehr": "Kreuzungsweg", "zustand_nach_osm": "excellent", "tilda_smoothness_source": "tag"}),
        ]))
        self.assertEqual(edge["zustand_nach_osm"], "good")
        self.assertIn("zustand_nach_osm_anteile", edge)
        self.assertNotIn("tilda_smoothness", edge)
        # tilda_smoothness_source bleibt eine `;`-Liste wie die übrigen tilda_*-Spalten
        self.assertEqual(edge["tilda_smoothness_source"], "surface_to_smoothness;tag")

    def test_tie_takes_worse(self):
        edge = agg.aggregate_edge_group(segments([
            (50, {"fuehr": "Radweg", "zustand_nach_osm": "good"}),
            (50, {"fuehr": "Radweg", "zustand_nach_osm": "bad"}),
        ]))
        self.assertEqual(edge["zustand_nach_osm"], "bad")

    def test_conversion_renames_matching_column(self):
        import start_bikelane_conversion as conversion
        self.assertEqual(conversion.OUTPUT_RENAMES, {"tilda_smoothness": "zustand_nach_osm"})


class RadverkehrsnetzTest(unittest.TestCase):
    """Netzklasse: Klasse mit dem größten Längenanteil und radverkehrsnetz_anteile, in beiden Schemas."""
    ROWS = [(30, {"fuehr": "Radweg", "radverkehrsnetz": "Radvorrangnetz"}),
            (70, {"fuehr": "Radweg", "radverkehrsnetz": "Radergänzungsnetz"})]

    def test_infravelo(self):
        edge = agg.aggregate_edge_group(segments(self.ROWS))
        self.assertEqual(edge["radverkehrsnetz"], "Radergänzungsnetz")
        self.assertEqual(edge["radverkehrsnetz_anteile"], "70 % Radergänzungsnetz; 30 % Radvorrangnetz")

    def test_einzelsegment(self):
        edge = agg.aggregate_edge_group(segments(self.ROWS[:1]))
        self.assertEqual(edge["radverkehrsnetz"], "Radvorrangnetz")
        self.assertEqual(edge["radverkehrsnetz_anteile"], "100 % Radvorrangnetz")

    def test_tilda(self):
        edge = aggregate([(30, {"routing_category": "cycleway", "radverkehrsnetz": "Radvorrangnetz"}),
                          (70, {"routing_category": "cycleway", "radverkehrsnetz": "Radergänzungsnetz"})])
        self.assertEqual(edge["radverkehrsnetz"], "Radergänzungsnetz")


class AusgabeTest(unittest.TestCase):
    """Datensatz C hat wie B einen Layer mit beiden Richtungen; alte Dateien mit zwei Layern bleiben lesbar."""

    def edges(self):
        gdf = gpd.GeoDataFrame(
            {"element_nr": ["1", "1", "2"], "ri": [0, 1, 0]},
            geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (0, 0)]), LineString([(0, 5), (8, 5)])],
            crs=25833)
        return agg.add_afid_column(gdf)

    def test_one_layer_with_both_directions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/aggregated_rvn_final.gpkg"
            # Eine alte Datei mit zwei Layern wird ganz ersetzt
            self.edges().to_file(path, layer="hinrichtung", driver="GPKG")
            agg.write_output(self.edges(), path)
            self.assertEqual(list(pyogrio.list_layers(path)[:, 0]), ["aggregated_rvn_final"])
            gdf = gpd.read_file(path)
            self.assertEqual(sorted(gdf["ri"]), [0, 0, 1])
            self.assertEqual(list(gdf["afid"]), [1, 2, 3])

    def test_read_old_two_layer_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/alt.gpkg"
            edges = self.edges()
            edges[edges["ri"] == 0].to_file(path, layer="hinrichtung", driver="GPKG")
            edges[edges["ri"] == 1].to_file(path, layer="gegenrichtung", driver="GPKG", mode="a")
            self.assertEqual(sorted(read_datensatz_c(path)["ri"]), [0, 0, 1])


if __name__ == "__main__":
    unittest.main()
