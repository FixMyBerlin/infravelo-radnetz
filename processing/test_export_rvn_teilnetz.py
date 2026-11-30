#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für scripts/export_rvn_teilnetz.py und die RVN-Teilnetz-Konvertierung in scripts/convert_to_geojson.py
(synthetische Daten, geschrieben wird nur in temporäre Verzeichnisse).

    .venv/bin/python processing/test_export_rvn_teilnetz.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pyogrio
from shapely.geometry import LineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import export_rvn_teilnetz as ex  # noqa: E402
import convert_to_geojson as cg  # noqa: E402

KLASSEN = ["Radvorrangnetz", "Ergänzungsnetz", "Radschnellverbindung", None]


def kanten(spalten_zusatz=None):
    n = len(KLASSEN)
    gdf = gpd.GeoDataFrame(
        {
            "afid": [10, 20, 30, 40],
            "element_nr": ["1", "2", "3", "4"],
            "ri": [0, 0, 1, 1],
            "radverkehrsnetz": KLASSEN,
            "radverkehrsnetz_anteile": ["a", "b", "c", "d"],
            "fuehr": ["x"] * n,
            "tilda_id": ["way/1", "way/2", "way/3", None],
            "tilda_ids": ["way/1;way/7", "way/2", "", None],
        },
        geometry=[LineString([(i, 0), (i + 1, 0)]) for i in range(n)],
        crs="EPSG:25833",
    )
    return gdf


class TestDateien(unittest.TestCase):
    def test_pfade(self):
        self.assertEqual(ex.dateien("ren"), {
            "A": "output/map-matching-ren/matched_tilda_ways.fgb",
            "B": "output/snapping_converted_bikelanes_ren.fgb",
            "C": "output/aggregated_rvn_final_ren.gpkg"})
        self.assertEqual(ex.dateien("rvn"), {
            "A": "output/map-matching/matched_tilda_ways.fgb",
            "B": "output/snapping_converted_bikelanes.fgb",
            "C": "output/aggregated_rvn_final.gpkg"})
        self.assertEqual(ex.dateien("ren", "neukoelln"), {
            "A": "output/map-matching-ren/matched_tilda_ways_neukoelln.fgb",
            "B": "output/snapping_converted_bikelanes_ren_neukoelln.fgb",
            "C": "output/aggregated_rvn_final_ren_neukoelln.gpkg"})
        self.assertEqual(ex.dateien("rvn", "neukoelln"), {
            "A": "output/map-matching/matched_tilda_ways_neukoelln.fgb",
            "B": "output/snapping_converted_bikelanes_neukoelln.fgb",
            "C": "output/aggregated_rvn_final_neukoelln.gpkg"})


class TestFilter(unittest.TestCase):
    def test_nur_vorrang(self):
        erg = ex.nur_vorrang(kanten(), "B")
        self.assertEqual(list(erg.afid), [10])

    def test_fehlende_spalte(self):
        with self.assertRaises(ValueError):
            ex.nur_vorrang(kanten().drop(columns=["radverkehrsnetz"]), "B")

    def test_kein_vorrang(self):
        gdf = kanten()
        gdf = gdf[gdf.radverkehrsnetz != "Radvorrangnetz"]
        with self.assertRaises(ValueError):
            ex.nur_vorrang(gdf, "B")

    def test_layername_nie_tmp(self):
        with tempfile.TemporaryDirectory() as tmp:
            ren = Path(tmp) / "aggregated_rvn_final_ren.gpkg"
            pyogrio.write_dataframe(kanten(), ren, layer=ren.stem, driver="GPKG")
            rvn = Path(tmp) / "aggregated_rvn_final.gpkg"
            ex.exportiere_gpkg(ren, rvn, "C")
            self.assertEqual([str(n) for n in pyogrio.list_layers(rvn)[:, 0]], ["aggregated_rvn_final"])
            knoten = gpd.GeoDataFrame({"radverkehrsnetz": ["Radvorrangnetz"]}, geometry=[Point(390000, 5820000)],
                                      crs="EPSG:25833")
            pyogrio.write_dataframe(knoten, Path(tmp) / "k.gpkg", layer=ex.KNOTEN_LAYER, driver="GPKG")
            _, _, geojson = ex.exportiere_knoten(Path(tmp) / "k.gpkg", Path(tmp) / "k_rvn.gpkg")
            self.assertEqual(pyogrio.read_info(geojson)["layer_name"], "k_rvn")

    def test_knoten(self):
        knoten = gpd.GeoDataFrame({"lfd_nr": [1, 2, 3], "radverkehrsnetz": ["Radvorrangnetz", "Ergänzungsnetz", None]},
                                  geometry=[Point(i, 0) for i in range(3)], crs="EPSG:25833")
        self.assertEqual(list(ex.nur_vorrang(knoten, "Knoten").lfd_nr), [1])
        with self.assertRaises(ValueError):
            ex.nur_vorrang(knoten.drop(columns=["radverkehrsnetz"]), "Knoten")

    def test_tilda_ids(self):
        gdf = gpd.GeoDataFrame({"tilda_id": ["way/1", None, ""], "tilda_ids": ["way/1;way/2", "way/3", None]},
                               geometry=[Point(0, 0)] * 3)
        self.assertEqual(ex.tilda_ids(gdf), {"way/1", "way/2", "way/3"})
        self.assertEqual(ex.tilda_ids(gdf.iloc[:0]), set())

    def test_nur_tilda_wege(self):
        a = gpd.GeoDataFrame({"tilda_id": ["way/1", "way/2", "way/9"]}, geometry=[Point(i, 0) for i in range(3)])
        self.assertEqual(list(ex.nur_tilda_wege(a, {"way/1", "way/9"}).tilda_id), ["way/1", "way/9"])


class TestRoundtrip(unittest.TestCase):
    def test_c(self):
        for clip in (None, "neukoelln"):
            with self.subTest(clip=clip), tempfile.TemporaryDirectory() as tmp:
                zusatz = f"_{clip}" if clip else ""
                ren = Path(tmp) / f"aggregated_rvn_final_ren{zusatz}.gpkg"
                rvn = Path(tmp) / "out" / f"aggregated_rvn_final{zusatz}.gpkg"
                pyogrio.write_dataframe(kanten(), ren, layer=ren.stem, driver="GPKG")
                gesamt, anzahl = ex.exportiere_gpkg(ren, rvn, "C")
                self.assertEqual((gesamt, anzahl), (4, 1))
                self.assertEqual([str(n) for n in pyogrio.list_layers(rvn)[:, 0]], [f"aggregated_rvn_final{zusatz}"])
                ergebnis = pyogrio.read_dataframe(rvn)
                self.assertEqual(list(ergebnis.columns), list(pyogrio.read_dataframe(ren).columns))
                self.assertEqual(set(ergebnis.radverkehrsnetz), {"Radvorrangnetz"})
                self.assertEqual(list(ergebnis.afid), [10])
                self.assertFalse(list(rvn.parent.glob("*.tmp.*")))

    def test_b(self):
        with tempfile.TemporaryDirectory() as tmp:
            ren = Path(tmp) / "snapping_converted_bikelanes_ren.fgb"
            rvn = Path(tmp) / "snapping_converted_bikelanes.fgb"
            pyogrio.write_dataframe(kanten(), ren, layer=ren.stem)
            gesamt, anzahl, b_rvn = ex.exportiere_fgb(ren, rvn, lambda g: ex.nur_vorrang(g, "B"))
            self.assertEqual((gesamt, anzahl), (4, 1))
            self.assertEqual(list(pyogrio.read_info(rvn)["fields"]), list(pyogrio.read_info(ren)["fields"]))
            self.assertEqual(pyogrio.read_info(rvn)["layer_name"], rvn.stem)  # wie beim alten Zweig --netz rvn
            self.assertEqual(ex.tilda_ids(b_rvn), {"way/1", "way/7"})

    def test_knoten(self):
        with tempfile.TemporaryDirectory() as tmp:
            ren = Path(tmp) / "knotenpunkte_abgabe.gpkg"
            rvn = Path(tmp) / "knotenpunkte_abgabe_rvn.gpkg"
            knoten = gpd.GeoDataFrame({"lfd_nr": [1, 2], "radverkehrsnetz": ["Radvorrangnetz", "Ergänzungsnetz"]},
                                      geometry=[Point(390000, 5820000), Point(390010, 5820000)], crs="EPSG:25833")
            pyogrio.write_dataframe(knoten, ren, layer="knotenpunkte", driver="GPKG")
            gesamt, anzahl, geojson = ex.exportiere_knoten(ren, rvn)
            self.assertEqual((gesamt, anzahl), (2, 1))
            self.assertTrue(geojson.exists())
            self.assertEqual(pyogrio.read_dataframe(geojson).crs.to_epsg(), 4326)
            self.assertEqual(list(pyogrio.read_dataframe(rvn, layer="knotenpunkte").columns),
                             list(pyogrio.read_dataframe(ren, layer="knotenpunkte").columns))


class TestConvertRvnTeilnetz(unittest.TestCase):
    def _lauf(self, rvn_neuer, ren_fehlt=False):
        with tempfile.TemporaryDirectory() as tmp:
            alt = os.getcwd()
            os.chdir(tmp)
            try:
                for pfad in [p for p, _ in cg.default_files("ren")] + [p for p, _ in cg.default_files("rvn")]:
                    Path(pfad).parent.mkdir(parents=True, exist_ok=True)
                    Path(pfad).write_text("x")
                for (ren, _), (rvn, _) in zip(cg.default_files("ren"), cg.default_files("rvn")):
                    os.utime(ren, (1000, 1000))
                    os.utime(rvn, (2000, 2000) if rvn_neuer else (500, 500))
                if ren_fehlt:
                    os.remove(cg.default_files("ren")[0][0])
                return cg.rvn_teilnetz_files()
            finally:
                os.chdir(alt)

    def test_veraltet_uebersprungen(self):
        self.assertEqual(self._lauf(False), [])

    def test_ren_gegenstueck_fehlt_uebersprungen(self):
        self.assertEqual([n for _, n in self._lauf(True, ren_fehlt=True)],
                         ["snapping_converted_bikelanes", "aggregated_rvn_final"])

    def test_neuer_enthalten(self):
        self.assertEqual([n for _, n in self._lauf(True)],
                         ["matched_tilda_ways", "snapping_converted_bikelanes", "aggregated_rvn_final"])


if __name__ == "__main__":
    unittest.main()
