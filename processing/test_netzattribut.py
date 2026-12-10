#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für helpers/netzattribut.py (Netzattribut, alle(), namen(), spalten_c()), helpers/hauptverkehrsstrasse.py
helpers/kante_quelle.py und helpers/netz_aenderung.py.

    .venv/bin/python processing/test_netzattribut.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import hauptverkehrsstrasse, kante_quelle, netz_aenderung, netzattribut, routen_fernradweg  # noqa: E402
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
        self.assertEqual(netzattribut.namen(),
                         ["radverkehrsnetz", "routen_fernradweg", "hauptverkehrsstrasse", "kante_quelle",
                          "netz_aenderung"])
        self.assertEqual([a.name for a in netzattribut.alle()], netzattribut.namen())

    def test_routen_fernradweg_definition(self):
        self.assertEqual(ROUTEN.leer_wert, KEIN)
        self.assertEqual(ROUTEN.trennzeichen, "; ")
        self.assertIn(KEIN, ROUTEN.werte)


    def test_spalten_c(self):
        # kante_quelle und netz_aenderung haben je element_nr nur einen Wert, deshalb keine Anteile
        self.assertEqual(netzattribut.spalten_c("_anteile"),
                         ["radverkehrsnetz", "radverkehrsnetz_anteile", "routen_fernradweg",
                          "routen_fernradweg_anteile", "hauptverkehrsstrasse", "hauptverkehrsstrasse_anteile",
                          "kante_quelle", "netz_aenderung"])


class KanteQuelleTest(unittest.TestCase):
    def bestimme(self, **spalten):
        return kante_quelle.bestimme(gpd.GeoDataFrame(spalten)).tolist()

    def test_jede_netzquelle_hat_einen_gueltigen_wert(self):
        werte = self.bestimme(quelle=list(kante_quelle.AUS_NETZ))
        self.assertEqual(werte, ["Senatsnetz", "Detailnetz für Radfernweg (automatisch)",
                                 "Detailnetz für Radfernweg (von Hand)", "Neu gezeichnet"])
        self.assertFalse(kante_quelle.NETZATTRIBUT.ungueltig(pd.Series(werte)).any())

    def test_ohne_spalte_senatsnetz(self):
        self.assertEqual(self.bestimme(element_nr=["a", "b"]), ["Senatsnetz", "Senatsnetz"])

    def test_unbekannt_und_leer_bleiben_ungueltig(self):
        werte = pd.Series(self.bestimme(quelle=["anderswo", None, ""]))
        self.assertEqual(werte[0], "anderswo")
        self.assertTrue(kante_quelle.NETZATTRIBUT.ungueltig(werte).all())


KANTEN_CSV = """element_nr,im_netz_bis,aenderung,aenderung_seit
0001_0002.01,,neu,2026-12-08
0002_0003.01,,umgestuft,2026-12-08
0003_0004.01,,,
0004_0005.01,,neu,2026-09-29
0005_0006.01,2026-12-08,neu,2026-12-08
0005_0006.01,,,
0006_0007.01,,anders,2026-12-08
"""


class NetzAenderungTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pfad = Path(tmp.name) / "kanten.csv"
        self.pfad.write_text(KANTEN_CSV, encoding="utf-8")
        netz_aenderung._gewarnt.clear()

    def bestimme(self, element_nr, **kwargs):
        netz = gpd.GeoDataFrame({"element_nr": element_nr}, index=range(10, 10 + len(element_nr)))
        return netz_aenderung.bestimme(netz, **{"pfad": self.pfad, "stand": "2026-12-08", **kwargs})

    def test_werte_sind_gueltig_und_ohne_anteile(self):
        self.assertEqual(netz_aenderung.WERTE, ("Neu im Radverkehrsnetz", "Netzklasse geändert", "Unverändert"))
        self.assertFalse(netz_aenderung.NETZATTRIBUT.anteile)
        self.assertFalse(netz_aenderung.NETZATTRIBUT.ungueltig(pd.Series(netz_aenderung.WERTE)).any())

    def test_labels_je_aenderung(self):
        ergebnis = self.bestimme(["0001_0002.01", "0002_0003.01", "0003_0004.01"])
        self.assertEqual(ergebnis.tolist(), ["Neu im Radverkehrsnetz", "Netzklasse geändert", "Unverändert"])
        self.assertEqual(ergebnis.index.tolist(), [10, 11, 12])

    def test_aenderung_eines_anderen_stands_ist_unveraendert(self):
        self.assertEqual(self.bestimme(["0004_0005.01"]).tolist(), ["Unverändert"])
        # Mit dem älteren Stand als Stand der Pipeline zählt dieselbe Zeile
        self.assertEqual(self.bestimme(["0004_0005.01", "0001_0002.01"], stand="2026-09-29").tolist(),
                         ["Neu im Radverkehrsnetz", "Unverändert"])

    def test_nur_die_aktive_zeile_zaehlt(self):
        self.assertEqual(self.bestimme(["0005_0006.01"]).tolist(), ["Unverändert"])

    def test_kante_nicht_in_der_datei(self):
        self.assertEqual(self.bestimme(["9999_9999.01"]).tolist(), ["Unverändert"])

    def test_unbekannte_aenderung_bleibt_ungueltig(self):
        ergebnis = self.bestimme(["0006_0007.01"])
        self.assertEqual(ergebnis.tolist(), ["anders"])
        self.assertTrue(netz_aenderung.NETZATTRIBUT.ungueltig(ergebnis).all())

    def test_ohne_datei_unveraendert_und_eine_warnung(self):
        fehlt = self.pfad.with_name("fehlt.csv")
        with self.assertLogs(level="WARNING") as log:
            self.assertEqual(self.bestimme(["0001_0002.01", "x"], pfad=fehlt).tolist(), ["Unverändert"] * 2)
            self.bestimme(["x"], pfad=fehlt)
        self.assertEqual(len(log.records), 1)
        self.assertIn("fehlt.csv", log.output[0])

    def test_datei_ohne_spalten_bricht_ab(self):
        self.pfad.write_text("element_nr,im_netz_bis\n0001_0002.01,\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "aenderung, aenderung_seit"):
            self.bestimme(["0001_0002.01"])

    def test_standard_stand_ist_der_der_pipeline(self):
        stand = netz_aenderung.standard_stand()  # puts data/ on sys.path
        from download_inputs import RADVERKEHRSNETZ_STAND
        self.assertEqual(stand, RADVERKEHRSNETZ_STAND)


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
