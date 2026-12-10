#!/usr/bin/env python3
"""
Self-test for helpers/gruenanlagen.py and scripts/flag_gruenanlagen.py (synthetic data, writes only to temporary
directories).

    .venv/bin/python processing/test_gruenanlagen.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio
from shapely.geometry import LineString, box

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
from helpers import gruenanlagen as g  # noqa: E402
import flag_gruenanlagen  # noqa: E402

CRS = "EPSG:25833"


def flaechen():
    # Park A: x 0..100, park B right next to it: x 100..200, both y 0..100
    return gpd.GeoDataFrame(
        {"name": ["Park A", "Park B"], "id": ["001", "002"], "widmung": ["gewidmet", None]},
        geometry=[box(0, 0, 100, 100), box(100, 0, 200, 100)],
        crs=CRS,
    )


def linien():
    return gpd.GeoDataFrame(
        {
            "element_nr": ["innen", "rand", "halb", "knapp", "zwei", "aussen", "leer"],
            "fuehr_nr": ["1", "2", "3", "4", "5", "6", "7"],
            "fuehr": ["Radweg"] * 7,
        },
        geometry=[
            LineString([(10, 50), (90, 50)]),  # fully inside A
            LineString([(10, 100), (90, 100)]),  # on the boundary of A: length inside is 0
            LineString([(-40, 50), (60, 50)]),  # 59.5 % in A (areas shrunk by 0.5 m)
            LineString([(-60, 50), (40, 50)]),  # 39.5 % in A
            LineString([(80, 50), (190, 50)]),  # 20 m in A, 90 m in B: B first
            LineString([(300, 50), (400, 50)]),  # outside
            LineString([(-10, -10), (-10, -10)]),  # zero length
        ],
        crs=CRS,
    )


A = "Park A (001) (gewidmet)"
B = "Park B (002) (Widmung ohne Angabe)"


class TestMarkiere(unittest.TestCase):
    def setUp(self):
        self.werte = g.markiere(linien(), flaechen()).set_axis(linien()["element_nr"])

    def test_bezeichnung_und_schwelle(self):
        self.assertEqual(self.werte["innen"], A)
        self.assertEqual(self.werte["halb"], A)
        # 39.5 % inside: below the threshold, no value
        self.assertTrue(pd.isna(self.werte["knapp"]))

    def test_mehrere_nach_laenge(self):
        self.assertEqual(self.werte["zwei"], f"{B}; {A}")

    def test_leer(self):
        for kante in ("rand", "aussen", "leer"):
            self.assertTrue(pd.isna(self.werte[kante]), kante)

    def test_ueberlappung_zaehlt_einmal(self):
        # Two copies of the same 40 m strip: 40 % inside, not 80 %
        doppelt = gpd.GeoDataFrame(
            {"name": ["X", "Y"], "id": ["010", "011"], "widmung": ["gewidmet", "gewidmet"]},
            geometry=[box(0, 0, 41, 100), box(0, 0, 41, 100)],
            crs=CRS,
        )
        linie = gpd.GeoDataFrame(geometry=[LineString([(0.5, 50), (100.5, 50)])], crs=CRS)
        self.assertTrue(pd.isna(g.markiere(linie, doppelt).iloc[0]))

    def test_kurz_innen_hat_namen(self):
        # 0.8 m long and fully inside: below MIN_LAENGE_M, still named
        linie = gpd.GeoDataFrame(geometry=[LineString([(50, 50), (50.8, 50)])], crs=CRS)
        self.assertEqual(g.markiere(linie, flaechen()).iloc[0], A)

    def test_index_bleibt(self):
        gdf = linien().set_index(linien().index + 100)
        self.assertEqual(list(g.markiere(gdf, flaechen()).index), list(gdf.index))

    def test_ohne_treffer(self):
        self.assertTrue(g.markiere(linien().iloc[[5]], flaechen()).isna().all())


class TestErgaenze(unittest.TestCase):
    def test_spalte_nach_fuehr_nr(self):
        spalten = list(g.ergaenze(linien(), flaechen()).columns)
        self.assertEqual(spalten[spalten.index("fuehr_nr") + 1], g.IN_GRUENANLAGE)
        self.assertEqual(spalten[-1], "geometry")

    def test_zweimal_gleich(self):
        einmal = g.ergaenze(linien(), flaechen())
        zweimal = g.ergaenze(einmal, flaechen())
        self.assertEqual(list(einmal.columns), list(zweimal.columns))
        self.assertTrue(einmal.drop(columns="geometry").equals(zweimal.drop(columns="geometry")))


class TestSkript(unittest.TestCase):
    def test_datei_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            for endung in ("fgb", "gpkg"):
                pfad = Path(tmp) / f"daten.{endung}"
                pyogrio.write_dataframe(linien(), pfad, layer="daten")
                flag_gruenanlagen.flagge_datei(pfad, flaechen())
                gelesen = pyogrio.read_dataframe(pfad).set_index("element_nr")  # FlatGeobuf sorts spatially
                self.assertEqual(gelesen.loc["innen", g.IN_GRUENANLAGE], A)
                self.assertTrue(pd.isna(gelesen.loc["rand", g.IN_GRUENANLAGE]))
                self.assertEqual([name for name, _ in pyogrio.list_layers(pfad)], ["daten"])
                self.assertFalse(any(p.name.startswith("daten.tmp") for p in Path(tmp).iterdir()))


if __name__ == "__main__":
    unittest.main()
