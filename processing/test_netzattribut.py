#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für helpers/netzattribut.py (Netzattribut, alle(), namen()) und helpers/hauptverkehrsstrasse.py.

    .venv/bin/python processing/test_netzattribut.py
"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import hauptverkehrsstrasse, netzattribut, routen_fernradweg  # noqa: E402
from helpers.netzattribut import Netzattribut  # noqa: E402

ROUTEN = routen_fernradweg.NETZATTRIBUT
KEIN = routen_fernradweg.KEIN_RADFERNWEG


class UngueltigTest(unittest.TestCase):
    def test_einzelwert(self):
        attr = Netzattribut("a", ("x", "y"))
        maske = attr.ungueltig(pd.Series(["x", "y", "z", "", None, np.nan]))
        self.assertEqual(maske.tolist(), [False, False, True, True, True, True])

    def test_mehrfachwerte_gueltig(self):
        serie = pd.Series(["Berlin-Dresden", "Berlin-Dresden; Spreeradweg", KEIN, "Havelradweg; Spreeradweg; DahmeRadweg"])
        self.assertFalse(ROUTEN.ungueltig(serie).any())

    def test_mehrfachwerte_ungueltig(self):
        serie = pd.Series(["Berlin-Dresden; Unbekannt", "Unbekannt", "Spreeradweg;Havelradweg", "Spreeradweg; "])
        self.assertTrue(ROUTEN.ungueltig(serie).all())

    def test_mehrfachwerte_leer(self):
        serie = pd.Series(["", None, np.nan])
        self.assertTrue(ROUTEN.ungueltig(serie).all())


class FuelleLeerTest(unittest.TestCase):
    def test_leere_werte_werden_ersetzt(self):
        serie = pd.Series(["Spreeradweg", None, np.nan, ""])
        self.assertEqual(ROUTEN.fuelle_leer(serie).tolist(), ["Spreeradweg", KEIN, KEIN, KEIN])

    def test_ohne_leer_wert_unveraendert(self):
        serie = pd.Series(["x", None, ""])
        ergebnis = Netzattribut("a", ("x",)).fuelle_leer(serie)
        self.assertEqual(ergebnis.iloc[0], "x")
        self.assertTrue(pd.isna(ergebnis.iloc[1]))
        self.assertEqual(ergebnis.iloc[2], "")

    def test_eingabe_bleibt_unveraendert(self):
        serie = pd.Series([None, "Spreeradweg"])
        ROUTEN.fuelle_leer(serie)
        self.assertTrue(pd.isna(serie.iloc[0]))


class PruefeTest(unittest.TestCase):
    def gdf(self, werte):
        return gpd.GeoDataFrame({"routen_fernradweg": werte})

    def test_gueltig(self):
        ROUTEN.pruefe(self.gdf(["Berlin-Dresden; Spreeradweg", KEIN]), "B")

    def test_fehlende_spalte(self):
        with self.assertRaisesRegex(ValueError, "B: Spalte routen_fernradweg fehlt"):
            ROUTEN.pruefe(gpd.GeoDataFrame({"andere": [1]}), "B")

    def test_ungueltige_werte(self):
        with self.assertRaisesRegex(ValueError, r"C: 2 Zeilen mit leerem oder ungültigem routen_fernradweg.*Unbekannt"):
            ROUTEN.pruefe(self.gdf([KEIN, "Unbekannt", ""]), "C")


class AlleTest(unittest.TestCase):
    def test_reihenfolge(self):
        self.assertEqual(netzattribut.namen(), ["radverkehrsnetz", "routen_fernradweg", "hauptverkehrsstrasse"])
        self.assertEqual([a.name for a in netzattribut.alle()], netzattribut.namen())

    def test_routen_fernradweg_definition(self):
        self.assertEqual(ROUTEN.leer_wert, KEIN)
        self.assertEqual(ROUTEN.trennzeichen, "; ")
        self.assertIn(KEIN, ROUTEN.werte)


class HauptverkehrsstrasseTest(unittest.TestCase):
    def bestimme(self, quellen, klassen):
        return hauptverkehrsstrasse.bestimme(pd.Series(quellen), pd.Series(klassen)).tolist()

    def test_hauptstrassennetz_klasse_i_bis_iii(self):
        self.assertEqual(self.bestimme(["hauptstrassennetz"] * 3, ["I", "II", "III"]), ["ja", "ja", "ja"])

    def test_klasse_iv_ist_nein(self):
        self.assertEqual(self.bestimme(["hauptstrassennetz"], ["IV"]), ["nein"])

    def test_ohne_hauptstrassennetz_ist_nein(self):
        self.assertEqual(self.bestimme(["detailnetz", "radnetz;detailnetz"], ["I", "II"]), ["nein", "nein"])

    def test_mehrere_quellen(self):
        self.assertEqual(self.bestimme(["detailnetz;hauptstrassennetz"], ["II"]), ["ja"])

    def test_none_und_nan(self):
        self.assertEqual(self.bestimme([None, np.nan, "hauptstrassennetz"], ["I", "I", None]), ["nein", "nein", "nein"])


if __name__ == "__main__":
    unittest.main()
