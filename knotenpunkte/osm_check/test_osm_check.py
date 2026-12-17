#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for the rules of osm_check/ (no network, no OSM extract; needs `osmium` for the import).

    .venv/bin/python knotenpunkte/osm_check/test_osm_check.py
"""

import sys
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

import geopandas as gpd  # noqa: E402
import pandas as pd  # noqa: E402
from build_lsa_check import group, largest_gap  # noqa: E402
from compare_attributes import crossing_verdict, source_verdict  # noqa: E402
from osm_features import is_bike_crossing, is_marked, is_middle_lane, is_red  # noqa: E402
from rated_nodes import NODE_ID, RATING_FIELDS, with_ratings  # noqa: E402
from shapely.geometry import Point  # noqa: E402


class Tags(unittest.TestCase):
    def test_marking_and_colour(self):
        self.assertTrue(is_marked({"crossing:markings": "dashes"}))
        self.assertFalse(is_marked({"crossing:markings": "no"}))
        self.assertIsNone(is_marked({"crossing": "traffic_signals"}))
        self.assertTrue(is_red({"surface:colour": "red"}))
        self.assertIsNone(is_red({}))

    def test_crossing_and_middle_lane(self):
        self.assertTrue(is_bike_crossing({"highway": "cycleway", "cycleway": "crossing"}))
        self.assertFalse(is_bike_crossing({"highway": "footway", "footway": "crossing"}))
        self.assertTrue(is_middle_lane({"cycleway:lanes": "none|lane|none"}))
        self.assertFalse(is_middle_lane({"cycleway:lanes": "none|none|lane"}))


class Verdicts(unittest.TestCase):
    def test_crossings(self):
        self.assertEqual(crossing_verdict("keine", 1, 0, 5), "contradicts")
        self.assertEqual(crossing_verdict("keine", 0, 2, 0), "agrees")
        self.assertEqual(crossing_verdict("gänzlich", 0, 2, 0), "contradicts")
        self.assertEqual(crossing_verdict("gänzlich", 0, 2, 1), "unknown")

    def test_source(self):
        self.assertEqual(source_verdict(0, True), "contradicts")
        self.assertEqual(source_verdict(1, None), "unknown")
        self.assertEqual(source_verdict(None, True), "unknown")


class LsaGroups(unittest.TestCase):
    def test_groups(self):
        #        rated skipped advanced osm opendata around
        cases = [(0, False, False, True, True, True, "A"), (0, False, True, False, False, False, "A-vorgez"),
                 (1, False, False, False, False, False, "B"), (1, True, False, True, True, True, "C"),
                 (0, False, False, True, True, False, "D"), (0, False, False, True, False, False, "E"),
                 (1, False, False, True, False, False, None), (0, True, False, False, False, False, None)]
        for *values, expected in cases:
            self.assertEqual(group(*values), expected, values)

    def test_largest_gap(self):
        node = Point(0, 0)
        self.assertEqual(largest_gap(node, [Point(1, 0)]), 360)
        self.assertAlmostEqual(largest_gap(node, [Point(1, 0), Point(-1, 0)]), 180)


class Ratings(unittest.TestCase):
    def test_app_wins_over_2025(self):
        old = {field: None for field in RATING_FIELDS} | {"LSA_KP": 0, "KP_Nichtbetrachten": 0}
        nodes = gpd.GeoDataFrame([{**old, NODE_ID: i, "bearbeitet_2025": b} for i, b in
                                  (("1", "ja"), ("2", "ja"), ("3", "nein"))], geometry=[Point(0, 0)] * 3)
        app = pd.DataFrame([{**old, "LSA_KP": 1, "dataset": "berlin"}], index=["2"])
        result = with_ratings(nodes, app)
        self.assertEqual(result["rated"].tolist(), ["2025", "2026", None])
        self.assertEqual(result["LSA_KP"].tolist(), [0, 1, 0])


if __name__ == "__main__":
    unittest.main()
