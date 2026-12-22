# -*- coding: utf-8 -*-
"""Tests for helpers/breite.py, the one rule for a missing width, and a guard that every user imports it."""

import re
import unittest
from pathlib import Path

import pandas as pd

from helpers import breite

REPO = Path(__file__).resolve().parent.parent

# Every file that decides whether a width is missing. A new user goes here and into the docstring of helpers/breite.py.
USERS = [
    "processing/start_aggregation.py",
    "processing/validation/checks/attribute.py",
    "osm-cleanup/width-2026-12/scripts/build_maid.py",
]


class TestRule(unittest.TestCase):
    def test_pieces_that_need_a_width(self):
        fuehr = pd.Series([
            "Radweg", "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)", "[TODO] Klärung notwendig",
            "Kreuzungsweg", "Kreuzungsweg (Konvertiert)", "Mischverkehr mit motorisiertem Verkehr",
            "Keine Radinfrastruktur vorhanden", None, "Radfahrstreifen", "Radfahrstreifen",
        ])
        category = pd.Series([None] * 8 + ["cyclewayOnHighway_exclusive", breite.BETWEEN_LANES])
        self.assertEqual(breite.piece_needs_width(fuehr, category).tolist(),
                         [True, True, True, False, False, False, False, True, True, False])

    def test_width_missing(self):
        fuehr = pd.Series(["Radweg", "Radweg", "Kreuzungsweg", "Mischverkehr mit motorisiertem Verkehr", "Radfahrstreifen"])
        width = pd.Series([1.5, None, None, None, None])
        category = pd.Series(["cycleway_adjoining", "cycleway_adjoining", "crossing", None, breite.BETWEEN_LANES])
        self.assertEqual(breite.width_missing(fuehr, width, category).tolist(), [False, True, False, False, False])


class TestUsers(unittest.TestCase):
    def test_users_import_the_rule(self):
        for path in USERS:
            text = (REPO / path).read_text()
            with self.subTest(path=path):
                self.assertRegex(text, r"from helpers(\.breite import| import breite)")
                # The rule is not written out again in the file
                self.assertNotRegex(text, r"def (needs_width|is_kreuzungsweg|is_crossing)\(")
                self.assertIsNone(re.search(r"MIN_SIGNIFICANT_LENGTH = |MISSING_WIDTH = ", text))

    def test_every_width_list_is_a_user(self):
        lists = sorted(str(p.relative_to(REPO)) for p in REPO.glob("osm-cleanup/width-*/scripts/build_maid.py"))
        self.assertEqual([p for p in lists if p not in USERS], [])


if __name__ == "__main__":
    unittest.main()
