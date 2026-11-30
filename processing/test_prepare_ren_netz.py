#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für scripts/prepare_ren_netz.py und helpers/netz_vertrag.py (synthetische Netze, EPSG:25833).

    .venv/bin/python processing/test_prepare_ren_netz.py
"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, MultiLineString, Point

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
import prepare_ren_netz as prn  # noqa: E402
from helpers import netz_vertrag, routen_fernradweg  # noqa: E402

ID = prn.vk.ID_COLUMN


def koords(geom):
    """Koordinatenlisten (LineString: eine, MultiLineString: je Teil)."""
    if isinstance(geom, MultiLineString):
        return [list(t.coords) for t in geom.geoms]
    return list(geom.coords)


def vertrags_netz(**ueberschreibe):
    """Gültiges Netz nach Vertrag mit zwei Kanten."""
    daten = {
        "element_nr": ["0001_0002.01", "0002_0003.01"],
        "strassenname": ["A-Straße", None],
        "strassenklasse": ["II", None],
        "verkehrsrichtung": ["B", None],
        "beginnt_bei_vp": ["0001", "0002"],
        "endet_bei_vp": ["0002", "0003"],
        "radverkehrsnetz": ["Radvorrangnetz", "Kein Radverkehrsnetz vorhanden"],
        "routen_fernradweg": ["Spreeradweg", routen_fernradweg.KEIN_RADFERNWEG],
        "hauptverkehrsstrasse": ["ja", "nein"],
    }
    daten.update(ueberschreibe)
    geom = daten.pop("geometry", [LineString([(0, 0), (10, 0)]), MultiLineString([[(10, 0), (20, 0)]])])
    return gpd.GeoDataFrame(daten, geometry=geom, crs=25833)


def quelle(**ueberschreibe):
    """Synthetische REN+-Quelle: eine Kante 0001 -> 0002 von (0,0) nach (100,0)."""
    daten = {
        "element_nr": ["0001_0002.01"],
        "von_knoten": ["0001"],
        "bis_knoten": ["0002"],
        "strassenname": ["A-Straße"],
        "strassenklasse": ["II"],
        "verkehrsrichtung": ["B"],
        "radverkehrsnetz": ["Radvorrangnetz"],
        "routen_fernradweg": [""],
        "hauptverkehrsstrasse": ["nein"],
        "ausgeschlossen": ["nein"],
        "lfd_nr": [1],
    }
    daten.update(ueberschreibe)
    geom = daten.pop("geometry", None) or [MultiLineString([[(0, 0), (50, 0), (100, 0)]])]
    return gpd.GeoDataFrame(daten, geometry=geom, crs=25833)


def knoten(*eintraege):
    """Knoten aus (ID, x, y)."""
    return gpd.GeoDataFrame({ID: [e[0] for e in eintraege]}, geometry=[Point(e[1], e[2]) for e in eintraege], crs=25833)


class KehreUmTest(unittest.TestCase):
    def test_linestring(self):
        self.assertEqual(koords(prn.kehre_um(LineString([(0, 0), (1, 1), (2, 0)]))), [(2, 0), (1, 1), (0, 0)])

    def test_multilinestring(self):
        geom = MultiLineString([[(0, 0), (1, 0)], [(1, 0), (2, 0)]])
        self.assertEqual(koords(prn.kehre_um(geom)), [[(2, 0), (1, 0)], [(1, 0), (0, 0)]])

    def test_zweimal_ist_original(self):
        for geom in (LineString([(0, 0), (1, 1), (2, 0)]), MultiLineString([[(0, 0), (1, 0)], [(1, 0), (2, 5)]])):
            self.assertEqual(koords(prn.kehre_um(prn.kehre_um(geom))), koords(geom))

    def test_point_fehler(self):
        with self.assertRaises(ValueError):
            prn.kehre_um(Point(0, 0))


class DreheGegenrichtungTest(unittest.TestCase):
    def test_nur_g(self):
        linie = lambda: MultiLineString([[(0, 0), (1, 0)]])
        gdf = gpd.GeoDataFrame({"verkehrsrichtung": ["B", "R", "G", None]}, geometry=[linie() for _ in range(4)], crs=25833)
        vorher = [koords(g) for g in gdf.geometry]
        out = prn.drehe_gegenrichtung(gdf)
        self.assertEqual(koords(out.geometry.iloc[2]), [[(1, 0), (0, 0)]])
        for i in (0, 1, 3):
            self.assertEqual(koords(out.geometry.iloc[i]), [[(0, 0), (1, 0)]])
        self.assertEqual(out["verkehrsrichtung"].fillna("-").tolist(), ["B", "R", "G", "-"])
        self.assertEqual([koords(g) for g in gdf.geometry], vorher)  # Eingabe unverändert

    def test_vp_nicht_getauscht(self):
        gdf = quelle(verkehrsrichtung=["G"])
        gdf["beginnt_bei_vp"], gdf["endet_bei_vp"] = ["0001"], ["0002"]
        out = prn.drehe_gegenrichtung(gdf)
        self.assertEqual((out["beginnt_bei_vp"][0], out["endet_bei_vp"][0]), ("0001", "0002"))


class VertragTest(unittest.TestCase):
    def test_gueltig(self):
        netz_vertrag.pruefe(vertrags_netz(), "Test")

    def test_leere_verkehrsrichtung_erlaubt(self):
        netz_vertrag.pruefe(vertrags_netz(verkehrsrichtung=[None, ""]), "Test")

    def fehler(self, gdf, muster):
        with self.assertRaisesRegex(ValueError, muster):
            netz_vertrag.pruefe(gdf, "Test")

    def test_fehlende_spalte(self):
        self.fehler(vertrags_netz().drop(columns=["strassenklasse"]), "strassenklasse")

    def test_zusaetzliche_spalte(self):
        gdf = vertrags_netz()
        gdf["edge_source"] = "x"
        self.fehler(gdf, "edge_source")

    def test_element_nr(self):
        self.fehler(vertrags_netz(element_nr=["a", "a"]), "element_nr")
        for leer in ("", None, "  "):
            self.fehler(vertrags_netz(element_nr=["a", leer]), "element_nr")
        self.fehler(vertrags_netz(element_nr=["a", "UNKNOWN"]), "element_nr")

    def test_leeres_beginnt_bei_vp(self):
        self.fehler(vertrags_netz(beginnt_bei_vp=["0001", None]), "beginnt_bei_vp")
        self.fehler(vertrags_netz(endet_bei_vp=["", "0003"]), "endet_bei_vp")

    def test_verkehrsrichtung(self):
        self.fehler(vertrags_netz(verkehrsrichtung=["X", "B"]), "verkehrsrichtung")

    def test_netzattribut(self):
        self.fehler(vertrags_netz(radverkehrsnetz=["Quatsch", "Radvorrangnetz"]), "radverkehrsnetz")

    def test_crs(self):
        self.fehler(vertrags_netz().to_crs(4326), "CRS")
        self.fehler(vertrags_netz().set_crs(None, allow_override=True), "CRS")

    def test_geometrie(self):
        self.fehler(vertrags_netz(geometry=[Point(0, 0), LineString([(0, 0), (1, 0)])]), "Geometrietyp")
        self.fehler(vertrags_netz(geometry=[LineString(), LineString([(0, 0), (1, 0)])]), "Geometrie")

    def test_sammelt_alle_fehler(self):
        with self.assertRaises(ValueError) as e:
            netz_vertrag.pruefe(vertrags_netz(element_nr=["a", "a"], verkehrsrichtung=["X", "B"]), "Test")
        self.assertIn("element_nr", str(e.exception))
        self.assertIn("verkehrsrichtung", str(e.exception))


class KnotenTest(unittest.TestCase):
    def netz(self, von="0001", bis="0002"):
        return quelle(von_knoten=[von], bis_knoten=[bis])

    def test_mitten_auf_kante(self):
        netz = self.netz()
        with self.assertRaisesRegex(SystemExit, "apply_app_result.py"):
            prn.pruefe_virtuelle_knoten(netz, knoten(("0054", 30, 0.5)))
        v = prn.pruefe_virtuelle_knoten(netz, knoten(("0054", 30, 0.5)), modus="warnung")
        self.assertEqual(len(v), 1)
        self.assertEqual(list(v.columns), [ID, "element_nr", "abstand_m", "station_m"])
        self.assertEqual(v[ID][0], "0054")
        self.assertAlmostEqual(v["station_m"][0], 30, delta=0.01)

    def test_gemeinsames_ende(self):
        self.assertEqual(len(prn.pruefe_virtuelle_knoten(self.netz(), knoten(("0099", 100, 0)))), 0)

    def test_nahe_am_ende(self):
        self.assertEqual(len(prn.pruefe_virtuelle_knoten(self.netz(), knoten(("0099", 99.5, 0)))), 0)

    def test_neben_der_kante(self):
        self.assertEqual(len(prn.pruefe_virtuelle_knoten(self.netz(), knoten(("0099", 50, 2)))), 0)

    def test_id_ist_von_knoten(self):
        self.assertEqual(len(prn.pruefe_virtuelle_knoten(self.netz(von="0099"), knoten(("0099", 3, 0)))), 0)

    def test_modus_ungueltig(self):
        with self.assertRaises(ValueError):
            prn.pruefe_virtuelle_knoten(self.netz(), knoten(("0099", 3, 0)), modus="x")


class VorbereitenTest(unittest.TestCase):
    ENDE = knoten(("0002", 100, 0))

    def test_spalten_und_vp(self):
        out = prn.vorbereiten(quelle(), self.ENDE, True)
        self.assertEqual(list(out.columns), netz_vertrag.SPALTEN + ["geometry"])
        self.assertEqual(out["beginnt_bei_vp"][0], "0001")
        self.assertEqual(out["endet_bei_vp"][0], "0002")
        self.assertEqual(out["element_nr"][0], "0001_0002.01")

    def test_ausgeschlossen_nur_korrigiert(self):
        gdf = quelle(element_nr=["a", "b"], von_knoten=["0001", "0001"], bis_knoten=["0002", "0002"],
                     strassenname=["x", "y"], strassenklasse=["I", "I"], verkehrsrichtung=["B", "B"],
                     radverkehrsnetz=["Radvorrangnetz"] * 2, routen_fernradweg=["", ""],
                     hauptverkehrsstrasse=["nein"] * 2, ausgeschlossen=["nein", "ja"], lfd_nr=[1, 2],
                     geometry=[MultiLineString([[(0, 0), (100, 0)]])] * 2)
        self.assertEqual(prn.vorbereiten(gdf, self.ENDE, True)["element_nr"].tolist(), ["a"])
        self.assertEqual(prn.vorbereiten(gdf, self.ENDE, False)["element_nr"].tolist(), ["a", "b"])

    def test_leerer_radfernweg(self):
        out = prn.vorbereiten(quelle(routen_fernradweg=[None]), self.ENDE, True)
        self.assertEqual(out["routen_fernradweg"][0], "Kein Radfernweg vorhanden")

    def test_g_gedreht(self):
        out = prn.vorbereiten(quelle(verkehrsrichtung=["G"]), self.ENDE, True)
        self.assertEqual(out["verkehrsrichtung"][0], "G")
        self.assertEqual(koords(out.geometry[0]), [[(100, 0), (50, 0), (0, 0)]])

    def test_knoten_mitten_auf_kante_bricht_ab(self):
        with self.assertRaises(SystemExit):
            prn.vorbereiten(quelle(), knoten(("0054", 30, 0)), True)

    def test_layername_ist_stamm_der_zieldatei(self):
        import tempfile
        import pyogrio
        netz = prn.vorbereiten(quelle(), self.ENDE, True)
        with tempfile.TemporaryDirectory() as tmp:
            ziel = str(Path(tmp) / "out" / "ren_netz_details_combined.fgb")
            prn.schreibe_netz(netz, ziel)
            self.assertEqual(pyogrio.read_info(ziel)["layer_name"], "ren_netz_details_combined")
            self.assertEqual([p.name for p in Path(ziel).parent.iterdir()], ["ren_netz_details_combined.fgb"])


if __name__ == "__main__":
    unittest.main()
