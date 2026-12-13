# -*- coding: utf-8 -*-
"""Tests for helpers/ofm.py, the one rule for a missing Oberflächenmaterial, and a guard that every user imports it."""

import unittest
from pathlib import Path

import pandas as pd

from helpers import ofm

REPO = Path(__file__).resolve().parent.parent

# Every file that decides whether ofm is missing. A new user goes here and into the docstring of helpers/ofm.py.
USERS = [
    "processing/validation/checks/attribute.py",
    "osm-cleanup/surface-2026-12/scripts/build_maid.py",
]

RADWEG = "Radweg"
KREUZUNG = "Kreuzungsweg (Konvertiert)"
OHNE = "Keine Radinfrastruktur vorhanden"


class TestRule(unittest.TestCase):
    def test_missing_values(self):
        fuehr = pd.Series([RADWEG] * 6)
        werte = pd.Series(["Asphalt", None, "Sonstige", "NICHT-GEFUNDEN", "[TODO] Fehlt",
                           "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)"])
        self.assertEqual(ofm.ofm_missing(fuehr, werte).tolist(), [False, True, True, True, True, False])

    def test_crossings_and_no_infrastructure_need_none(self):
        fuehr = pd.Series([KREUZUNG, OHNE, "Mischverkehr mit motorisiertem Verkehr"])
        self.assertEqual(ofm.ofm_missing(fuehr, pd.Series([None] * 3)).tolist(), [False, False, True])

    def test_b_counts_an_edge_direction_from_50_m(self):
        b = pd.DataFrame({
            "element_nr": ["a", "a", "b", "b", "c"],
            "ri": [1, 1, 1, 0, 1],
            "fuehr": [RADWEG] * 5,
            "ofm": [None, "Sonstige", None, None, "Asphalt"],
            "Länge": [30.0, 25.0, 30.0, 30.0, 80.0],
        })
        # a/1: 55 m without ofm; b/1 and b/0: 30 m each (other directions); c: has ofm
        self.assertEqual(ofm.b_gap_pieces(b).tolist(), [True, True, False, False, False])


class TestUsers(unittest.TestCase):
    def test_users_import_the_rule(self):
        for path in USERS:
            text = (REPO / path).read_text()
            with self.subTest(path=path):
                self.assertRegex(text, r"from helpers(\.ofm import| import ofm)")
                # The rule is not written out again in the file
                self.assertNotRegex(text, r"BAD_OFM\s*=|[{\[]\s*\"Sonstige\",\s*\"NICHT-GEFUNDEN\"")

    def test_every_surface_list_is_a_user(self):
        lists = sorted(str(p.relative_to(REPO)) for p in REPO.glob("osm-cleanup/surface-*/scripts/build_maid.py"))
        self.assertEqual([p for p in lists if p not in USERS], [])


if __name__ == "__main__":
    unittest.main()
