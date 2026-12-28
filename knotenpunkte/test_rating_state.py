#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for the state of the node file for the Knotenpunkt app (build_knotenpunkte.write_rating_state).

    .venv/bin/python knotenpunkte/test_rating_state.py
"""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parent))

import build_knotenpunkte as bk  # noqa: E402
import geopandas as gpd  # noqa: E402
from shapely.geometry import LineString, Point  # noqa: E402


def feature(node_id, x=13.4):
    return {"type": "Feature", "properties": {"Knotenpunkt‐ID": node_id}, "geometry": {"type": "Point", "coordinates": [x, 52.5]}}


class RatingStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        self.geojson, self.state = folder / "bewerten.geojson", folder / "stand.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, features):
        self.geojson.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")

    def run_at(self, hour):
        return bk.write_rating_state(self.geojson, self.state, now=datetime(2026, 12, 1, hour, tzinfo=timezone.utc))

    def test_same_nodes_keep_the_state_and_its_time(self):
        self.write([feature("1"), feature("2")])
        first = self.run_at(8)
        self.state.write_text(json.dumps(first), encoding="utf-8")  # released
        self.write([feature("1"), feature("2")])
        second = self.run_at(9)
        self.assertEqual(first, second)
        metadata = json.loads(self.geojson.read_text(encoding="utf-8"))["metadata"]
        self.assertEqual((metadata["stand"], metadata["generated_at"]), (first["stand"], "2026-12-01T08:00:00+00:00"))

    def test_changed_nodes_get_a_new_state(self):
        self.write([feature("1")])
        first = self.run_at(8)
        self.write([feature("1", x=13.5)])
        second = self.run_at(9)
        self.assertNotEqual(first["stand"], second["stand"])
        self.assertEqual(second["generated_at"], "2026-12-01T09:00:00+00:00")
        self.assertFalse(self.state.exists())  # only the release writes it


class SeparatedNodeTest(unittest.TestCase):
    """Two nodes at one place: a person separated the edges of 0012, the lower ones end at 0098."""

    def setUp(self):
        place = Point(391100, 5820000)
        self.nodes = gpd.GeoDataFrame({bk.vk.ID_COLUMN: ["0012", "0098"], "herkunft": ["2025", "trennung"]},
                                      geometry=[place, place], crs=bk.CRS)

        def edge(von, bis, start, end, rvn, hvs):
            return {"von_knoten": von, "bis_knoten": bis, "radverkehrsnetz": rvn, "hauptverkehrsstrasse": hvs,
                    "netz_quellen": "radverkehrsnetz", "geometry": LineString([start, end])}
        self.network = gpd.GeoDataFrame([
            edge("1", "0098", (391000, 5820000), (391100, 5820000), bk.ren.RVN_KEIN, "ja"),
            edge("0098", "2", (391100, 5820000), (391200, 5820000), bk.ren.RVN_KEIN, "ja"),
            edge("3", "0012", (391100, 5819900), (391100, 5820000), "Radvorrangnetz", "nein"),
            edge("0012", "4", (391100, 5820000), (391100, 5820100), "Radvorrangnetz", "nein"),
        ], geometry="geometry", crs=bk.CRS)

    def test_each_node_has_the_attributes_of_its_own_edges(self):
        with mock.patch.object(bk.vk, "read_active", return_value=self.nodes):
            nodes = bk.virtual_nodes(self.network).set_index(bk.NODE_ID)
        self.assertEqual(list(nodes["anzahl_kanten"]), [2, 2])
        self.assertEqual(list(nodes["KP_HVS"]), [False, True])
        self.assertEqual(list(nodes["radverkehrsnetz"]), ["Radvorrangnetz", bk.ren.RVN_KEIN])

    def test_the_rating_of_2025_belongs_to_the_node_above(self):
        nodes = self.nodes.rename(columns={bk.vk.ID_COLUMN: bk.NODE_ID}).iloc[::-1].reset_index(drop=True)
        delivered = gpd.GeoDataFrame({"node_id": ["V1"]}, geometry=[Point(391100, 5820000)], crs=bk.CRS)
        match = bk.match_2025(nodes, delivered)
        self.assertEqual(list(match.notna()), [False, True])


if __name__ == "__main__":
    unittest.main()
