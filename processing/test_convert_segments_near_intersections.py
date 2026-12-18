#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for helpers/convert_segments_near_intersections.py: which nodes count when short segments become
"Kreuzungsweg (Konvertiert)". Every node counts except KP_Nichtbetrachten = 1; a node not yet surveyed (empty) counts too.

    .venv/bin/python processing/test_convert_segments_near_intersections.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point

sys.path.append(str(Path(__file__).resolve().parent))

from helpers.convert_segments_near_intersections import (betrachtete_knoten_maske,  # noqa: E402
                                                         convert_segments_near_intersections)

CRS = "EPSG:25833"
LABEL = "Kreuzungsweg (Konvertiert)"


def segments(count):
    """`count` short Radwege, each 10 m long and 1 km apart (so each one lies at its own node only)."""
    return gpd.GeoDataFrame(
        {"fuehr": ["Radweg"] * count},
        geometry=[LineString([(1000 * i, 0), (1000 * i + 10, 0)]) for i in range(count)], crs=CRS)


def nodes(values):
    """One node at the middle of each segment, with the given KP_Nichtbetrachten values."""
    return gpd.GeoDataFrame(
        {"KP_Nichtbetrachten": values},
        geometry=[Point(1000 * i + 5, 0) for i in range(len(values))], crs=CRS)


class BetrachteteKnotenMaskeTest(unittest.TestCase):
    def test_every_empty_form_counts(self):
        for values in ([0, 1, None], pd.Series([0, 1, None], dtype="Int64"), [0.0, 1.0, float("nan")],
                       pd.Series([0, 1, pd.NA], dtype="Int64"), ["0", "1", ""]):
            with self.subTest(values=values):
                self.assertEqual(list(betrachtete_knoten_maske(values)), [True, False, True])


class ConvertNearIntersectionsTest(unittest.TestCase):
    def setUp(self):
        # the function writes output/knotenpunkte/ relative to the working directory
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.getcwd()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def run_conversion(self, values):
        result = convert_segments_near_intersections(segments(len(values)), nodes(values))
        return list(result["fuehr"])

    def test_zero_and_empty_convert_one_does_not(self):
        self.assertEqual(self.run_conversion([0, 1, None]), [LABEL, "Radweg", LABEL])

    def test_empty_as_integer_with_missing_value(self):
        self.assertEqual(self.run_conversion(pd.Series([0, 1, pd.NA], dtype="Int64")), [LABEL, "Radweg", LABEL])

    def test_only_empty_values(self):
        self.assertEqual(self.run_conversion([None, None]), [LABEL, LABEL])


if __name__ == "__main__":
    unittest.main()
