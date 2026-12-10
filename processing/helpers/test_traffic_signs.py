#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for reading OSM traffic_sign values (traffic_signs.py), with values from the TILDA bikelanes export.

    cd processing/helpers && ../../.venv/bin/python -m unittest test_traffic_signs
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from traffic_signs import (  # noqa: E402
    TrafficSign,
    has_traffic_sign,
    has_traffic_sign_with_modifier,
    parse_traffic_sign,
)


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
        self.assertFalse(has_traffic_sign("DE:241-31", "241-30"))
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


if __name__ == "__main__":
    unittest.main()
