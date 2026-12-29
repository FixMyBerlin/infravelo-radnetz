#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für Führung, Breite und Tempo in scripts/prepare_tilda_routing.py (synthetische Zeilen).

    .venv/bin/python processing/test_prepare_tilda_routing.py
"""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import geopandas as gpd  # noqa: E402
from shapely.geometry import LineString  # noqa: E402

import prepare_tilda_routing as ptr  # noqa: E402

SONSTIGE = "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"


TOPIC_DOCS = Path(__file__).resolve().parents[2] / "tilda-geo/topic-docs/roads_bikelanes/roads.yaml"


class DetermineBreite(unittest.TestCase):
    def test_width_of_a_path(self):
        self.assertEqual(ptr.determine_breite({"road": "footway", "width": "2.5"}, SONSTIGE), 2.5)

    def test_width_effective_wins(self):
        row = {"road": "footway", "width": "3", "width_effective": "2.2"}
        self.assertEqual(ptr.determine_breite(row, SONSTIGE), 2.2)

    def test_kreuzungsweg_keeps_its_width(self):
        row = {"road": "cycleway_crossing", "width": "1.2"}
        self.assertEqual(ptr.determine_breite(row, "Kreuzungsweg"), 1.2)

    def test_missing_road_and_width(self):
        self.assertIsNone(ptr.determine_breite({"width": float("nan")}, SONSTIGE))


class DetermineOfm(unittest.TestCase):
    """Stone surfaces, see https://github.com/FixMyBerlin/private-issues/issues/3961"""

    GEPFLASTERT = "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)"
    GROSSSTEIN = "Kopfsteinpflaster / Großstein"

    def test_small_and_even_stones_are_gepflastert(self):
        for surface in ("paving_stones", "mosaic_sett", "small_sett", "bricks"):
            with self.subTest(surface=surface):
                self.assertEqual(ptr.determine_ofm({"surface": surface}), self.GEPFLASTERT)

    def test_large_sett_and_sett_without_a_size_are_grossstein(self):
        for surface in ("large_sett", "sett", "stone"):
            with self.subTest(surface=surface):
                self.assertEqual(ptr.determine_ofm({"surface": surface}), self.GROSSSTEIN)

    def test_ground_sett_is_gepflastert(self):
        hint = "TILDA_sett_grinding;OSM-`description`: Kopfsteinpflaster geschliffen (2025)"
        for surface in ("large_sett", "sett"):
            with self.subTest(surface=surface):
                self.assertEqual(ptr.determine_ofm({"surface": surface, "description": hint}), self.GEPFLASTERT)
        # An asphalt strip next to ground sett stays asphalt; other hints and no description change nothing
        self.assertEqual(ptr.determine_ofm({"surface": "asphalt", "description": hint}), "Asphalt")
        for description in ("TILDA_access_road", None, float("nan")):
            with self.subTest(description=description):
                self.assertEqual(ptr.determine_ofm({"surface": "sett", "description": description}), self.GROSSSTEIN)

    @unittest.skipUnless(TOPIC_DOCS.exists(), "tilda-geo is not next to this repository")
    def test_the_hint_for_ground_sett_is_the_one_of_tilda(self):
        self.assertIn(f"value: {ptr.GROUND_SETT_HINT}\n", TOPIC_DOCS.read_text())

    @unittest.skipUnless(TOPIC_DOCS.exists(), "tilda-geo is not next to this repository")
    def test_only_values_of_the_tilda_topic_docs(self):
        block = re.search(r"- key: surface\n(.*?)\n  - key:", TOPIC_DOCS.read_text(), re.S).group(1)
        values = {value.strip("'\"") for value in re.findall(r"- value: (\S+)", block)}
        self.assertEqual(set(ptr.MAPPING_OFM_SURFACE) - values, set())

    def test_the_sql_copy_has_the_same_classes(self):
        sql = (Path(__file__).resolve().parents[1] / "graph-interface/bikegraph/sql/04_input.sql").read_text()
        for ofm in (self.GEPFLASTERT, self.GROSSSTEIN):
            with self.subTest(ofm=ofm):
                values = re.search(r"f\.surf IN \(([^)]*)\)\s+THEN '" + re.escape(ofm) + "'", sql)
                self.assertIsNotNone(values)
                self.assertEqual(set(re.findall(r"'([^']+)'", values.group(1))),
                                 {surface for surface, value in ptr.MAPPING_OFM_SURFACE.items() if value == ofm})
        ground = re.search(r"WHEN f\.geschliffen AND f\.surf IN \(([^)]*)\)\s+THEN '([^']+)'", sql)
        self.assertIsNotNone(ground)
        self.assertEqual(set(re.findall(r"'([^']+)'", ground.group(1))),
                         {surface for surface, value in ptr.MAPPING_OFM_SURFACE.items() if value == self.GROSSSTEIN})
        self.assertEqual(ground.group(2), self.GEPFLASTERT)
        self.assertIn(f"'{ptr.GROUND_SETT_HINT}') > 0 AS geschliffen", sql)


class DetermineFuehrung(unittest.TestCase):
    def test_footway_crossing_of_paths_is_a_kreuzungsweg(self):
        for road in ("footway_crossing", "footway_cycleway_crossing"):
            with self.subTest(road=road):
                row = {"routing_category": "mixedTrafficFoot", "road": road}
                self.assertEqual(ptr.determine_fuehrung(row), "Kreuzungsweg")

    def test_crossing_category_is_a_kreuzungsweg(self):
        self.assertEqual(ptr.determine_fuehrung({"routing_category": "crossing", "road": "cycleway_crossing"}),
                         "Kreuzungsweg")

    def test_footway_is_sonstige_wege(self):
        self.assertEqual(ptr.determine_fuehrung({"routing_category": "mixedTrafficFoot", "road": "footway"}),
                         SONSTIGE)

    def test_sign_of_a_shared_path(self):
        cases = {"none": SONSTIGE, "DE:240": "Gemeinsamer Geh- und Radweg mit Z240", "DE:239,1022-10": "Radweg",
                 "": "Radweg", float("nan"): "Radweg"}
        for sign, expected in cases.items():
            for category in ("footAndCyclewayShared_isolated", "footAndCyclewayShared_adjoining"):
                with self.subTest(sign=sign, category=category):
                    self.assertEqual(ptr.determine_fuehrung({"routing_category": category, "traffic_sign": sign}), expected)

    def by_direction(self, sign, forward, backward, oneway=False, category="footAndCyclewayShared_isolated"):
        return ptr.determine_fuehrung_by_direction(
            {"routing_category": category, "traffic_sign": sign, "traffic_sign_forward": forward,
             "traffic_sign_backward": backward}, oneway)

    def test_sign_of_a_shared_path_in_one_direction(self):
        z240, nan = "Gemeinsamer Geh- und Radweg mit Z240", float("nan")
        cases = [
            # Nur die Richtung mit dem Schild; die andere nach ihrem eigenen Schild
            ((nan, "DE:240", "none"), (z240, z240, SONSTIGE)),
            ((nan, "none", "DE:240,1000-31"), (z240, SONSTIGE, z240)),
            ((None, "DE:240", None), (z240, z240, "Radweg")),
            ((nan, "DE:1022-10;239", "DE:240"), (z240, "Radweg", z240)),
            ((nan, "DE:240", "DE:240"), (z240, None, None)),
            # `traffic_sign` gilt für beide Richtungen
            (("none", "DE:240", nan), (z240, z240, SONSTIGE)),
            (("DE:240", nan, "DE:239,1022-10"), (z240, None, None)),
            (("DE:240", "DE:240", "none"), (z240, None, None)),
            # Ohne Z240 zählen die Richtungen nicht
            (("none", nan, nan), (SONSTIGE, None, None)),
            ((nan, "DE:260", "none"), ("Radweg", None, None)),
        ]
        for signs, expected in cases:
            with self.subTest(signs=signs):
                self.assertEqual(self.by_direction(*signs), expected)

    def test_oneway_shared_path_takes_the_sign_along_the_line(self):
        nan = float("nan")
        self.assertEqual(self.by_direction(nan, "DE:240", "none", oneway=True),
                         ("Gemeinsamer Geh- und Radweg mit Z240", None, None))
        self.assertEqual(self.by_direction(nan, "DE:239,1022-10", "DE:240", oneway=True), ("Radweg", None, None))

    def test_sign_in_one_direction_counts_only_on_shared_paths(self):
        for category in ("footAndCyclewaySegregated_adjoining", "cycleway_isolated"):
            self.assertEqual(self.by_direction(None, "DE:240", None, category=category), ("Radweg", None, None))

    def test_pflicht_by_direction(self):
        nan = float("nan")
        cases = [
            ((nan, "DE:237", "none"), False, (True, "True", "False")),
            ((None, "none", "DE:241-30"), False, (True, "False", "True")),
            ((nan, "DE:240", nan), False, (True, "True", "False")),
            ((nan, "DE:237", "DE:240"), False, (True, None, None)),
            (("DE:237", nan, "DE:239,1022-10"), False, (True, None, None)),
            ((nan, "DE:239,1022-10", "none"), False, (False, None, None)),
            ((nan, "DE:240", "none"), True, (True, None, None)),
            ((nan, "DE:239,1022-10", "DE:240"), True, (False, None, None)),
        ]
        for (sign, forward, backward), oneway, expected in cases:
            row = {"traffic_sign": sign, "traffic_sign_forward": forward, "traffic_sign_backward": backward}
            with self.subTest(row=row, oneway=oneway):
                self.assertEqual(ptr.determine_pflicht_by_direction(row, "bikelanes", oneway), expected)
                self.assertEqual(ptr.determine_pflicht_by_direction(row, "streets", oneway), (False, None, None))

    def test_segregated_path_without_a_sign_stays_radweg(self):
        row = {"routing_category": "footAndCyclewaySegregated_adjoining", "traffic_sign": "none"}
        self.assertEqual(ptr.determine_fuehrung(row), "Radweg")


CRS = "EPSG:25833"


class AddMaxspeedAttributes(unittest.TestCase):
    def test_road_keeps_its_conditional_speed_and_direction(self):
        roads = gpd.GeoDataFrame({
            "id": ["way/1"], "maxspeed": [50.0], "maxspeed_source": ["maxspeed_tag"],
            "maxspeed_conditional": [30.0], "maxspeed_conditional_category": ["direction"],
            "maxspeed_conditional_direction": ["backward"],
        }, geometry=[LineString([(0, 0), (100, 0)])], crs=CRS)
        out = ptr.add_maxspeed_attributes(roads, "streets").iloc[0]
        self.assertEqual((out["maxspeed"], out["maxspeed_conditional"]), ("50", "30"))
        self.assertEqual(out["maxspeed_conditional_category"], "direction")
        self.assertEqual(out["maxspeed_conditional_direction"], "backward")

    def test_bikelane_takes_the_conditional_speed_of_its_road(self):
        parent = gpd.GeoDataFrame({
            "id": ["way/1", "way/2"], "maxspeed_conditional": [50.0, 30.0],
            "maxspeed_conditional_category": ["night_and_weekend", "night"],
            "maxspeed_conditional_direction": [None, "forward"],
        }, geometry=[LineString([(0, 0), (100, 0)]), LineString([(0, 50), (100, 50)])], crs=CRS).set_index("id")
        lanes = gpd.GeoDataFrame({
            "id": ["way/1/cycleway/right", "way/2/cycleway/right", "way/2/cycleway/left", "way/3", "way/9"],
            "parent_maxspeed": [30.0, 50.0, 50.0, None, 50.0],
            "adjoining_maxspeed": [None, None, None, 50.0, None],
        }, geometry=[
            LineString([(0, -3), (100, -3)]),
            LineString([(0, 47), (100, 47)]),
            LineString([(100, 53), (0, 53)]),  # linke Seite gegen die Linie der Straße
            LineString([(0, -10), (100, -10)]),
            LineString([(0, 90), (100, 90)]),
        ], crs=CRS)
        out = ptr.add_maxspeed_attributes(lanes, "bikelanes", parent).set_index("id")
        self.assertEqual(out.loc["way/1/cycleway/right", "maxspeed_conditional"], "50")
        self.assertEqual(out.loc["way/1/cycleway/right", "maxspeed_conditional_category"], "night_and_weekend")
        self.assertIsNone(out.loc["way/1/cycleway/right", "maxspeed_conditional_direction"])
        self.assertEqual(out.loc["way/2/cycleway/right", "maxspeed_conditional_direction"], "forward")
        self.assertEqual(out.loc["way/2/cycleway/left", "maxspeed_conditional_direction"], "backward")
        # Radweg mit `adjoining_maxspeed` und Straße ohne zweites Tempo: leer
        self.assertIsNone(out.loc["way/3", "maxspeed_conditional_category"])
        self.assertEqual(out.loc["way/3", "maxspeed_source"], "adjoining_maxspeed")
        self.assertIsNone(out.loc["way/9", "maxspeed_conditional_category"])

    def test_same_direction(self):
        parent = LineString([(0, 0), (100, 0)])
        self.assertTrue(ptr.same_direction(LineString([(10, 3), (90, 3)]), parent))
        self.assertFalse(ptr.same_direction(LineString([(90, 3), (10, 3)]), parent))
        self.assertIsNone(ptr.same_direction(LineString([(50, 3), (50, 20)]), parent))


class InheritLinkAttributes(unittest.TestCase):
    """Verbindungsstücke (`cycleway=link`) übernehmen die Werte des Wegs, von dem sie kommen."""

    @staticmethod
    def part(*rows):
        columns = ["tilda_id", "from_node", "to_node", "tilda_category", "fuehr", "breite", "Länge"]
        frame = gpd.GeoDataFrame([dict(zip(columns, row)) for row in rows], columns=columns,
                                 geometry=[LineString([(0, 0), (1, 0)])] * len(rows), crs=CRS)
        frame["verkehrsri"] = "Einrichtungsverkehr"
        return frame

    def link(self, *others, streets=(), paths=(), links=(("way/1", 1, 2),)):
        rows = [(i, a, b, "cyclewayLink", "[TODO] Führung fehlt", None, 5.0) for i, a, b in links]
        bikelanes = self.part(*rows, *others)
        out = ptr.inherit_link_attributes({"bikelanes": bikelanes, "streets": self.part(*streets),
                                           "paths": self.part(*paths)})["bikelanes"]
        return out[out["tilda_category"] == "cyclewayLink"].set_index("tilda_id")

    ROAD = ("way/9", 2, 3, None, "Mischverkehr mit motorisiertem Verkehr", 6.0, 500.0)
    LANE = ("way/9/cycleway/right", 2, 3, "cyclewayOnHighway_advisory", "Schutzstreifen", 1.5, 500.0)
    TRACK = ("way/5", 0, 1, "cycleway_adjoining", "Radweg", 2.0, 40.0)

    def test_takes_the_cycleway_not_the_longer_road(self):
        out = self.link(self.TRACK, self.LANE, streets=[self.ROAD]).loc["way/1"]
        self.assertEqual((out["fuehr"], out["breite"]), ("Radweg", 2.0))
        # ID, Kategorie und Fahrtrichtung bleiben die des Verbindungsstücks
        self.assertEqual((out["tilda_category"], out["verkehrsri"]), ("cyclewayLink", "Einrichtungsverkehr"))

    def test_chained_links_count_as_one(self):
        out = self.link(self.TRACK, links=(("way/1", 1, 6), ("way/2", 6, 2)), streets=[self.ROAD])
        self.assertEqual(out["fuehr"].tolist(), ["Radweg", "Radweg"])

    def test_the_longer_cycleway_wins(self):
        signed = ("way/6", 1, 7, "footAndCyclewayShared_isolated", "Gemeinsamer Geh- und Radweg mit Z240", 3.0, 90.0)
        self.assertEqual(self.link(self.TRACK, signed).loc["way/1", "fuehr"], "Gemeinsamer Geh- und Radweg mit Z240")

    def test_path_before_crossing_before_road(self):
        path = ("way/7", 0, 1, None, SONSTIGE, 2.0, 10.0)
        crossing = ("way/8", 1, 4, "crossing", "Kreuzungsweg", 3.0, 10.0)
        self.assertEqual(self.link(crossing, paths=[path], streets=[self.ROAD]).loc["way/1", "fuehr"], SONSTIGE)
        self.assertEqual(self.link(crossing, streets=[self.ROAD]).loc["way/1", "fuehr"], "Kreuzungsweg")
        self.assertEqual(self.link(streets=[self.ROAD]).loc["way/1", "fuehr"], "Mischverkehr mit motorisiertem Verkehr")

    def test_without_a_neighbour_the_todo_stays(self):
        self.assertEqual(self.link().loc["way/1", "fuehr"], "[TODO] Führung fehlt")


if __name__ == "__main__":
    unittest.main()
