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

sys.path.append(str(Path(__file__).resolve().parent))

import build_knotenpunkte as bk  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
