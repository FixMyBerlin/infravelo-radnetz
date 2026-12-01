#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for map_back_to_original.py (back-mapping of datasets B and C) with small made-up networks.

    .venv/bin/python ren-network/test_map_back_to_original.py

Networks (ren_netz.gpkg = original, ren_netz_korrigiert.gpkg = corrected):
- A: straight, 100 m; corrected with a vertex pulled 60 m north (position correction)
- B: unchanged
- C.1, C.2: pieces of C split at a virtual node (ursprung_element_nr = C), unchanged
- D: drawn in the app (quelle = neu_gezeichnet), in both networks
- G: one-way against the line (verkehrsrichtung = G), corrected; the matching network has it turned
- L: closed loop, corrected (bigger square)
- X: excluded, so not in the matching network
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiLineString

sys.path.append(str(Path(__file__).resolve().parent))

import map_back_to_original as mb  # noqa: E402

X0, Y0 = 392000.0, 5815000.0


def line(*points):
    return LineString([(X0 + x, Y0 + y) for x, y in points])


def coords(geometry):
    return [(round(x - X0, 3), round(y - Y0, 3)) for x, y in geometry.coords]


ORIGINAL = {
    "A": line((0, 0), (100, 0)),
    "B": line((0, 50), (100, 50)),
    "C.1": line((0, 100), (40, 100)),
    "C.2": line((40, 100), (100, 100)),
    "D": line((0, 200), (30, 200)),
    "G": line((0, 400), (100, 400)),
    "L": line((0, 500), (10, 500), (10, 510), (0, 510), (0, 500)),
    "X": line((0, 600), (50, 600)),
}
CORRECTED = dict(ORIGINAL, **{
    "A": line((0, 0), (50, 60), (100, 0)),
    "G": line((0, 400), (50, 420), (100, 400)),
    "L": line((0, 500), (20, 500), (20, 520), (0, 520), (0, 500)),
})


def network(lines):
    names = list(lines)
    frame = gpd.GeoDataFrame({
        "element_nr": names,
        "ursprung_element_nr": ["C" if n.startswith("C.") else None for n in names],
        "quelle": ["neu_gezeichnet" if n == "D" else "radnetz" for n in names],
        "verkehrsrichtung": ["G" if n == "G" else "B" for n in names],
        "ausgeschlossen": ["ja" if n == "X" else "nein" for n in names],
    }, geometry=[MultiLineString([lines[n]]) for n in names], crs=mb.CRS)
    return frame


def matching_network(lines):
    """As processing/scripts/prepare_ren_netz.py: without excluded edges, G edges turned."""
    rows = {n: (LineString(list(g.coords)[::-1]) if n == "G" else g) for n, g in lines.items() if n != "X"}
    return gpd.GeoDataFrame({"element_nr": list(rows)}, geometry=list(rows.values()), crs=mb.CRS)


def dataset_b():
    """B on the corrected lines: per edge and direction pieces that cover the edge."""
    rows = [
        ("A", 0, line((0, 0), (50, 60))), ("A", 0, line((50, 60), (100, 0))),
        ("A", 1, line((100, 0), (50, 60))), ("A", 1, line((50, 60), (0, 0))),
        ("B", 0, line((0, 50), (30, 50))), ("B", 0, line((30, 50), (100, 50))), ("B", 1, line((100, 50), (0, 50))),
        ("C.1", 0, line((0, 100), (40, 100))), ("C.1", 1, line((40, 100), (0, 100))),
        ("C.2", 0, line((40, 100), (100, 100))), ("C.2", 1, line((100, 100), (40, 100))),
        ("D", 0, line((0, 200), (30, 200))), ("D", 1, line((30, 200), (0, 200))),
        # G on the turned line: ri 0 runs from (100, 400) to (0, 400)
        ("G", 0, line((100, 400), (50, 420))), ("G", 0, line((50, 420), (0, 400))),
        ("G", 1, line((0, 400), (50, 420), (100, 400))),
        # L: the last quarter ends at the joint of the loop
        ("L", 0, line((0, 500), (20, 500), (20, 520), (0, 520))), ("L", 0, line((0, 520), (0, 500))),
        ("L", 1, line((0, 500), (0, 520), (20, 520), (20, 500), (0, 500))),
    ]
    return gpd.GeoDataFrame({"sfid": range(1, len(rows) + 1), "element_nr": [r[0] for r in rows],
                             "ri": [r[1] for r in rows], "Länge": [round(r[2].length, 1) for r in rows],
                             "fuehr": ["Radweg"] * len(rows)},
                            geometry=[r[2] for r in rows], crs=mb.CRS)


def dataset_c():
    """C on the corrected lines: one row per edge and direction with the whole line."""
    rows = [(n, ri, CORRECTED[n]) for n in CORRECTED if n != "X" for ri in (0, 1)]
    return gpd.GeoDataFrame({"element_nr": [r[0] for r in rows], "ri": [r[1] for r in rows],
                             "Länge": [round(r[2].length, 1) for r in rows], "fuehr": ["Radweg"] * len(rows),
                             "tilda_id": ["way/1"] * len(rows), "tilda_link": ["alt"] * len(rows),
                             "tilda_link_mapillary": [None] * len(rows)},
                            geometry=[r[2] for r in rows], crs=mb.CRS)


class MapBackRunTest(unittest.TestCase):
    """The whole run with files, as step 5 of processing/execute_processing.sh calls it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        network(ORIGINAL).to_file(self.dir / "ren_netz.gpkg", layer="ren_netz", driver="GPKG")
        network(CORRECTED).to_file(self.dir / "ren_netz_korrigiert.gpkg", layer="ren_netz", driver="GPKG")
        matching_network(CORRECTED).to_file(self.dir / "matching.fgb", driver="FlatGeobuf")
        dataset_b().to_file(self.dir / "snapping_converted_bikelanes_ren_korrigiert.fgb", driver="FlatGeobuf")
        dataset_c().to_file(self.dir / "aggregated_rvn_final_ren_korrigiert.gpkg", driver="GPKG",
                            layer="aggregated_rvn_final_ren_korrigiert")

    def tearDown(self):
        self.tmp.cleanup()

    def run_back(self):
        return mb.run(output_dir=self.dir, original_path=self.dir / "ren_netz.gpkg",
                      corrected_path=self.dir / "ren_netz_korrigiert.gpkg", matching_path=self.dir / "matching.fgb")

    def test_corrected_edges_go_onto_the_original_lines(self):
        self.run_back()
        b = gpd.read_file(self.dir / "snapping_converted_bikelanes_ren.fgb").set_index("sfid")
        c = gpd.read_file(self.dir / "aggregated_rvn_final_ren.gpkg", layer="aggregated_rvn_final_ren")
        c = c.set_index(["element_nr", "ri"])

        # A: halves of the corrected line become halves of the straight original, direction kept
        self.assertEqual(coords(b.loc[1].geometry), [(0, 0), (50, 0)])
        self.assertEqual(coords(b.loc[2].geometry), [(50, 0), (100, 0)])
        self.assertEqual(coords(b.loc[3].geometry), [(100, 0), (50, 0)])
        self.assertEqual(b.loc[1, "Länge"], 50.0)
        self.assertEqual(b.loc[1, "fuehr"], "Radweg")
        self.assertEqual(coords(c.loc[("A", 0)].geometry), [(0, 0), (100, 0)])
        self.assertEqual(c.loc[("A", 0), "Länge"], 100.0)
        self.assertNotEqual(c.loc[("A", 0), "tilda_link"], "alt")

        # G: pieces on the turned line keep their direction of travel
        self.assertEqual(coords(b.loc[14].geometry), [(100, 400), (50, 400)])
        self.assertEqual(coords(b.loc[15].geometry), [(50, 400), (0, 400)])
        self.assertEqual(coords(b.loc[16].geometry), [(0, 400), (100, 400)])

        # L: the piece that ends at the joint of the loop ends at the joint of the original loop
        self.assertEqual(coords(b.loc[18].geometry), [(0, 510), (0, 500)])
        self.assertAlmostEqual(b.loc[17].geometry.length, 30.0, places=3)
        self.assertAlmostEqual(b.loc[19].geometry.length, 40.0, places=3)
        self.assertEqual(coords(b.loc[19].geometry)[1], (0, 510))  # whole loop, against the line

        # Unchanged, split and drawn edges keep their geometry and values
        for sfid, name in ((5, "B"), (8, "C.1"), (10, "C.2"), (12, "D")):
            self.assertEqual(coords(b.loc[sfid].geometry), coords(dataset_b().set_index("sfid").loc[sfid].geometry))
            self.assertEqual(b.loc[sfid, "element_nr"], name)
        self.assertEqual(c.loc[("B", 0), "tilda_link"], "alt")

    def test_report_counts_rows_and_lists_edges_without_value(self):
        self.run_back()
        report = json.loads((self.dir / "rueckmatching_ren.json").read_text())
        self.assertEqual(report["fehler"], [])
        self.assertEqual(report["kanten_lage_korrigiert"], ["A", "G", "L"])
        self.assertEqual(report["datensatz_b"]["zeilen_vorher"], report["datensatz_b"]["zeilen_nachher"])
        self.assertEqual(report["datensatz_b"]["zeilen_verschoben"], 10)
        self.assertEqual(report["datensatz_c"]["zeilen_nachher"], 14)
        self.assertEqual(report["datensatz_c"]["zeilen_verschoben"], 6)
        without = pd.read_csv(self.dir / "rueckmatching_ren_ohne_wert.csv")
        self.assertEqual(sorted(zip(without["element_nr"], without["ri"], without["grund"])),
                         [("X", 0, mb.REASON_EXCLUDED), ("X", 1, mb.REASON_EXCLUDED)])

    def test_stale_matching_network_stops_without_writing(self):
        stale = dict(CORRECTED, A=line((0, 0), (50, 30), (100, 0)))
        matching_network(stale).to_file(self.dir / "matching.fgb", driver="FlatGeobuf")
        with self.assertRaises(SystemExit):
            self.run_back()
        self.assertFalse((self.dir / "snapping_converted_bikelanes_ren.fgb").exists())
        report = json.loads((self.dir / "rueckmatching_ren.json").read_text())
        self.assertTrue(any("passt weder" in error for error in report["fehler"]))


class MapBackChecksTest(unittest.TestCase):
    """The checks on the pure function: they must catch gaps and values on the wrong edge."""

    def map_back(self, b=None, c=None, matching=None):
        return mb.map_back(dataset_b() if b is None else b, dataset_c() if c is None else c,
                           network(ORIGINAL), network(CORRECTED),
                           matching_network(CORRECTED) if matching is None else matching)

    def test_matching_on_the_original_passes_through(self):
        """--quelle original: the rows lie on the original lines and stay as they are."""
        b = dataset_b()
        b = b[b["element_nr"].isin(["B", "C.1", "C.2", "D"])]
        rows = [(n, ri, ORIGINAL[n]) for n in ORIGINAL if n != "X" for ri in (0, 1)]
        c = gpd.GeoDataFrame({"element_nr": [r[0] for r in rows], "ri": [r[1] for r in rows],
                              "Länge": [round(r[2].length, 1) for r in rows]},
                             geometry=[r[2] for r in rows], crs=mb.CRS)
        b_after, c_after, without, report = self.map_back(b, c, matching_network(ORIGINAL))
        self.assertEqual(report["fehler"], [])
        self.assertEqual(report["datensatz_b"]["zeilen_verschoben"], 0)
        self.assertEqual(report["datensatz_c"]["zeilen_verschoben"], 0)
        self.assertTrue(b_after.geometry.geom_equals_exact(b.geometry, 0).all())
        self.assertEqual(set(without["element_nr"]), {"X"})

    def test_edge_missing_in_the_matching_network_is_an_error(self):
        matching = matching_network(CORRECTED)
        matching = matching[matching["element_nr"] != "D"]
        b = dataset_b()
        c = dataset_c()
        report = self.map_back(b[b["element_nr"] != "D"], c[c["element_nr"] != "D"], matching)[3]
        self.assertTrue(any("fehlen, obwohl nicht ausgeschlossen" in error for error in report["fehler"]))

    def test_corrected_line_against_the_original_is_an_error(self):
        turned = dict(CORRECTED, A=line((100, 0), (50, 60), (0, 0)))
        report = mb.map_back(dataset_b(), dataset_c(), network(ORIGINAL), network(turned), matching_network(turned))[3]
        self.assertTrue(any("läuft gegen" in error for error in report["fehler"]))

    def test_missing_direction_in_c_is_an_error(self):
        c = dataset_c()
        c = c[~((c["element_nr"] == "B") & (c["ri"] == 1))]
        _, _, without, report = self.map_back(c=c)
        self.assertIn(("B", 1, mb.REASON_NO_RESULT), set(zip(without["element_nr"], without["ri"], without["grund"])))
        self.assertTrue(any("ohne Wert" in error for error in report["fehler"]))

    def test_value_on_the_wrong_edge_is_an_error(self):
        b = dataset_b()
        b.loc[b["sfid"] == 5, "element_nr"] = "D"  # a piece of B claims to be on D
        report = self.map_back(b=b)[3]
        self.assertTrue(any("nicht auf ihrer Kante" in error for error in report["fehler"]))

    def test_gap_in_the_input_is_no_new_error(self):
        b = dataset_b()
        b = b[b["sfid"] != 2]  # second half of A missing in the input
        b_before = b.copy()
        report = self.map_back(b=b)[3]
        # the input itself has the gap; the back-mapping keeps the covered share, so no new error appears
        self.assertEqual(report["fehler"], [])
        self.assertEqual(report["datensatz_b"]["zeilen_nachher"], len(b_before))

    def test_duplicate_rows_are_an_error(self):
        c = pd.concat([dataset_c(), dataset_c().iloc[[0]]], ignore_index=True)
        report = self.map_back(c=gpd.GeoDataFrame(c, geometry="geometry", crs=mb.CRS))[3]
        self.assertTrue(any("doppelte" in error for error in report["fehler"]))


if __name__ == "__main__":
    unittest.main()
