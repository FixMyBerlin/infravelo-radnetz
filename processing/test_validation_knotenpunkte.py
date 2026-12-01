#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for the node checks K-NULL and K-OFFEN (validation/checks/knotenpunkte.py) with a small frame.

    .venv/bin/python processing/test_validation_knotenpunkte.py
"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import Point

sys.path.append(str(Path(__file__).resolve().parent))

from validation.checks import knotenpunkte as k  # noqa: E402


class Ctx:
    def __init__(self, gdf):
        self.gdf = gdf

    def datensatz(self, ds):
        return self.gdf


def nodes(rows):
    gdf = gpd.GeoDataFrame(rows, geometry=[Point(i, 0) for i in range(len(rows))], crs="EPSG:25833")
    gdf["_key"] = [row["id"] for row in rows]
    return gdf


MARKS = {mark: "keine" for mark in k.MARKIERUNGEN}


def row(node_id, stand, nichtbetrachten, marks=MARKS, **extra):
    return {"id": node_id, "bewertungsstand": stand, "KP_Nichtbetrachten": nichtbetrachten, "LSA_KP": 0,
            "Bezirksnummer": "01", "Mapillary-ID": None, "Kommentar": None, **marks, **extra}


class KnotenpunktChecksTest(unittest.TestCase):
    def test_null_skips_open_nodes_and_marks_of_ignored_nodes(self):
        no_marks = {mark: None for mark in k.MARKIERUNGEN}
        gdf = nodes([
            row("offen", "offen", None, no_marks, LSA_KP=None),
            row("ignored", "App", 1, no_marks),
            row("ok", "2025", 0),
            row("gap", "App", 0, {**MARKS, "Furt_rot": None}, LSA_KP=None),
        ])
        result = k.keine_null_werte(Ctx(gdf), "K")
        self.assertEqual(result.geprueft, 3)
        self.assertEqual(sorted(zip(result.verstoesse["objekt"], result.verstoesse["detail"])),
                         [("gap", "Furt_rot"), ("gap", "LSA_KP")])

    def test_offen_counts_open_nodes(self):
        gdf = nodes([row("a", "offen", None), row("b", "App", 0), row("c", "offen", None)])
        result = k.offene_knoten(Ctx(gdf), "K")
        self.assertEqual(sorted(result.verstoesse["objekt"]), ["a", "c"])

    def test_offen_reports_missing_column(self):
        gdf = nodes([row("a", "App", 0)]).drop(columns="bewertungsstand")
        self.assertEqual(list(k.offene_knoten(Ctx(gdf), "K").verstoesse["detail"]), ["fehlt"])


if __name__ == "__main__":
    unittest.main()
