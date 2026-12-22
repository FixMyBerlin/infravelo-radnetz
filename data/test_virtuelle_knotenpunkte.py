#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test for virtuelle_knotenpunkte.py (output file of step 3 and the old ids of 2025).

    .venv/bin/python data/test_virtuelle_knotenpunkte.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import Point

sys.path.append(str(Path(__file__).resolve().parent))

import virtuelle_knotenpunkte as vk  # noqa: E402


def frame(rows):
    columns = vk.COLUMNS + ["herkunft", "app_eintrag"]
    return gpd.GeoDataFrame([{**{c: None for c in columns}, **row} for row in rows],
                            geometry=[Point(392000 + i, 5815000) for i in range(len(rows))], crs=vk.CRS)


class VirtualNodesTest(unittest.TestCase):
    def test_old_ids_of_the_53_nodes(self):
        mapping = vk.old_to_new()
        self.assertEqual(vk.check_old_to_new(mapping), [])
        self.assertEqual(mapping["V1112"], "0001")

    def test_check_of_the_old_ids_finds_a_missing_and_a_double_number(self):
        mapping = vk.old_to_new()
        self.assertTrue(vk.check_old_to_new({old: new for old, new in mapping.items() if new != "0001"}))
        self.assertTrue(vk.check_old_to_new({**mapping, "V1112": "0002"}))

    def test_translate_element_nr(self):
        self.assertEqual(vk.translate_element_nr("V6475_V4789.01"), "0039_0022.01")
        self.assertEqual(vk.translate_element_nr("10000001_10000002.01"), "10000001_10000002.01")

    def test_read_active_without_output_says_run_step_3(self):
        with self.assertRaises(SystemExit) as raised:
            vk.read_all(vk.OUTPUT_PATH.with_name("does-not-exist.gpkg"))
        self.assertIn("does-not-exist", str(raised.exception))
        self.assertIn("step 3", vk.MISSING_OUTPUT_MESSAGE)

    def test_read_active_filters_deleted_and_checks_rules(self):
        rows = [{vk.ID_COLUMN: "0001", "ist_virtuell": 1, "status": "aktiv", "id_rvn_2025": "V1"},
                {vk.ID_COLUMN: "0054", "ist_virtuell": 1, "status": "geloescht", "geloescht_am": "2026-11-19",
                 "grund": "in der App gelöscht", "app_eintrag": "a"},
                {vk.ID_COLUMN: "0055", "ist_virtuell": 1, "status": "aktiv", "app_eintrag": "b"}]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "virtuelle_knoten.gpkg"
            frame(rows).to_file(path, layer=vk.LAYER, driver="GPKG")
            active = vk.read_active(path)
            self.assertEqual(list(active[vk.ID_COLUMN]), ["0001", "0055"])
            frame(rows + [{vk.ID_COLUMN: "0055", "ist_virtuell": 1, "status": "aktiv", "app_eintrag": "c"}]).to_file(
                path, layer=vk.LAYER, driver="GPKG")
            with self.assertRaises(ValueError):
                vk.read_active(path)


if __name__ == "__main__":
    unittest.main()
