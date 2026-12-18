#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for scripts/diff_deliveries.py: the columns compared besides the eight basic attributes (verkehrsri,
zustand_nach_osm, tempolimit_nach_osm), on one synthetic 100 m edge in a temporary directory.

    .venv/bin/python processing/test_diff_deliveries.py
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import diff_deliveries as dd  # noqa: E402

BASE = {"element_nr": "1", "ri": 0, "fuehr": "Radweg", "pflicht": "ja", "breite": 2.0, "ofm": "Asphalt", "farbe": "nein",
        "protek": "keine", "trennstreifen": "entfällt", "nutz_beschr": "keine"}


class DiffDeliveriesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, properties):
        line = gpd.GeoSeries([LineString([(392000, 5815000), (392100, 5815000)])], crs="EPSG:25833").to_crs("EPSG:4326")[0]
        feature = {"type": "Feature", "properties": properties, "geometry": line.__geo_interface__}
        path = self.dir / name
        path.write_text(json.dumps({"type": "FeatureCollection", "features": [feature]}), encoding="utf-8")
        return path

    def run_diff(self, props_a, props_b):
        a, b = self.write("a.geojson", props_a), self.write("b.geojson", props_b)
        out = self.dir / "out.geojson"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            dd.main([str(a), str(b), str(out), "--label-a", "a", "--label-b", "b"])
        features = json.loads(out.read_text(encoding="utf-8"))["features"]
        return [f["properties"] for f in features], buffer.getvalue()

    def test_all_three_compared(self):
        old = {**BASE, "verkehrsri": "Einrichtungsverkehr", "zustand_nach_osm": "good", "tempolimit_nach_osm": 30}
        new = {**BASE, "verkehrsri": "Zweirichtungsverkehr", "zustand_nach_osm": "bad", "tempolimit_nach_osm": 50}
        found, output = self.run_diff(old, new)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["unterschied"], "Verkehrsrichtung: Einrichtungsverkehr → Zweirichtungsverkehr; "
                         "Zustand nach OSM: good → bad; Tempolimit nach OSM: 30 → 50")
        self.assertEqual((found[0]["zustand_nach_osm_a"], found[0]["zustand_nach_osm_b"]), ("good", "bad"))
        self.assertEqual((found[0]["tempolimit_nach_osm_a"], found[0]["tempolimit_nach_osm_b"]), ("30", "50"))
        self.assertNotIn("nicht verglichen", output)

    def test_speed_is_compared_as_number(self):
        same, _ = self.run_diff({**BASE, "tempolimit_nach_osm": 30}, {**BASE, "tempolimit_nach_osm": 30.0})
        self.assertEqual(same, [])
        empty, _ = self.run_diff({**BASE, "tempolimit_nach_osm": None}, {**BASE, "tempolimit_nach_osm": 30})
        self.assertEqual(empty[0]["unterschied"], "Tempolimit nach OSM: leer → 30")

    def test_column_missing_on_one_side_is_skipped_with_a_note(self):
        old = {**BASE, "verkehrsri": "Einrichtungsverkehr"}
        new = {**BASE, "verkehrsri": "Einrichtungsverkehr", "zustand_nach_osm": "bad", "tempolimit_nach_osm": 50}
        found, output = self.run_diff(old, new)
        self.assertEqual(found, [])
        self.assertIn("zustand_nach_osm nicht verglichen: fehlt in a", output)
        self.assertIn("tempolimit_nach_osm nicht verglichen: fehlt in a", output)
        self.assertNotIn("verkehrsri nicht verglichen", output)

    def test_names_cut_by_a_shapefile(self):
        old = {**BASE, "verkehrsri": "Einrichtungsverkehr", "zustand_na": "good", "tempolimit": 30}
        new = {**BASE, "verkehrsri": "Einrichtungsverkehr", "zustand_nach_osm": "bad", "tempolimit_nach_osm": 30}
        found, output = self.run_diff(old, new)
        self.assertEqual(found[0]["unterschied"], "Zustand nach OSM: good → bad")
        self.assertNotIn("nicht verglichen", output)

    def test_basic_attributes_still_compared_without_the_optional_columns(self):
        found, output = self.run_diff(BASE, {**BASE, "ofm": "Pflaster"})
        self.assertEqual(found[0]["unterschied"], "Oberfläche: Asphalt → Pflaster")
        self.assertEqual(output.count("nicht verglichen"), 3)


if __name__ == "__main__":
    unittest.main()
