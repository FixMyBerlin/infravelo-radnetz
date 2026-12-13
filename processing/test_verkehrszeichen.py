# -*- coding: utf-8 -*-
"""Tests for helpers/verkehrszeichen.py, the one rule for a missing traffic sign on foot and cycle paths, and a guard
that every user imports it."""

import unittest
from pathlib import Path

import pandas as pd

from helpers import verkehrszeichen as vz

REPO = Path(__file__).resolve().parent.parent

# Every file that decides whether the sign is missing. A new user goes here and into the docstring of the module.
USERS = [
    "processing/validation/checks/attribute.py",
    "osm-cleanup/traffic-sign-2026-12/scripts/build_list.py",
]

SHARED = "footAndCyclewayShared_isolated"
SEGREGATED = "footAndCyclewaySegregated_adjoining"


def series(*values):
    return pd.Series(list(values), dtype=object)


class TestRule(unittest.TestCase):
    def test_families_and_crossings(self):
        category = series(SHARED, SEGREGATED, "footwayBicycleYes_isolated", SHARED)
        fuehr = series("Radweg", "Radweg", "Radweg", "Kreuzungsweg (Konvertiert)")
        self.assertEqual(vz.needs_sign(category, fuehr).tolist(), [True, True, False, False])

    def test_none_and_directional_signs_count(self):
        n = 5
        missing = vz.sign_missing(
            series(*[SHARED] * n), series(*["Radweg"] * n),
            series(None, "none", None, None, ""),
            series(None, None, "DE:240", None, None),
            series(None, None, None, "DE:240", None),
            series(*[None] * n),
        )
        self.assertEqual(missing.tolist(), [True, False, False, False, True])

    def test_under_construction_needs_no_sign(self):
        missing = vz.sign_missing(
            series(SHARED, SHARED), series("Radweg", "Radweg"), series(None, None),
            series(None, None), series(None, None), series("construction", "temporary"),
        )
        self.assertEqual(missing.tolist(), [False, True])

    def test_b_joins_the_export_on_the_tilda_id(self):
        b = pd.DataFrame({
            "tilda_id": ["way/1", "way/2", "way/3/cycleway/right"],
            "tilda_category": [SHARED, SHARED, SHARED],
            "fuehr": ["Radweg"] * 3,
            "tilda_traffic_sign": [None, None, None],
        })
        extra = pd.DataFrame(
            {"traffic_sign_forward": [None, "DE:240"], "traffic_sign_backward": [None, None],
             "lifecycle": [None, None]},
            index=["way/1", "way/2"],
        )
        # way/3/... is not in the export: no directional sign known, so it is missing
        self.assertEqual(vz.b_missing(b, extra).tolist(), [True, False, True])


class TestUsers(unittest.TestCase):
    def test_users_import_the_rule(self):
        for path in USERS:
            text = (REPO / path).read_text()
            with self.subTest(path=path):
                self.assertRegex(text, r"from helpers(\.verkehrszeichen import| import verkehrszeichen)")
                # The families are not written out again in the file
                self.assertNotRegex(text, r"[\[(]\s*\"footAndCyclewayShared\",\s*\"footAndCyclewaySegregated\"")

    def test_every_traffic_sign_list_is_a_user(self):
        lists = sorted(str(p.relative_to(REPO)) for p in REPO.glob("osm-cleanup/traffic-sign-*/scripts/*.py"))
        self.assertEqual([p for p in lists if p not in USERS], [])


if __name__ == "__main__":
    unittest.main()
