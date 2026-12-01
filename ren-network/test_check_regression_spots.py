#!/usr/bin/env python3
"""Tests for check_regression_spots.py with small lines, and the fixture itself against the last step 1 output."""

import json
import sys
import unittest
from pathlib import Path

import geopandas as gpd
from pyproj import Transformer
from shapely.geometry import LineString

sys.path.append(str(Path(__file__).resolve().parent))
import check_regression_spots as spots  # noqa: E402

CRS = "EPSG:25833"
X0, Y0 = 390000.0, 5820000.0
TO_LNGLAT = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)


def line(*points):
    return LineString([(X0 + x, Y0 + y) for x, y in points])


def lnglat(*points):
    return [list(TO_LNGLAT.transform(X0 + x, Y0 + y)) for x, y in points]


def network(rows):
    return gpd.GeoDataFrame({"element_nr": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=CRS)


class CheckTest(unittest.TestCase):
    POINTS = ((0, 0), (40, 10), (80, 10), (120, 30))

    def fixture(self, **extra):
        return {"korrekturen": [{"ort": "Testort", "ref": "a_b.01", "original_coordinates": lnglat(*self.POINTS)}],
                **extra}

    def test_a_correction_that_fits(self):
        self.assertEqual(spots.check(network([("a_b.01", line(*self.POINTS))]), self.fixture()), [])

    def test_only_other_ends_still_fit(self):
        # Zehlendorf 0396: corrected when step 1 handed the edge over with its end on the node plus a 0.3 m hook point,
        # now step 1 hands it over without both
        fixture = {"korrekturen": [{"ort": "Testort", "ref": "a_b.01",
                                    "original_coordinates": lnglat((0, 0), (0.3, -0.2), *self.POINTS[1:])}]}
        net = network([("a_b.01", line((0.3, -0.2), *self.POINTS[1:]))])
        self.assertEqual(spots.check(net, fixture), [])

    def test_another_point_in_the_middle_fails(self):
        net = network([("a_b.01", line((0, 0), (40, 10), (60, 14), (80, 10), (120, 30)))])
        failures = spots.check(net, self.fixture())
        self.assertEqual(len(failures), 1)
        self.assertIn("5 statt 4 Stützpunkte", failures[0])

    def test_a_missing_edge_fails(self):
        self.assertIn("fehlt", spots.check(network([("x_y.01", line(*self.POINTS))]), self.fixture())[0])

    def test_hook_fails(self):
        fixture = {"ohne_haken": [{"ort": "Buch", "element_nr": ["a_b.01"]}]}
        hook = network([("a_b.01", line((0, 0), (0, 9.5), (60, 9.5), (120, 9.5)))])
        straight = network([("a_b.01", line((0, 0), (60, 9.5), (120, 9.5)))])
        self.assertEqual(len(spots.check(hook, fixture)), 1)
        self.assertEqual(spots.check(straight, fixture), [])

    def test_connected_end(self):
        fixture = {"angeschlossen": [{"ort": "Hellersdorf", "kante": "c_n.01", "knoten": "n", "an": "a_b.01",
                                      "oder_vorhanden": "n_b.01"}]}
        owner = ("a_b.01", line((0, 0), (0, 200)))
        loose = network([owner, ("c_n.01", line((60, 80), (1.8, 80)))])
        on = network([owner, ("c_n.01", line((60, 80), (0, 80)))])
        not_merged = network([owner, ("c_n.01", line((60, 80), (1.8, 80))), ("n_b.01", line((1.8, 80), (0, 200)))])
        self.assertEqual(len(spots.check(loose, fixture)), 1)
        self.assertEqual(spots.check(on, fixture), [])
        self.assertEqual(spots.check(not_merged, fixture), [])

    def test_refresh_takes_the_line_of_the_kv(self):
        fixture = self.fixture()
        new = lnglat((0, 0), (120, 30))
        entries = [{"id": "berlin:korrektur:a", "updated_at": "2026-12-02",
                    "data": {"kind": "edge_correction", "kante": {"ref": "a_b.01"}, "original_coordinates": new}}]
        self.assertEqual(spots.refresh(fixture, entries), ["a_b.01"])
        self.assertEqual(fixture["korrekturen"][0]["original_coordinates"], new)


class FixtureTest(unittest.TestCase):
    """The fixture against the last output of step 1, if there is one."""

    def test_the_last_step_1_output_passes(self):
        if not spots.ROH_PATH.exists():
            self.skipTest("no ren_netz_roh.gpkg")
        fixture = json.loads(spots.SPOTS_PATH.read_text(encoding="utf-8"))
        fixture["knicke_schritt1_max"] = None  # needs every source network; 1_build_ren_netz.sh checks it
        self.assertEqual(spots.check(gpd.read_file(spots.ROH_PATH).to_crs(CRS), fixture), [])


if __name__ == "__main__":
    unittest.main()
