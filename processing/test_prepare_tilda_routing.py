#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für Führung, Breite und Tempo in scripts/prepare_tilda_routing.py (synthetische Zeilen).

    .venv/bin/python processing/test_prepare_tilda_routing.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import geopandas as gpd  # noqa: E402
from shapely.geometry import LineString  # noqa: E402

import prepare_tilda_routing as ptr  # noqa: E402

SONSTIGE = "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"


class DetermineBreite(unittest.TestCase):
    def test_width_of_a_path(self):
        self.assertEqual(ptr.determine_breite({"road": "footway", "width": "2.5"}, SONSTIGE), 2.5)

    def test_width_effective_wins(self):
        row = {"road": "footway", "width": "3", "width_effective": "2.2"}
        self.assertEqual(ptr.determine_breite(row, SONSTIGE), 2.2)

    def test_kreuzungsweg_keeps_its_width(self):
        row = {"road": "cycleway_crossing", "width": "1.2"}
        self.assertEqual(ptr.determine_breite(row, "Kreuzungsweg"), 1.2)

    def test_missing_road_and_width(self):
        self.assertIsNone(ptr.determine_breite({"width": float("nan")}, SONSTIGE))


class DetermineFuehrung(unittest.TestCase):
    def test_footway_crossing_of_paths_is_a_kreuzungsweg(self):
        for road in ("footway_crossing", "footway_cycleway_crossing"):
            with self.subTest(road=road):
                row = {"routing_category": "mixedTrafficFoot", "road": road}
                self.assertEqual(ptr.determine_fuehrung(row), "Kreuzungsweg")

    def test_crossing_category_is_a_kreuzungsweg(self):
        self.assertEqual(ptr.determine_fuehrung({"routing_category": "crossing", "road": "cycleway_crossing"}),
                         "Kreuzungsweg")

    def test_footway_is_sonstige_wege(self):
        self.assertEqual(ptr.determine_fuehrung({"routing_category": "mixedTrafficFoot", "road": "footway"}),
                         SONSTIGE)


CRS = "EPSG:25833"


class AddMaxspeedAttributes(unittest.TestCase):
    def test_road_keeps_its_conditional_speed_and_direction(self):
        roads = gpd.GeoDataFrame({
            "id": ["way/1"], "maxspeed": [50.0], "maxspeed_source": ["maxspeed_tag"],
            "maxspeed_conditional": [30.0], "maxspeed_conditional_category": ["direction"],
            "maxspeed_conditional_direction": ["backward"],
        }, geometry=[LineString([(0, 0), (100, 0)])], crs=CRS)
        out = ptr.add_maxspeed_attributes(roads, "streets").iloc[0]
        self.assertEqual((out["maxspeed"], out["maxspeed_conditional"]), ("50", "30"))
        self.assertEqual(out["maxspeed_conditional_category"], "direction")
        self.assertEqual(out["maxspeed_conditional_direction"], "backward")

    def test_bikelane_takes_the_conditional_speed_of_its_road(self):
        parent = gpd.GeoDataFrame({
            "id": ["way/1", "way/2"], "maxspeed_conditional": [50.0, 30.0],
            "maxspeed_conditional_category": ["night_and_weekend", "night"],
            "maxspeed_conditional_direction": [None, "forward"],
        }, geometry=[LineString([(0, 0), (100, 0)]), LineString([(0, 50), (100, 50)])], crs=CRS).set_index("id")
        lanes = gpd.GeoDataFrame({
            "id": ["way/1/cycleway/right", "way/2/cycleway/right", "way/2/cycleway/left", "way/3", "way/9"],
            "parent_maxspeed": [30.0, 50.0, 50.0, None, 50.0],
            "adjoining_maxspeed": [None, None, None, 50.0, None],
        }, geometry=[
            LineString([(0, -3), (100, -3)]),
            LineString([(0, 47), (100, 47)]),
            LineString([(100, 53), (0, 53)]),  # linke Seite gegen die Linie der Straße
            LineString([(0, -10), (100, -10)]),
            LineString([(0, 90), (100, 90)]),
        ], crs=CRS)
        out = ptr.add_maxspeed_attributes(lanes, "bikelanes", parent).set_index("id")
        self.assertEqual(out.loc["way/1/cycleway/right", "maxspeed_conditional"], "50")
        self.assertEqual(out.loc["way/1/cycleway/right", "maxspeed_conditional_category"], "night_and_weekend")
        self.assertIsNone(out.loc["way/1/cycleway/right", "maxspeed_conditional_direction"])
        self.assertEqual(out.loc["way/2/cycleway/right", "maxspeed_conditional_direction"], "forward")
        self.assertEqual(out.loc["way/2/cycleway/left", "maxspeed_conditional_direction"], "backward")
        # Radweg mit `adjoining_maxspeed` und Straße ohne zweites Tempo: leer
        self.assertIsNone(out.loc["way/3", "maxspeed_conditional_category"])
        self.assertEqual(out.loc["way/3", "maxspeed_source"], "adjoining_maxspeed")
        self.assertIsNone(out.loc["way/9", "maxspeed_conditional_category"])

    def test_same_direction(self):
        parent = LineString([(0, 0), (100, 0)])
        self.assertTrue(ptr.same_direction(LineString([(10, 3), (90, 3)]), parent))
        self.assertFalse(ptr.same_direction(LineString([(90, 3), (10, 3)]), parent))
        self.assertIsNone(ptr.same_direction(LineString([(50, 3), (50, 20)]), parent))


if __name__ == "__main__":
    unittest.main()
