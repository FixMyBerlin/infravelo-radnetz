#!/usr/bin/env python3
"""
Tests for check_nutz_beschr.py with small frames.

    .venv/bin/python tilda-qa/test_check_nutz_beschr.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_nutz_beschr as check  # noqa: E402

FAHRRADSTRASSE = "Fahrradstraße /-zone (Z 244)"
MISCHVERKEHR = "Mischverkehr mit motorisiertem Verkehr"
DESTINATION = "Radverkehr nicht erlaubt (access_bicycle=destination)"
NO = "Radverkehr nicht erlaubt (access_bicycle=no)"


def pieces(rows):
    """B: the pieces of an edge follow each other on a line; rows are (way, length, fuehr, nutz_beschr[, ri])."""
    data, geoms, end = [], [], {}
    for way, length, fuehr, nutz_beschr, *ri in rows:
        ri = ri[0] if ri else 1
        start = end.get(ri, 0.0)
        geoms.append(LineString([(start, 0), (start + length, 0)]))
        end[ri] = start + length
        data.append({"element_nr": "e1", "ri": ri, "tilda_id": way, "fuehr": fuehr, "nutz_beschr": nutz_beschr})
    return gpd.GeoDataFrame(data, geometry=geoms, crs="EPSG:25833")


def edge(fuehr, nutz_beschr, ri=1):
    return {"element_nr": "e1", "ri": ri, "fuehr": fuehr, "nutz_beschr": nutz_beschr,
            "strassenname": "Krumme Straße", "radverkehrsnetz": "Radvorrangnetz"}


def edges(rows):
    return gpd.GeoDataFrame(rows, geometry=[LineString([(0, 0), (1, 0)])] * len(rows), crs="EPSG:25833")


class FindTest(unittest.TestCase):
    def test_krumme_strasse_is_reported(self):
        # 13.8 m of a mixed-traffic way with access_bicycle=destination decide a Fahrradstraße of 197 m
        b = pieces([("way/4515848", 9.3, MISCHVERKEHR, "keine"),
                    ("way/1138388857", 13.8, MISCHVERKEHR, DESTINATION),
                    ("way/87687993", 165.7, FAHRRADSTRASSE, "keine"),
                    ("way/1417198190/cycleway/right", 8.7, "Schutzstreifen", "keine")])
        found, _ = check.find(b, edges([edge(FAHRRADSTRASSE, DESTINATION)]))
        self.assertEqual(list(found["osm_way"]), ["way/1138388857"])
        row = found.iloc[0]
        self.assertEqual((row["nutz_beschr_stueck"], row["nutz_beschr_hauptfuehrung"]), (DESTINATION, "keine"))
        self.assertEqual((row["laenge_m"], row["laenge_hauptfuehrung_m"], row["laenge_kante_m"]), (13.8, 165.7, 197.5))

    def test_long_wrong_piece_is_reported_without_length_threshold(self):
        b = pieces([("way/1", 400, FAHRRADSTRASSE, NO), ("way/2", 500, FAHRRADSTRASSE, "keine")])
        found, _ = check.find(b, edges([edge(FAHRRADSTRASSE, NO)]))
        self.assertEqual(list(found["osm_way"]), ["way/1"])

    def test_restricted_main_facility_is_not_reported(self):
        b = pieces([("way/1", 120, "Radweg", NO), ("way/2", 100, "Radweg", "keine"),
                    ("way/3", 5, MISCHVERKEHR, NO, 0), ("way/4", 50, MISCHVERKEHR, DESTINATION, 0)])
        c = edges([edge("Radweg", NO), edge(MISCHVERKEHR, NO, ri=0)])  # ri=0: no and destination are one level
        found, _ = check.find(b, c)
        self.assertEqual(len(found), 0)

    def test_crossings_do_not_count(self):
        b = pieces([("way/1", 10, MISCHVERKEHR, NO), ("way/2", 30, "Kreuzungsweg", NO),
                    ("way/3", 100, FAHRRADSTRASSE, "keine")])
        found, _ = check.find(b, edges([edge(FAHRRADSTRASSE, NO)]))
        self.assertEqual(list(found["osm_way"]), ["way/1"])

    def test_unrestricted_edges_and_edges_without_main_facility(self):
        b = pieces([("way/1", 10, "Radweg", NO), ("way/2", 100, MISCHVERKEHR, None)])
        found, counts = check.find(b, edges([edge("Radweg", NO)]))
        self.assertEqual(len(found), 0)  # the only Radweg piece is restricted itself
        found, counts = check.find(b, edges([edge(FAHRRADSTRASSE, NO)]))
        self.assertEqual((len(found), counts["ohne_hauptfuehrung"]), (0, 1))

    def test_osm_way_from_tilda_id(self):
        self.assertEqual(check.osm_way("way/1417198190/cycleway/right"), "way/1417198190")
        self.assertIsNone(check.osm_way(None))


class ExceptionsTest(unittest.TestCase):
    def found(self):
        b = pieces([("way/1", 10, MISCHVERKEHR, NO), ("way/2", 100, FAHRRADSTRASSE, "keine"),
                    ("way/1", 10, MISCHVERKEHR, NO, 0), ("way/2", 100, FAHRRADSTRASSE, "keine", 0)])
        found, _ = check.find(b, edges([edge(FAHRRADSTRASSE, NO), edge(FAHRRADSTRASSE, NO, ri=0)]))
        return found

    def test_exception_by_way_and_edge(self):
        exceptions = pd.DataFrame([{"osm_way": "way/1", "element_nr": "", "grund": "Tor", "wer": "T", "datum": "2026-12-03"}])
        kept, dropped = check.apply_exceptions(self.found(), exceptions)
        self.assertEqual((len(kept), len(dropped)), (0, 2))
        exceptions["element_nr"] = "e2"
        kept, dropped = check.apply_exceptions(self.found(), exceptions)
        self.assertEqual((len(kept), len(dropped)), (2, 0))

    def test_exception_needs_a_plain_way_id(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "exceptions.csv"
            head = "osm_way,element_nr,grund,wer,datum\n"
            path.write_text(head + "way/1/cycleway/right,,Tor,T,2026-12-03\n")
            with self.assertRaises(SystemExit):
                check.read_exceptions(path)
            path.write_text(head + "way/1 ,,Tor,T,2026-12-03\n")
            self.assertEqual(check.read_exceptions(path)["osm_way"][0], "way/1")

    def test_checked_in_list_is_valid(self):
        check.read_exceptions()

    def test_maid_list_has_one_task_per_way(self):
        doc = check.maid_list(self.found(), today="2026-12-03")
        self.assertEqual(doc["maid_tasks"]["list_id"], "infravelo-nutz-beschr-2026-12")
        self.assertEqual(len(doc["features"]), 1)
        task = doc["features"][0]["properties"]
        self.assertEqual((task["task_id"], task["osm"], task["netz"]), ("nb-1", ["way/1"], "Radvorrangnetz"))
        self.assertEqual(task["description"].count("- Kante"), 2)


if __name__ == "__main__":
    unittest.main()
