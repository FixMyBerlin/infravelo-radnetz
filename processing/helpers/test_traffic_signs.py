#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for reading OSM traffic_sign values (traffic_signs.py), with values from the TILDA bikelanes export.

    cd processing/helpers && ../../.venv/bin/python -m unittest test_traffic_signs
"""

import csv
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from traffic_signs import (  # noqa: E402
    PFLICHT_SIGNS,
    SIGN_FAMILIES,
    TrafficSign,
    has_pflicht_sign,
    has_traffic_sign,
    has_traffic_sign_with_modifier,
    parse_traffic_sign,
)

REPO = Path(__file__).resolve().parents[2]
CASES = Path(__file__).resolve().parent / "traffic_sign_cases.tsv"

# Every Python file that checks a way for a sign. A new user goes here and into the docstring of the module.
USERS = [
    "processing/scripts/prepare_tilda_routing.py",
    "befahrungsbedarf/build.py",
    "ren-kartierung-tracks/build_kartierung_tracks.py",
]


def read_cases():
    with CASES.open(encoding="utf-8", newline="") as file:
        lines = (line for line in file if not line.startswith("#"))
        return [tuple(row) for row in csv.reader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)]


class ParseTrafficSignTest(unittest.TestCase):
    def test_semicolon_separates_signs_comma_attaches_modifiers(self):
        self.assertEqual(
            parse_traffic_sign("DE:250,1022-10;240"),
            [TrafficSign("250", modifiers=(TrafficSign("1022-10"),)), TrafficSign("240")],
        )

    def test_country_prefix_anywhere(self):
        self.assertEqual(parse_traffic_sign("DE:239,DE:1022-10"), parse_traffic_sign("DE:239,1022-10"))
        self.assertEqual(parse_traffic_sign("Grünanlage,DE:240"), [TrafficSign("Grünanlage"), TrafficSign("240")])

    def test_brackets_and_quotes_protect_separators(self):
        signs = parse_traffic_sign("DE:242,1040-30[Mo,Tu,Fr 06:00-10:00],1022-10")
        self.assertEqual(
            signs,
            [TrafficSign("242.1", modifiers=(TrafficSign("1040-30", "Mo,Tu,Fr 06:00-10:00"), TrafficSign("1022-10")))],
        )
        self.assertEqual(
            parse_traffic_sign('DE:"Gehwegschäden";242.1'), [TrafficSign('"Gehwegschäden"'), TrafficSign("242.1")]
        )
        self.assertEqual(parse_traffic_sign("DE:277.1;274[30]"), [TrafficSign("277.1"), TrafficSign("274", "30")])

    def test_key_is_removed(self):
        self.assertEqual(parse_traffic_sign("traffic_sign=DE:241-30"), [TrafficSign("241-30")])

    def test_free_text(self):
        self.assertEqual(parse_traffic_sign("none"), [TrafficSign("none")])
        self.assertEqual(parse_traffic_sign("Grünanlage"), [TrafficSign("Grünanlage")])
        self.assertEqual(
            parse_traffic_sign("Grünanlage,Rad erlaubt"),
            [TrafficSign("Grünanlage", modifiers=(TrafficSign("Rad erlaubt"),))],
        )
        self.assertEqual(
            parse_traffic_sign("Fußgänger haben Vorrang;Fahrrad erlaubt"),
            [TrafficSign("Fußgänger haben Vorrang"), TrafficSign("Fahrrad erlaubt")],
        )

    def test_empty(self):
        for value in (None, float("nan"), "", "nan"):
            self.assertEqual(parse_traffic_sign(value), [])


class HasTrafficSignTest(unittest.TestCase):
    def test_signs_after_semicolon(self):
        self.assertTrue(has_traffic_sign("DE:250,1022-10;240", "240"))
        self.assertTrue(has_traffic_sign("DE:237;239", "237"))
        self.assertTrue(has_traffic_sign("DE:237;239", "239"))
        self.assertTrue(has_traffic_sign("DE:250;239;205", "239"))
        self.assertTrue(has_traffic_sign("none;DE:237", "237"))

    def test_exact_ids(self):
        self.assertFalse(has_traffic_sign("DE:2401", "240"))
        self.assertFalse(has_traffic_sign("DE:1022-10", "1022"))
        self.assertTrue(has_traffic_sign("DE:239,1022-10", "1022-10"))
        self.assertFalse(has_traffic_sign("DE:240,1000-31", "1000"))

    def test_redirects(self):
        self.assertTrue(has_traffic_sign("DE:242,1022-10", "242.1"))
        self.assertTrue(has_traffic_sign("DE:242.1,1022-10", "242"))
        self.assertTrue(has_traffic_sign("DE:241", "241-30"))
        self.assertTrue(has_traffic_sign("DE:241-31", "241-30"))
        self.assertTrue(has_traffic_sign("DE:241-31,1000-31", "241-31"))

    def test_free_text_is_no_sign(self):
        for value in ("none", "never", "Grünanlage", "Grünanlage,Rad erlaubt", None, float("nan")):
            self.assertFalse(has_traffic_sign(value, "240"), value)


class HasTrafficSignWithModifierTest(unittest.TestCase):
    def test_modifier_belongs_to_main_sign(self):
        self.assertTrue(has_traffic_sign_with_modifier("DE:239,1022-10", "239", "1022-10"))
        self.assertTrue(has_traffic_sign_with_modifier("DE:239,DE:1022-10", "239", "1022-10"))
        self.assertTrue(has_traffic_sign_with_modifier("DE:239,1022-10,1000-31", "239", "1022-10"))
        self.assertTrue(has_traffic_sign_with_modifier('DE:239,1022-10;"Gehwegschäden"', "239", "1022-10"))
        self.assertTrue(has_traffic_sign_with_modifier("DE:242.1,1022-10", "242", "1022-10"))
        self.assertTrue(has_traffic_sign_with_modifier("DE:242,1022-10", "242.1", "1022-10"))

    def test_modifier_of_another_sign_does_not_count(self):
        self.assertFalse(has_traffic_sign_with_modifier("DE:1022-10;239,1000-31", "239", "1022-10"))
        self.assertFalse(has_traffic_sign_with_modifier("DE:1022-10;239", "239", "1022-10"))
        self.assertFalse(has_traffic_sign_with_modifier("DE:239;238,1022-10", "239", "1022-10"))
        self.assertFalse(has_traffic_sign_with_modifier("DE:250,1022-10;240", "240", "1022-10"))
        self.assertFalse(has_traffic_sign_with_modifier("DE:239", "239", "1022-10"))

    def test_end_sign_is_another_sign(self):
        self.assertFalse(has_traffic_sign_with_modifier("DE:242.2,1022-10", "242", "1022-10"))


class SignFamilyTest(unittest.TestCase):
    def test_shared_cases(self):
        for value, sign, expected in read_cases():
            with self.subTest(value=value, sign=sign):
                self.assertEqual(has_traffic_sign(value, sign), {"yes": True, "no": False}[expected])

    def test_shared_cases_cover_every_family(self):
        """Rust has its own copy of the families; the shared cases catch a copy that differs."""
        cases = read_cases()
        for variant, sign in SIGN_FAMILIES.items():
            self.assertTrue(any(v.startswith(f"DE:{variant}") and s == sign for v, s, _ in cases), variant)


class PflichtSignTest(unittest.TestCase):
    def test_variants_and_directions(self):
        for sign in ("DE:237", "DE:240", "DE:241", "DE:241-30", "DE:241-31"):
            self.assertTrue(has_pflicht_sign(sign, None, None), sign)
            self.assertTrue(has_pflicht_sign(None, sign, "none"), sign)
            self.assertTrue(has_pflicht_sign(float("nan"), None, sign), sign)
        self.assertFalse(has_pflicht_sign("DE:239,1022-10", None, "none"))

    def test_matching_rule_uses_the_same_signs(self):
        config = tomllib.loads((REPO / "processing/map-matching/config/default.toml").read_text(encoding="utf-8"))
        lists = [r["loser"]["traffic_sign_none"] for r in config["rules"]["prefer"] if "traffic_sign_none" in r["loser"]]
        self.assertEqual(lists, [list(PFLICHT_SIGNS)])


class UsersTest(unittest.TestCase):
    def test_users_import_the_module(self):
        for path in USERS:
            text = (REPO / path).read_text(encoding="utf-8")
            with self.subTest(path=path):
                self.assertIn("from helpers.traffic_signs import", text)
                self.assertNotRegex(text, r"def has_traffic_sign|237.{1,6}240.{1,6}241.{0,3}[)\]]")


if __name__ == "__main__":
    unittest.main()
