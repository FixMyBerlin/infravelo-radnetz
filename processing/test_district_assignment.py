#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test for the district extensions (data/build_district_extensions.py) and the district assignment with
Bezirksnummer_hinweis (helpers/district_assignment.py), on two synthetic square districts in a temporary directory.

    .venv/bin/python processing/test_district_assignment.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, Point, box

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "processing"))
sys.path.insert(0, str(ROOT / "data"))
sys.path.insert(0, str(ROOT / "knotenpunkte"))
import build_district_extensions as bde  # noqa: E402
from helpers.district_assignment import (EXTENSIONS_FILE, assign_district_to_points,  # noqa: E402
                                         assign_district_with_note, edge_note,
                                         add_segment_districts_outside, format_distance)

CRS = "EPSG:25833"
RING_M = 500


def districts():
    """West (gem 001) and east (gem 002), each 1 km x 1 km, side by side."""
    return gpd.GeoDataFrame({"gem": ["001", "002"], "name": ["West", "Ost"]},
                            geometry=[box(0, 0, 1000, 1000), box(1000, 0, 2000, 1000)], crs=CRS)


class DistrictExtensionsTest(unittest.TestCase):
    def setUp(self):
        self.districts = districts()
        self.extensions = bde.build(self.districts, ring_m=RING_M)

    def test_valid(self):
        bde.check(self.districts, self.extensions, ring_m=RING_M)  # stops on overlap, gap or split district

    def test_ring_goes_to_nearest_district(self):
        west, east = self.extensions.geometry
        self.assertTrue(west.contains(Point(-200, 500)))
        self.assertTrue(west.contains(Point(400, -300)))
        self.assertTrue(east.contains(Point(2200, 500)))
        self.assertTrue(east.contains(Point(1600, 1300)))

    def test_only_outside_berlin(self):
        """The file holds no inner boundaries: the areas end at the Berlin boundary."""
        self.assertEqual(list(self.extensions.columns), ["gem", "name", "geometry"])
        self.assertAlmostEqual(self.extensions.intersection(box(0, 0, 2000, 1000)).area.sum(), 0, delta=1)


class NoteTextTest(unittest.TestCase):
    def test_format_distance(self):
        self.assertEqual(format_distance(849.6), "850 m")
        self.assertEqual(format_distance(5148), "5,1 km")

    def test_edge_note(self):
        self.assertEqual(edge_note(5100, 5148), "außerhalb der Bezirksgrenze (5,1 km, 99 %)")
        self.assertEqual(edge_note(20, 100), "außerhalb der Bezirksgrenze (20 m, 20 %)")
        self.assertIsNone(edge_note(9, 100))  # below 10 %
        self.assertIsNone(edge_note(0, 0))


class AssignDistrictTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "Berlin Bezirke.gpkg"
        official = districts()
        official.to_file(cls.path, driver="GPKG")
        bde.build(official, ring_m=RING_M).to_file(Path(cls.tmp.name) / EXTENSIONS_FILE, driver="GPKG")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def assign(self, lines, column="Bezirksnummer"):
        edges = gpd.GeoDataFrame({"id": range(len(lines))}, geometry=lines, crs=CRS)
        return assign_district_with_note(edges, str(self.path), CRS, column)

    def test_inside(self):
        result = self.assign([LineString([(100, 500), (900, 500)]), LineString([(1100, 500), (1900, 500)])])
        self.assertEqual(result["Bezirksnummer"].tolist(), ["01", "02"])
        self.assertTrue(result["Bezirksnummer_hinweis"].isna().all())

    def test_entirely_outside_gets_district_of_extension(self):
        """The case that had no district before: an edge just outside the boundary (Mauerradweg south of Neukölln)."""
        result = self.assign([LineString([(1200, -50), (1800, -50)])])
        self.assertEqual(result["Bezirksnummer"].tolist(), ["02"])
        self.assertEqual(result["Bezirksnummer_hinweis"].tolist(), ["außerhalb der Bezirksgrenze (600 m, 100 %)"])

    def test_partly_outside_keeps_official_district(self):
        result = self.assign([LineString([(1500, 900), (1500, 1400)])])
        self.assertEqual(result["Bezirksnummer"].tolist(), ["02"])
        self.assertEqual(result["Bezirksnummer_hinweis"].tolist(), ["außerhalb der Bezirksgrenze (400 m, 80 %)"])

    def test_little_outside_has_no_note(self):
        result = self.assign([LineString([(500, 950), (500, 1005)])])
        self.assertEqual(result["Bezirksnummer"].tolist(), ["01"])
        self.assertTrue(result["Bezirksnummer_hinweis"].isna().all())

    def test_column_name(self):
        result = self.assign([LineString([(100, 1050), (900, 1050)])], column="bezirksnummer")
        self.assertEqual(result["bezirksnummer"].tolist(), ["01"])
        self.assertTrue(result["bezirksnummer_hinweis"].notna().all())
        self.assertNotIn("Bezirksnummer", result.columns)

    def test_segments_outside_get_district_of_edge(self):
        """Datensatz B: a section without district (midpoint outside) gets the district of its whole edge, all
        sections of an edge partly outside get the note of the edge, as in C; sections with a district keep it."""
        segments = gpd.GeoDataFrame(
            {"element_nr": ["a", "a", "b", "c"], "ri": 0, "Bezirksnummer": ["01", None, None, "02"]},
            geometry=[LineString([(100, 500), (900, 500)]), LineString([(900, 500), (900, 1300)]),
                      LineString([(1200, -50), (1800, -50)]), LineString([(1100, 500), (1900, 500)])], crs=CRS)
        result = add_segment_districts_outside(segments, str(self.path))
        self.assertEqual(result["Bezirksnummer"].tolist(), ["01", "01", "02", "02"])
        self.assertEqual(result["Bezirksnummer_hinweis"].tolist(),
                         ["außerhalb der Bezirksgrenze (300 m, 19 %)"] * 2
                         + ["außerhalb der Bezirksgrenze (600 m, 100 %)", None])
        self.assertEqual(list(result.columns[:4]), ["element_nr", "ri", "Bezirksnummer", "Bezirksnummer_hinweis"])

    def test_points(self):
        """Nodes (knotenpunkte/build_knotenpunkte.py, virtuelle_knoten.gpkg): note with the distance outside."""
        nodes = gpd.GeoDataFrame({"id": [1, 2, 3]}, geometry=[Point(500, 500), Point(1000, 1000), Point(1500, -120)],
                                 crs=CRS)
        result = assign_district_to_points(nodes, str(self.path))
        self.assertEqual(result["Bezirksnummer"].tolist()[0], "01")
        self.assertIn(result["Bezirksnummer"].tolist()[1], ("01", "02"))  # on the shared corner
        self.assertEqual(result["Bezirksnummer"].tolist()[2], "02")
        self.assertEqual(result["Bezirksnummer_hinweis"].tolist(), [None, None, "außerhalb der Bezirksgrenze (120 m)"])

    def test_knotenpunkte(self):
        import build_knotenpunkte as kp
        nodes = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(-30, 500)], crs=CRS)
        result = kp.add_district(nodes, self.path)
        self.assertEqual(result["Bezirksnummer"].tolist(), ["01"])
        self.assertEqual(result[kp.DISTRICT_NOTE_COLUMN].tolist(), ["außerhalb der Bezirksgrenze (30 m)"])


if __name__ == "__main__":
    unittest.main()
