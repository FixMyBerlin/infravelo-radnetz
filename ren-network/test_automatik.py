#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for moving an edge end onto its named node without a hook (auto_nodes.end_at_straight) and for the record of
that move (automatik.py).

    cd ren-network && ../.venv/bin/python -m unittest test_automatik
"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, MultiLineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_nodes as an  # noqa: E402
import automatik  # noqa: E402

CRS = "EPSG:25833"
X0, Y0 = 390000.0, 5820000.0


def at(x, y):
    return (X0 + x, Y0 + y)


class EndAtStraightTest(unittest.TestCase):
    def test_hook_is_straightened(self):
        # Like Alt-Buch: the line ends 10 m beside the node and runs on at a right angle
        line = LineString([at(0, 10), at(40, 10), at(80, 10)])
        plain = an.end_at(line, 0, Point(at(0, 0)))
        self.assertEqual(list(plain.coords)[:2], [at(0, 0), at(0, 10)])  # the 90° hook of end_at

        result, change = an.end_at_straight(line, 0, Point(at(0, 0)))
        self.assertEqual(list(result.coords), [at(0, 0), at(20, 10), at(40, 10), at(80, 10)])
        self.assertTrue(change["begradigt"])
        self.assertAlmostEqual(change["abstand_m"], 10.0)
        self.assertEqual(change["entfernt"], [at(0, 10)])
        self.assertEqual(change["eingefuegt"], at(20, 10))
        self.assertEqual(change["vorher"], [at(0, 10), at(20, 10)])
        self.assertEqual(change["nachher"], [at(0, 0), at(20, 10)])

    def test_old_point_near_the_join_is_kept(self):
        line = LineString([at(0, 10), at(22, 10), at(80, 10)])
        result, change = an.end_at_straight(line, 0, Point(at(0, 0)))
        self.assertEqual(list(result.coords), [at(0, 0), at(22, 10), at(80, 10)])
        self.assertIsNone(change["eingefuegt"])

    def test_end_side_and_straight_on(self):
        # The node lies ahead of the line: no hook, nothing straightened
        line = LineString([at(0, 0), at(50, 0)])
        result, change = an.end_at_straight(line, 1, Point(at(60, 0)))
        self.assertEqual(list(result.coords), [at(0, 0), at(50, 0), at(60, 0)])
        self.assertFalse(change["begradigt"])
        # A hook at the end of the line is straightened like one at its start
        line = LineString([at(0, 10), at(40, 10), at(80, 10)])
        result, change = an.end_at_straight(line, 1, Point(at(80, 0)))
        self.assertEqual(list(result.coords), [at(0, 10), at(40, 10), at(60, 10), at(80, 0)])
        self.assertTrue(change["begradigt"])

    def test_short_moves_stay_as_end_at(self):
        line = LineString([at(0, 0.3), at(40, 0.3)])
        result, change = an.end_at_straight(line, 0, Point(at(0, 0)))
        self.assertEqual(result, an.end_at(line, 0, Point(at(0, 0))))
        self.assertFalse(change["begradigt"])


class RecordTest(unittest.TestCase):
    def test_snap_log_becomes_a_documented_change(self):
        nodes = gpd.GeoDataFrame({"id": ["53670001", "53670002"]},
                                 geometry=[Point(at(0, 0)), Point(at(80, 10))], crs=CRS)
        net = gpd.GeoDataFrame({"element_nr": ["53670001_53670002.01"], "netz_quellen": ["radverkehrsnetz"]},
                               geometry=[MultiLineString([[at(0, 10), at(40, 10), at(80, 10)]])], crs=CRS)
        log = []
        moved_net, moved = an.snap_ends_to_named_nodes(net, nodes, "id", log=log)
        self.assertEqual([(nr, node) for nr, node, _ in moved], [("53670001_53670002.01", "53670001")])
        self.assertEqual(len(log), 1)
        self.assertFalse(log[0]["mitgezogen"])

        features = automatik.features(log, moved_net)
        self.assertEqual(len(features), 1)
        props = features[0]["properties"]
        self.assertEqual(props["id"], "ende_auf_knoten:53670001:53670001_53670002.01")
        self.assertEqual(props["knoten"], "53670001")
        self.assertTrue(props["begradigt"])
        self.assertIn("10,0 m neben Knoten 53670001", props["begruendung"])
        self.assertIn("radverkehrsnetz", props["begruendung"])
        self.assertEqual([row["art"] for row in props["aenderungen"]], ["verschoben", "entfernt", "eingefuegt"])
        self.assertTrue(all(row["von_nutzer"] == "automatik" for row in props["aenderungen"]))
        self.assertEqual(len(props["nachher"]), 2)

    def test_line_not_in_the_network_is_left_out(self):
        log = [{"element_nr": "a_b.01", "knoten": "a", "quellen": None, "mitgezogen": False, "von": at(0, 10),
                "nach": at(0, 0), "abstand_m": 10.0, "begradigt": False, "entfernt": [], "eingefuegt": None,
                "vorher": [at(0, 10), at(0, 10)], "nachher": [at(0, 0), at(0, 10)]}]
        other = gpd.GeoDataFrame({"element_nr": ["a_b.02"]}, geometry=[LineString([at(0, 0), at(-50, 0)])], crs=CRS)
        self.assertEqual(automatik.features(log, other), [])



class NeedsCheckTest(unittest.TestCase):
    def test_thin_slivers_need_no_check(self):
        # Damaschkestraße 39530006: 1.35 m, a sliver of about 1.4 m²
        small = {"abstand_m": 1.35, "vorher": [(0, 0), (3, 0)], "nachher": [(0, 0.95), (3, 0)]}
        self.assertLess(automatik.sliver_area(small), automatik.CHECK_MIN_AREA_M2)
        self.assertFalse(automatik.needs_check(small, automatik.sliver_area(small)))

    def test_far_or_wide_needs_check(self):
        far = {"abstand_m": 6.0, "vorher": [(0, 0), (6, 0)], "nachher": [(0, 0), (6, 0)]}
        wide = {"abstand_m": 3.0, "vorher": [(0, 0), (10, 0)], "nachher": [(0, 3), (10, 0)]}
        self.assertTrue(automatik.needs_check(far, automatik.sliver_area(far)))
        self.assertAlmostEqual(automatik.sliver_area(wide), 15.0)
        self.assertTrue(automatik.needs_check(wide, automatik.sliver_area(wide)))

if __name__ == "__main__":
    unittest.main()
