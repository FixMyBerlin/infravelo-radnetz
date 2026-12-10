#!/usr/bin/env python3
"""Tests for netzstaende/kanten_historie.py: .venv/bin/python netzstaende/test_kanten_historie.py"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kanten_historie as kh  # noqa: E402


def frame(rows):
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=kh.CRS)


class MatchGoneTest(unittest.TestCase):
    def test_relations(self):
        old = frame([
            {"element_nr": "1_2.01", "geometry": LineString([(0, 0), (100, 0)])},      # turned: renamed
            {"element_nr": "3_4.01", "geometry": LineString([(0, 50), (100, 50)])},    # split in two
            {"element_nr": "5_6.01", "geometry": LineString([(0, 100), (100, 100)])},  # removed
            {"element_nr": "7_8.01", "geometry": LineString([(0, 150), (40, 150)])},   # joined to a longer line
        ])
        new = frame([
            {"element_nr": "2_1.01", "geometry": LineString([(100, 0.5), (0, 0.5)])},
            {"element_nr": "3_9.01", "geometry": LineString([(0, 50), (60, 50)])},
            {"element_nr": "9_4.01", "geometry": LineString([(60, 50), (100, 50)])},
            {"element_nr": "7_10.01", "geometry": LineString([(0, 150), (200, 150)])},
        ])
        gone = {"1_2.01", "3_4.01", "5_6.01", "7_8.01"}
        result = kh.match_gone(old, new, gone, set(new["element_nr"]))
        self.assertEqual(result["1_2.01"]["beziehung"], kh.UMBENANNT)
        self.assertEqual(result["1_2.01"]["nachfolger"], ["2_1.01"])
        self.assertEqual(result["3_4.01"]["beziehung"], kh.GETEILT)
        self.assertEqual(result["3_4.01"]["nachfolger"], ["3_9.01", "9_4.01"])
        self.assertEqual(result["5_6.01"]["beziehung"], kh.ENTFERNT)
        self.assertEqual(result["7_8.01"]["beziehung"], kh.ZUSAMMENGELEGT)


class HistoryTest(unittest.TestCase):
    history = {
        "11_12.01": {"element_nr": "11_12.01", "im_netz_bis": "2026-12-08", "beziehung": "umbenannt", "nachfolger": "12_11.01"},
        "12_11.01": {"element_nr": "12_11.01", "im_netz_bis": "", "beziehung": "", "nachfolger": ""},
        "13_14.01": {"element_nr": "13_14.01", "im_netz_bis": "2026-12-08", "beziehung": "geteilt",
                   "nachfolger": "13_15.01; 15_14.01"},
    }

    def test_successors(self):
        self.assertEqual(kh.renamed_to(self.history, "11_12.01"), "12_11.01")
        self.assertIsNone(kh.renamed_to(self.history, "13_14.01"))
        self.assertEqual(kh.successors(self.history, "13_14.01"), ("geteilt", ["13_15.01", "15_14.01"]))
        self.assertEqual(kh.successors(self.history, "12_11.01"), ("", []))

    def test_translate_entries_in_memory(self):
        entries = [{"id": "berlin:korrektur:11_12.01", "data": {"kante": {"art": "ren", "ref": "11_12.01"}}},
                   {"id": "berlin:parallel:x", "data": {"kanten": ["ren:13_14.01"]}}]
        translated, changes = kh.translate_entries(entries, self.history, {"12_11.01", "13_15.01", "15_14.01"})
        self.assertEqual(translated[0]["data"]["kante"]["ref"], "12_11.01")
        self.assertEqual(translated[1]["data"]["kanten"], ["ren:13_14.01"])
        self.assertEqual(entries[0]["data"]["kante"]["ref"], "11_12.01")
        self.assertEqual(changes, [("berlin:korrektur:11_12.01", "11_12.01", "12_11.01")])


if __name__ == "__main__":
    unittest.main()
