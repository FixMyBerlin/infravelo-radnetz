#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-test for check_parallel_edges.py: edges lying on each other are found, neighbours and excluded edges not."""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_parallel_edges as check  # noqa: E402


def network(rows, sources=None):
    return gpd.GeoDataFrame(
        [{"lfd_nr": i, "element_nr": nr, "quelle": quelle, "ausgeschlossen": excluded,
          "netz_quellen": (sources or {}).get(nr, "radverkehrsnetz")}
         for i, (nr, quelle, excluded, _) in enumerate(rows, start=1)],
        geometry=[geometry for *_, geometry in rows], crs="EPSG:25833")


class FindPairsTest(unittest.TestCase):
    def test_drawn_edge_on_existing_edge_with_same_ends(self):
        # like 37580001_40580001.01 and the drawn 0010_40580001.01: same ends, about 4 m apart in between
        pairs = check.find_pairs(network([
            ("1_2.01", "radnetz", "nein", LineString([(0, 0), (500, 0), (1000, 0)])),
            ("V_2.01", "neu_gezeichnet", "nein", LineString([(0, 0), (500, 4), (1000, 0)])),
        ]))
        self.assertEqual(len(pairs), 1)
        row = pairs.iloc[0]
        self.assertEqual(row["ursache"], "gezeichnet_auf_vorhandener_kante")
        self.assertEqual(row["gleiche_endknoten"], "ja")

    def test_long_edge_covering_a_shorter_one(self):
        pairs = check.find_pairs(network([
            ("1_3.01", "radnetz", "nein", LineString([(0, 0), (1000, 0)])),
            ("1_2.01", "radnetz", "nein", LineString([(0, 1), (400, 1)])),
        ]))
        self.assertEqual(list(pairs["ursache"]), ["quellnetze_ueberlappend"])
        self.assertEqual(pairs.iloc[0]["gleiche_endknoten"], "nein")

    def test_neighbours_crossings_and_excluded_edges_are_no_hits(self):
        pairs = check.find_pairs(network([
            ("1_2.01", "radnetz", "nein", LineString([(0, 0), (500, 0)])),
            ("2_3.01", "radnetz", "nein", LineString([(500, 0), (1000, 0)])),      # continues at the node
            ("4_5.01", "radnetz", "nein", LineString([(250, -300), (250, 300)])),  # crosses
            ("6_7.01", "radnetz", "nein", LineString([(0, 30), (500, 30)])),        # other street, 30 m away
            ("1_2.02", "detailnetz_manuell", "ja", LineString([(0, 0), (500, 0)])),  # excluded duplicate
        ]))
        self.assertTrue(pairs.empty)

    def test_same_path_from_two_source_networks(self):
        # like 50490012_0218.01 (Radverkehrsnetz) and P395438-5814222_0218.01 (Radschnellverbindungen): up to 20 m
        # apart, one end 12 m from the other edge's node
        rows = [
            ("1_2.01", "radnetz", "nein", LineString([(0, 0), (0, 500), (0, 1000)])),
            ("P_2.01", "radnetz", "nein", LineString([(12, 0), (20, 500), (0, 1000)])),
        ]
        pairs = check.find_pairs(network(rows, {"P_2.01": "radschnellverbindungen"}))
        self.assertEqual(list(pairs["element_nr_a"]) + list(pairs["element_nr_b"]), ["1_2.01", "P_2.01"])

    def test_two_carriageways_with_a_common_source_are_no_hit(self):
        pairs = check.find_pairs(network([
            ("1_2.01", "radnetz", "nein", LineString([(0, 0), (0, 1000)])),
            ("3_4.01", "radnetz", "nein", LineString([(20, 0), (20, 1000)])),
        ], {"1_2.01": "hauptstrassennetz;radverkehrsnetz"}))
        self.assertTrue(pairs.empty)


if __name__ == "__main__":
    unittest.main()
