#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for helpers/knotenpunkte.py: which node list the processing reads.

    .venv/bin/python processing/test_knotenpunkte.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import Point

sys.path.append(str(Path(__file__).resolve().parent))

from helpers import knotenpunkte as kp  # noqa: E402


class KnotenpunktePfadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.gesamt = self.dir / "knotenpunkte_gesamt.gpkg"
        self.abgabe = self.dir / "knotenpunkte_abgabe.gpkg"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, mtime, values=(0, 1, None)):
        frame = gpd.GeoDataFrame({"KP_Nichtbetrachten": list(values)},
                                 geometry=[Point(392000 + i, 5815000) for i in range(len(values))], crs="EPSG:4326")
        frame.to_file(path, driver="GPKG")
        os.utime(path, (mtime, mtime))

    def test_abgabe_wins_when_not_older(self):
        self.write(self.gesamt, 1000)
        self.write(self.abgabe, 2000)
        self.assertEqual(kp.knotenpunkte_pfad(self.gesamt, self.abgabe), self.abgabe)

    def test_abgabe_wins_even_when_older(self):
        """Only abgabe has the ratings of the app; gesamt has them for the nodes of 2025 only."""
        self.write(self.gesamt, 2000)
        self.write(self.abgabe, 1000)
        self.assertEqual(kp.knotenpunkte_pfad(self.gesamt, self.abgabe), self.abgabe)

    def test_gesamt_without_abgabe(self):
        self.write(self.gesamt, 1000)
        self.assertEqual(kp.knotenpunkte_pfad(self.gesamt, self.abgabe), self.gesamt)

    def test_stops_without_any_node_list(self):
        with self.assertRaises(SystemExit):
            kp.knotenpunkte_pfad(self.gesamt, self.abgabe)

    def test_load_reprojects(self):
        self.write(self.gesamt, 1000)
        nodes = kp.load_knotenpunkte(self.gesamt)
        self.assertEqual(nodes.crs.to_epsg(), kp.DEFAULT_CRS)
        self.assertEqual(int((nodes["KP_Nichtbetrachten"] == 0).sum()), 1)


if __name__ == "__main__":
    unittest.main()
