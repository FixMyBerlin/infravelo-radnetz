#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-test for write_app_input.py: the node proposals of step 1 reach the app with their number of arms (arme), and
the source networks reach it as single lines without motorways (quellnetze)."""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, MultiLineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parent))

import write_app_input as wai  # noqa: E402


class ProposalArmsTest(unittest.TestCase):
    def test_arme_is_passed_through_to_the_knoten_features(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "vorschlaege.gpkg"
            proposals = gpd.GeoDataFrame(
                {"id": ["P392000-5815000", "P392100-5815000"], "art": ["junction", "dead_end"], "arme": [3, 1],
                 "traeger_element_nr": ["1_P392000-5815000.01", "2_P392100-5815000.01"], "station_m": [10.0, 5.0]},
                geometry=[Point(392000, 5815000), Point(392100, 5815000)], crs="EPSG:25833")
            proposals["arme"] = proposals["arme"].astype("Int64")
            proposals.to_file(path, layer=wai.ren.PROPOSALS_LAYER, driver="GPKG")
            features = wai.feature_collection(wai.load_virtual_nodes(path))["features"]
        self.assertEqual({f["properties"]["id"]: f["properties"]["arme"] for f in features},
                         {"P392000-5815000": 3, "P392100-5815000": 1})


class SourceLinesTest(unittest.TestCase):
    def test_source_lines_are_single_lines_without_motorways(self):
        sources = gpd.GeoDataFrame({
            "element_nr": ["1_2.01", "3_4.01", "3_4.01"],
            "radverkehrsnetz": ["vorrang", None, None],
            "strassenname": [None, "A 100", None],
            "strassenklasse": [None, "I", None],
            "netz": ["radverkehrsnetz", "hauptstrassennetz", "radschnellverbindungen"],
        }, geometry=[
            MultiLineString([[(0, 0), (10, 0)], [(10, 0), (10, 10)]]),
            MultiLineString([[(0, 50), (100, 50)]]),
            MultiLineString([[(0, 60), (100, 60.1), (200, 60)]]),
        ], crs="EPSG:25833")
        detail = gpd.GeoDataFrame({"element_nr": ["3_4.01"], "strassenklasse2": ["AUBA"]},
                                  geometry=[LineString([(0, 50), (100, 50)])], crs="EPSG:25833")

        lines = wai.source_lines(wai.ren.remove_motorways(sources, detail))

        self.assertEqual(list(lines.columns), [*wai.SOURCE_LINES_COLUMNS, "geometry"])
        # The motorway goes only from the Hauptstraßennetz; the Radschnellverbindung with that number stays
        self.assertEqual(list(lines["netz"]), ["radverkehrsnetz", "radverkehrsnetz", "radschnellverbindungen"])
        self.assertTrue((lines.geometry.geom_type == "LineString").all())
        # 10 cm off the straight line is below the tolerance: simplified to its two ends
        self.assertEqual(len(lines.geometry.iloc[2].coords), 2)
        properties = wai.feature_collection(lines)["features"][0]["properties"]
        self.assertEqual(properties, {"netz": "radverkehrsnetz", "element_nr": "1_2.01", "radverkehrsnetz": "vorrang",
                                      "strassenname": None})


if __name__ == "__main__":
    unittest.main()
