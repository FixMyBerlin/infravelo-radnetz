#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Selbsttest für apply_app_result.py (Schritt 3) mit einem erfundenen Export und einem kleinen Netz.

    .venv/bin/python netzanpassungen/test_apply_app_result.py

Deckt ab: verschoben, eingefuegt, attribut, ausgeschlossen, einen Konflikt (original_coordinates
5 cm daneben), ein Protokoll, das nicht zum gespeicherten Stand passt, eine Linie `#2` einer
MultiLineString, gelöschte Einträge, virtuelle Knoten, neue Kanten und einen zweiten Lauf.
Dazu die Ergebnisnetze: Kundennetz ohne Lagekorrekturen, Arbeitsnetz mit lage_korrigiert und
Kennzahlen, die Markierungsspalten, Abschnitts-Zuordnungen (zugeordnet, Umlegung einer
automatischen Zuordnung, von Hand aufgenommene Detailnetzkante, keine_aktion, unbekannter
Abschnitt oder unbekannte Kante) und die Kartierung beider Netze.
"""

import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import pandas as pd
from pyproj import Transformer
from shapely.geometry import LineString, MultiLineString, Point

sys.path.append(str(Path(__file__).resolve().parent))

import apply_app_result as imp  # noqa: E402

to_wgs = Transformer.from_crs(imp.CRS, "EPSG:4326", always_xy=True)
X0, Y0 = 392000.0, 5815000.0


def line(*points):
    return LineString([(X0 + x, Y0 + y) for x, y in points])


def lnglat(x, y):
    lng, lat = to_wgs.transform(X0 + x, Y0 + y)
    return [round(lng, 7), round(lat, 7)]


def coords(*points):
    return [lnglat(x, y) for x, y in points]


_vorgang = itertools.count(1)


def change(art, **fields):
    return {"vorgang_id": f"vorgang-{next(_vorgang)}", "art": art, "von_nutzer": "tester", "am": "2026-11-12T10:00:00Z", **fields}


def correction(ref, element_nr, original, current, attribute, changes, comment=None):
    return {
        "kind": "edge_correction",
        "kante": {"art": "ren", "ref": ref, "element_nr": element_nr},
        "original_coordinates": original,
        "coordinates": current,
        "original_attribute": {"verkehrsrichtung": "B"},
        "attribute": attribute,
        "aenderungen": changes,
        **({"kommentar": comment} if comment else {}),
    }


def stored(entry_id, data, created="2026-11-12T09:00:00Z"):
    return {"id": entry_id, "data": data, "version": 1, "created_at": created, "updated_at": created,
            "created_by": "tester", "updated_by": "tester"}


def build_network():
    """Netz wie aus Schritt 2 (ren_netz_auto.gpkg): Rohnetz mit verkehrsrichtung, quelle und automatischer Radfernweg-Zuordnung."""
    rows = [
        # element_nr, bearbeitet_2025, Geometrie, routen_fernradweg (auto), quelle
        ("10000001_10000002.01", "nein", MultiLineString([line((0, 0), (50, 0), (100, 0))]), None, "radnetz"),
        ("10000002_10000003.01", "nein", MultiLineString([line((0, 20), (100, 20))]), "Route D", "radnetz"),
        ("10000003_10000004.01", "nein", MultiLineString([line((0, 40), (100, 40))]), None, "radnetz"),
        ("10000004_10000005.01", "nein", MultiLineString([line((0, 60), (100, 60))]), None, "radnetz"),
        ("10000005_10000006.01", "nein", MultiLineString([line((0, 80), (100, 80))]), None, "radnetz"),
        ("10000006_10000007.01", "nein", MultiLineString([line((0, 100), (50, 100)), line((50, 100), (100, 100))]), None, "radnetz"),
        ("10000007_10000008.01", "ja", MultiLineString([line((0, 120), (100, 120))]), None, "radnetz"),
        ("10000008_10000009.01", "nein", MultiLineString([line((0, 140), (100, 140))]), "Route B", "radnetz"),
        ("10000009_10000010.01", "nein", MultiLineString([line((0, 160), (100, 160))]), None, "radnetz"),
        # in Schritt 2 aufgenommene Detailnetzkante
        ("80000001_80000002.01", "nein", MultiLineString([line((0, 200), (100, 200))]), "Route C", "detailnetz_radfernweg"),
    ]
    return gpd.GeoDataFrame(
        {"lfd_nr": list(range(1, len(rows) + 1)),
         "element_nr": [r[0] for r in rows], "bearbeitet_2025": [r[1] for r in rows],
         "laenge_m": [round(r[2].length, 1) for r in rows],
         "element_nr_berechnet": ["nein"] * len(rows),
         "von_knoten": pd.array([int(r[0].split("_")[0]) for r in rows], dtype="Int64"),
         "bis_knoten": pd.array([int(r[0].split("_")[1].split(".")[0]) for r in rows], dtype="Int64"),
         "bezirksnummer": pd.array([1] * len(rows), dtype="Int64"),
         "strassenname": [None] * len(rows), "radverkehrsnetz": ["Radvorrangnetz"] * len(rows),
         "strassenklasse": [None] * len(rows), "netz_quellen": ["radverkehrsnetz"] * len(rows),
         "in_detailnetz": ["ja"] * len(rows), "hauptverkehrsstrasse": ["nein"] * len(rows),
         "anteil_2025": [0.0] * len(rows),
         "verkehrsrichtung": ["B"] * len(rows),
         "quelle": [r[4] for r in rows],
         "grund_aufnahme": [("radfernweg" if r[4] != "radnetz" else None) for r in rows],
         "routen_fernradweg": [r[3] for r in rows],
         "routen_quelle": [("auto" if r[3] else None) for r in rows]},
        geometry=[r[2] for r in rows], crs=imp.CRS)


def line_points(element_nr):
    """The points (x, y) of the line of an edge of build_network()."""
    geometry = build_network().set_index("element_nr").loc[element_nr, "geometry"]
    return [(x - X0, y - Y0) for x, y in geometry.geoms[0].coords]


def build_detailnetz():
    """Detailnetz-Datei für von Hand zugeordnete Kanten (Spalten wie die Datei der Senatsverwaltung)."""
    rows = [
        ("10000002_10000003.01", MultiLineString([line((0, 20), (100, 20))])),   # liegt schon im Netz
        ("70000001_70000002.01", MultiLineString([line((0, 300), (100, 300))])),  # fehlt im Netz
        ("80000001_80000002.01", MultiLineString([line((0, 200), (100, 200))])),  # automatisch aufgenommen
    ]
    return gpd.GeoDataFrame(
        {"element_nr": [r[0] for r in rows], "beginnt_bei_vp": [r[0].split("_")[0] for r in rows],
         "endet_bei_vp": [r[0].split("_")[1].split(".")[0] for r in rows], "strassenname": ["Testweg"] * len(rows),
         "verkehrsebene": [0] * len(rows), "okstra_id": ["x"] * len(rows), "verkehrsrichtung": ["R", "R", "B"],
         "strassenklasse1": ["V", "V", "V"], "strassenklasse2": ["STRA"] * len(rows)},
        geometry=[r[1] for r in rows], crs=imp.CRS)


DEAD_END = "P392100-5815060"  # proposal of step 1 at the open end of 10000004_10000005.01


def build_registry():
    """The registry of the 53 nodes of 2025 (in the pipeline entries of the app, read_registry): here one node of 2025 on 10000007_10000008.01."""
    return gpd.GeoDataFrame({"Knotenpunkt-ID": ["0001"], "ist_virtuell": [1], "status": ["aktiv"], "angelegt_am": [None],
                             "geloescht_am": [None], "grund": [None], "id_rvn_2025": ["V2025-1"],
                             "quelle": ["Bestand (vor 2026-11 mit V-Kennung)"], "kommentar": [None]},
                            geometry=[Point(X0 + 50, Y0 + 120)], crs=imp.CRS)


def build_proposals():
    """Node proposals of step 1 (virtuelle_knoten_vorschlaege.gpkg)."""
    return gpd.GeoDataFrame({"id": [DEAD_END], "art": ["dead_end"], "traeger_element_nr": ["10000004_10000005.01"],
                             "station_m": [100.0], "geteilte_element_nr": [None], "kanten": ["10000004_10000005.01"]},
                            geometry=[Point(X0 + 100, Y0 + 60)], crs=imp.CRS)


def build_sections():
    """Abschnitte aus Schritt 2 (radfernweg_abschnitte.gpkg): id, radfernweg, kanten der automatischen Zuordnung."""
    rows = [
        ("route-a@0-100", "Route A", ""),
        ("route-a@100-200", "Route A", ""),
        ("route-b@0-100", "Route B", "ren:10000008_10000009.01"),
        ("route-c@0-100", "Route C", "detailnetz:80000001_80000002.01"),
        ("route-d@0-100", "Route D", "ren:10000002_10000003.01"),
        ("route-e@0-100", "Route E", ""),
        ("route-f@0-50", "Route F", ""),
        ("route-g@0-50", "Route G", ""),
        ("route-h@0-50", "Route H", ""),
        ("route-i@0-50", "Route I", ""),
        ("route-j@0-50", "Route J", ""),
    ]
    return gpd.GeoDataFrame(
        {"id": [r[0] for r in rows], "radfernweg": [r[1] for r in rows], "kanten": [r[2] for r in rows]},
        geometry=[line((0, 500 + 10 * i), (100, 500 + 10 * i)) for i in range(len(rows))], crs=imp.CRS)


def build_entries():
    a0 = coords((0, 0), (50, 0), (100, 0))
    a1 = coords((0, 0), (50, 7), (100, 0))
    b0 = coords((0, 20), (100, 20))
    b1 = coords((0, 20), (40, 27), (100, 20))
    c0 = coords((0, 40), (100, 40))
    d0 = coords((0, 60), (100, 60))
    e0 = coords((0, 80), (100, 80))
    # 6 cm neben der Kante im Netz
    e_wrong = [[lng, lat] for lng, lat in coords((0, 80.06), (100, 80.06))]
    f0 = coords((50, 100), (100, 100))
    f1 = coords((50, 100), (100, 103))
    g0 = coords((0, 140), (100, 140))
    return [
        stored("e1", correction(
            "10000001_10000002.01", "10000001_10000002.01", a0, a1, {}, [
                change("verschoben", index=1, von=a0[1], nach=a1[1], abstand_m=7.0)])),
        stored("e2", correction(
            "10000002_10000003.01", "10000002_10000003.01", b0, b1, {}, [
                change("eingefuegt", index=1, nach=b1[1])])),
        stored("e3", correction(
            "10000003_10000004.01", "10000003_10000004.01", c0, c0,
            {"fahrbahn_typ": "richtungsfahrbahn", "fahrbahn_gruppe": "FG-0001", "verkehrsrichtung": "R"}, [
                change("attribut", feld="fahrbahn_typ", von_wert=None, nach_wert="richtungsfahrbahn"),
                change("attribut", feld="fahrbahn_gruppe", von_wert=None, nach_wert="FG-0001",
                       beschreibung="Fahrbahngruppe FG-0001 gebildet"),
                change("attribut", feld="verkehrsrichtung", von_wert="B", nach_wert="R", am="2026-11-12T11:00:00Z")],
            comment="Scharnweberstraße")),
        stored("e4", correction(
            "10000004_10000005.01", "10000004_10000005.01", d0, d0, {"ausgeschlossen": True}, [
                change("ausgeschlossen", von_wert=False, nach_wert=True)], comment="Tunnel")),
        stored("e5", correction(
            # A geometry correction: an attribute-only one would not depend on the line (see AttributeOnlyCorrectionTest)
            "10000005_10000006.01", "10000005_10000006.01", e_wrong, e_wrong[:-1] + [lnglat(100, 81)],
            {"verkehrsrichtung": "G"}, [change("attribut", feld="verkehrsrichtung", von_wert="B", nach_wert="G")])),
        # Das Protokoll ergibt nicht den gespeicherten Stand (Stützpunkt 1 steht woanders)
        stored("e6", correction(
            "10000008_10000009.01", "10000008_10000009.01", g0, coords((0, 140), (50, 150), (100, 140)), {}, [
                change("eingefuegt", index=1, nach=coords((50, 141))[0])])),
        # Zweite Linie der MultiLineString
        stored("e7", correction(
            "10000006_10000007.01#2", "10000006_10000007.01", f0, f1, {}, [
                change("verschoben", index=1, von=f0[1], nach=f1[1], abstand_m=3.0)])),
        # Gelöscht: darf nichts bewirken
        stored("e8", {**correction("10000001_10000002.01", "10000001_10000002.01", a0, a1, {"ausgeschlossen": True}, []),
                      "geloescht": True}),
        # teilt die REN+-Kante 10000009_10000010.01 bei 40 m; die gezeichneten Kanten k1 und k2 enden an ihm
        stored("n1", {"kind": "virtual_node", "vorgang_id": "vorgang-n1", "unbekanntes_feld": 1, "name": "V10000001-10000002", "name_vorschlag": "V10000001-10000002", "nummer": "0054",
                      "lngLat": lnglat(40, 160), "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 40.0}}),
        stored("n2", {"kind": "virtual_node", "name": "V99", "name_vorschlag": "V99", "nummer": "0055", "lngLat": lnglat(50, 60),
                      "traeger": {"art": "ren", "ref": "10000001_10000002.01", "station_m": 10.0}}),
        stored("n3", {"kind": "virtual_node", "name": "V404", "name_vorschlag": "V404", "nummer": "0056", "lngLat": lnglat(1, 1),
                      "traeger": {"art": "ren", "ref": "10000001_10000002.01", "station_m": 1.0}, "geloescht": True}),
        stored("k1", {"kind": "new_edge", "vorgang_id": "vorgang-k1", "von": "k:10000001", "bis": "v:n1", "coordinates": coords((50, 7), (60, 30)),
                      "quelle": "gezeichnet", "strassenname": "Testweg"}, created="2026-11-12T09:30:00Z"),
        stored("k2", {"kind": "new_edge", "von": "k:10000001", "bis": "v:n1", "coordinates": coords((50, 7), (70, 30)),
                      "quelle": "radfernweg", "routen_fernradweg": "D3", "verkehrsrichtung": "R"}, created="2026-11-12T09:40:00Z"),
        # gezeichnet zwischen zwei vorhandenen Knoten, vom virtuellen Knoten n4 auf ihr selbst geteilt
        stored("k4", {"kind": "new_edge", "von": "k:10000003", "bis": "k:10000005", "coordinates": coords((0, 40), (50, 50), (100, 60)),
                      "quelle": "radfernweg", "routen_fernradweg": "D4"}, created="2026-11-12T09:50:00Z"),
        stored("n4", {"kind": "virtual_node", "name": "V10000003-10000005", "name_vorschlag": "V10000003-10000005", "nummer": "0057", "lngLat": lnglat(50, 50),
                      "traeger": {"art": "neu", "ref": "k4", "station_m": 70.0}}),
        stored("k3", {"kind": "new_edge", "von": "k:10000001", "bis": "k:10000009", "coordinates": coords((0, 0), (1, 1)),
                      "quelle": "gezeichnet", "geloescht": True}),
    ] + build_assignments()


def assignment(entry_id, section_id, route, art, keys, comment=None, **extra):
    return stored(entry_id, {"kind": "section_assignment", "abschnitt": {"id": section_id, "radfernweg": route},
                             "art": art, "kanten": keys, "abschnitt_coordinates": coords((0, 500), (100, 500)),
                             **({"kommentar": comment} if comment else {}), **extra})


def build_assignments():
    return [
        # zugeordnet auf eine REN+-Kante (die zugleich eine Attributkorrektur hat)
        assignment("z1", "route-a@0-100", "Route A", "zugeordnet", ["ren:10000003_10000004.01"], comment="Hinweis"),
        # Detailnetzkante, die noch nicht im Netz ist: wird aufgenommen
        assignment("z2", "route-a@100-200", "Route A", "zugeordnet", ["detailnetz:70000001_70000002.01"]),
        # Umlegung: Route B lag automatisch auf ...08_...09, jetzt auf ...05_...06
        assignment("z3", "route-b@0-100", "Route B", "zugeordnet", ["ren:10000005_10000006.01"]),
        # Umlegung weg von einer automatisch aufgenommenen Detailnetzkante: sie fällt weg
        assignment("z4", "route-c@0-100", "Route C", "zugeordnet", ["ren:10000001_10000002.01"]),
        # Kante hat schon eine automatische Route (D): E kommt hinzu, die Quelle wird "auto; manuell"
        assignment("z5", "route-e@0-100", "Route E", "zugeordnet", ["ren:10000002_10000003.01"]),
        # Detailnetzkante, die schon als REN+-Kante im Netz liegt: nur die Route kommt dazu
        assignment("z6", "route-g@0-50", "Route G", "zugeordnet", ["detailnetz:10000002_10000003.01"]),
        assignment("z7", "route-f@0-50", "Route F", "keine_aktion", [], comment="gibt es nicht"),
        # Konflikte: unbekannter Abschnitt, unbekannte Kante, falscher Radfernweg
        assignment("z8", "route-x@0-100", "Route X", "zugeordnet", ["ren:10000003_10000004.01"]),
        assignment("z9", "route-h@0-50", "Route H", "zugeordnet", ["ren:99999999_99999999.01"]),
        assignment("z10", "route-i@0-50", "Route A", "zugeordnet", ["ren:10000003_10000004.01"]),
        # gelöscht: ohne Wirkung
        assignment("z11", "route-f@0-50", "Route F", "zugeordnet", ["ren:10000007_10000008.01"], geloescht=True),
        # eine in der App gezeichnete Kante (kurze Eintrags-Id wie in der App): Route J kommt auf k2 dazu
        assignment("z12", "route-j@0-50", "Route J", "zugeordnet", ["neu:k2"]),
    ]


class DrawnSectionRoutesTest(unittest.TestCase):
    def test_second_route_on_a_drawn_edge(self):
        new_edges = gpd.GeoDataFrame({"entry_id": ["berlin:kante:k9"]}, geometry=[line((0, 0), (100, 0))], crs=imp.CRS)
        sections = {
            "a@0-100": {"radfernweg": "A", "kanten": [], "zustand": "luecke", "mitte": Point(X0 + 50, Y0 + 4)},
            "b@0-100": {"radfernweg": "B", "kanten": [], "zustand": "luecke", "mitte": Point(X0 + 50, Y0 + 8)},
            "c@0-100": {"radfernweg": "C", "kanten": [], "zustand": "luecke", "mitte": Point(X0 + 50, Y0 + 30)},
            "d@0-100": {"radfernweg": "D", "kanten": [], "zustand": "auf_ren", "mitte": Point(X0 + 50, Y0)},
            "e@0-100": {"radfernweg": "E", "kanten": [], "zustand": "luecke", "mitte": Point(X0 + 50, Y0)},
        }
        found = imp.drawn_section_routes(sections, new_edges, assigned_ids={"e@0-100"})
        self.assertEqual(found, {"k9": [("A", "a@0-100"), ("B", "b@0-100")]})

    def test_short_entry_id(self):
        self.assertEqual(imp.short_entry_id("berlin:kante:abc"), "abc")
        self.assertEqual(imp.short_entry_id("abc"), "abc")


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        build_network().to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        build_sections().to_file(self.dir / "radfernweg_abschnitte.gpkg", layer=imp.SECTIONS_LAYER, driver="GPKG")
        build_detailnetz().to_file(self.dir / "detailnetz.gpkg", driver="GPKG")
        build_registry().to_file(self.dir / "registry.gpkg", layer=imp.VIRTUAL_NODES_LAYER, driver="GPKG")
        build_proposals().to_file(self.dir / "proposals.gpkg", layer=imp.ren.PROPOSALS_LAYER, driver="GPKG")
        self.export = self.dir / "export.json"
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "2026-11-12T12:00:00Z", "entries": build_entries()}),
                               encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, export=None):
        return imp.run(self.export if export is None else export, ren_path=self.dir / "ren_netz_auto.gpkg",
                       output_dir=self.dir / "out",
                       virtual_nodes_path=self.dir / "app-output" / "virtuelle_knoten.gpkg",
                       new_edges_path=self.dir / "app-output" / "touristische_kanten.gpkg",
                       detail_path=self.dir / "detailnetz.gpkg", sections_path=self.dir / "radfernweg_abschnitte.gpkg",
                       registry_path=self.dir / "registry.gpkg", proposals_path=self.dir / "proposals.gpkg")

    def read(self, name):
        return gpd.read_file(self.dir / "out" / name, layer="ren_netz").set_index("element_nr")

    def test_import(self):
        stats, conflicts = self.run_import()
        corrected = self.read("ren_netz_korrigiert.gpkg")
        customer = self.read("ren_netz.gpkg")

        # verschoben: Stützpunkt 1 steht 7 m weiter nördlich, Länge wächst
        moved = list(corrected.loc["10000001_10000002.01"].geometry.geoms[0].coords)
        self.assertAlmostEqual(moved[1][1] - Y0, 7.0, delta=0.02)
        self.assertEqual(corrected.loc["10000001_10000002.01", "lage_korrigiert"], "ja")
        self.assertGreater(corrected.loc["10000001_10000002.01", "laenge_m"], 100.0)
        self.assertEqual(corrected.loc["10000001_10000002.01", "ausgeschlossen"], "nein")  # der gelöschte Eintrag zählt nicht
        self.assertEqual(corrected.loc["10000001_10000002.01", "anzahl_vorgaenge"], 1)
        # Kennzahlen im Arbeitsnetz: ein Stützpunkt 7 m verschoben, Dreieck 100 m x 7 m / 2 = 350 m2
        row = corrected.loc["10000001_10000002.01"]
        self.assertAlmostEqual(row["hausdorff_m"], 7.0, delta=0.05)
        self.assertAlmostEqual(row["max_verschiebung_m"], 7.0, delta=0.05)
        self.assertAlmostEqual(row["differenzflaeche_m2"], 350.0, delta=1.0)
        self.assertAlmostEqual(row["laenge_alt_m"], 100.0, delta=0.1)
        self.assertGreater(row["laenge_neu_m"], 100.5)
        self.assertTrue(pd.isna(corrected.loc["10000002_10000003.01", "hausdorff_m"]) is False)  # eingefuegt: auch gemessen
        self.assertTrue(pd.isna(corrected.loc["10000003_10000004.01", "hausdorff_m"]))  # nur Attribute: keine Lage-Kennzahl

        # Kundennetz: Originallage, aber alle Markierungen; ohne lage_korrigiert und Kennzahlen
        customer_moved = list(customer.loc["10000001_10000002.01"].geometry.geoms[0].coords)
        self.assertAlmostEqual(customer_moved[1][1] - Y0, 0.0, delta=0.001)
        self.assertAlmostEqual(customer.loc["10000001_10000002.01", "laenge_m"], 100.0, delta=0.1)
        for column in imp.LAGE_COLUMNS:
            self.assertNotIn(column, customer.columns)
            self.assertIn(column, corrected.columns)
        self.assertEqual(customer.loc["10000003_10000004.01", "verkehrsrichtung"], "R")
        self.assertEqual(customer.loc["10000003_10000004.01", "fahrbahn_typ"], "richtungsfahrbahn")
        self.assertEqual(customer.loc["10000004_10000005.01", "ausgeschlossen"], "ja")
        self.assertEqual(sorted(customer.index), sorted(corrected.index))  # dieselben Kanten

        # eingefuegt: aus zwei Stützpunkten werden drei
        self.assertEqual(len(corrected.loc["10000002_10000003.01"].geometry.geoms[0].coords), 3)

        # attribut: Geometrie bleibt, Attribute gesetzt, letzter Bearbeiter gesetzt
        attributes = corrected.loc["10000003_10000004.01"]
        self.assertEqual(attributes["lage_korrigiert"], "nein")
        self.assertEqual(attributes["verkehrsrichtung_original"], "B")
        self.assertEqual(attributes["verkehrsrichtung_korrigiert"], "ja")
        self.assertEqual(attributes["eintrag_ids"], "e3; z1")
        self.assertEqual((attributes["fahrbahn_typ"], attributes["fahrbahn_gruppe"], attributes["verkehrsrichtung"]),
                         ("richtungsfahrbahn", "FG-0001", "R"))
        self.assertEqual(attributes["anzahl_vorgaenge"], 3)
        self.assertEqual(attributes["letzte_aenderung_am"], "2026-11-12T11:00:00Z")
        self.assertEqual(attributes["korrektur_kommentar"], "Scharnweberstraße")

        # ausgeschlossen: bleibt markiert im Gesamtnetz, fehlt in der Kartierung
        self.assertEqual(corrected.loc["10000004_10000005.01", "ausgeschlossen"], "ja")
        self.assertEqual(corrected.loc["10000004_10000005.01", "ausschluss_grund"], "Tunnel")
        self.assertEqual(corrected.loc["10000004_10000005.01", "eintrag_ids"], "e4")
        # Kartierung beider Netze: ohne bearbeitet_2025 = ja und ohne ausgeschlossene Kanten
        for name in ("ren_netz_kartierung_korrigiert", "ren_netz_kartierung"):
            mapping = gpd.read_file(self.dir / "out" / f"{name}.gpkg", layer="ren_netz")
            self.assertNotIn("10000004_10000005.01", set(mapping["element_nr"]), name)
            self.assertNotIn("10000007_10000008.01", set(mapping["element_nr"]), name)  # bearbeitet_2025 = ja
            self.assertIn("10000001_10000002.01", set(mapping["element_nr"]), name)
            self.assertTrue((self.dir / "out" / f"{name}.geojson").exists())

        # Konflikt 5 cm: Kante unverändert, kein Attribut, Zeile im Bericht
        self.assertEqual(corrected.loc["10000005_10000006.01", "verkehrsrichtung_korrigiert"], "nein")
        self.assertEqual(corrected.loc["10000005_10000006.01", "verkehrsrichtung"], "B")  # unverändert, nicht G
        report = pd.read_csv(self.dir / "out" / "korrekturen_konflikte.csv")
        by_entry = report.set_index("eintrag_id")
        self.assertIn("cm von der Kante im Eingangsnetz ab", by_entry.loc["e5", "grund"])
        self.assertAlmostEqual(by_entry.loc["e5", "abweichung_m"], 0.06, delta=0.015)
        # Protokoll passt nicht zum Stand: nicht angewendet
        self.assertIn("ergeben nicht den gespeicherten Stand", by_entry.loc["e6", "grund"])
        self.assertEqual(corrected.loc["10000008_10000009.01", "lage_korrigiert"], "nein")

        # Linie #2 der MultiLineString: nur der zweite Teil ändert sich
        parts = list(corrected.loc["10000006_10000007.01"].geometry.geoms)
        self.assertEqual(len(parts), 2)
        self.assertAlmostEqual(parts[0].coords[-1][1] - Y0, 100.0, delta=0.001)
        self.assertAlmostEqual(parts[1].coords[-1][1] - Y0, 103.0, delta=0.02)

        # virtuelle Knoten: alle nummerierten Einträge stehen in output/virtuelle_knoten.gpkg (n1 liegt auf der
        # korrigierten Kante, n2 steht weit daneben und bekommt einen Hinweis), der gelöschte n3 mit status geloescht
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg").set_index("Knotenpunkt-ID")
        # plus der Knoten von 2025 aus dem Verzeichnis; Vorschläge stehen nicht darin
        self.assertEqual(sorted(nodes.index), ["0001", "0054", "0055", "0056", "0057"])
        self.assertEqual(nodes["herkunft"].fillna("-").to_dict(), {"0054": "-", "0055": "-", "0056": "-", "0057": "-", "0001": "2025"})
        self.assertEqual(nodes["status"].to_dict(), {"0054": "aktiv", "0055": "aktiv", "0056": "geloescht", "0057": "aktiv",
                                                      "0001": "aktiv"})
        self.assertEqual(nodes.loc["0056", "grund"], "in der App gelöscht")
        self.assertEqual(nodes.loc["0001", "id_rvn_2025"], "V2025-1")
        self.assertEqual(nodes.loc["0054", "traeger_element_nr"], "10000009_10000010.01")
        self.assertEqual(nodes.loc["0054", "ist_virtuell"], 1)
        self.assertEqual(nodes.loc["0054", "app_eintrag"], "n1")
        self.assertEqual(nodes.loc["0054", "angelegt_am"], "2026-11-12")
        self.assertEqual(len(imp.vk.read_active(self.dir / "app-output" / "virtuelle_knoten.gpkg")), 4)
        self.assertAlmostEqual(nodes.loc["0054", "station_m"], 40.0)
        self.assertEqual(nodes.crs.to_epsg(), 25833)
        self.assertFalse((self.dir / "Virtuelle-Knotenpunkte.gpkg").exists())
        self.assertIn("neben seiner Trägerkante", by_entry.loc["n2", "grund"])
        self.assertNotIn("n1", by_entry.index)
        self.assertEqual(stats["virtuelle_knoten_app"], 3)
        # the dead end proposal of step 1 is not accepted, but a dead end needs no decision: no conflict
        self.assertFalse(any(c["ref"] == DEAD_END for c in conflicts))
        self.assertEqual(stats["vorschlaege_offen"], 1)

        # neue Kanten: Nummern zählen je Knotenpaar, gelöschte fehlt
        edges = gpd.read_file(self.dir / "app-output" / "touristische_kanten.gpkg", layer=imp.NEW_EDGES_LAYER).set_index("entry_id")
        self.assertEqual(sorted(edges.index), ["k1", "k2", "k4"])
        self.assertEqual(edges.loc["k1", "element_nr"], "10000001_0054.01")
        self.assertEqual(edges.loc["k2", "element_nr"], "10000001_0054.02")
        self.assertEqual((edges.loc["k2", "von_knoten"], edges.loc["k2", "bis_knoten"]), ("10000001", "0054"))
        self.assertEqual(edges.loc["k2", "routen_fernradweg"], "D3")

        self.assertEqual(stats["angewendet"], 5)
        self.assertEqual(stats["konflikte"], 2)

        # aenderung: one German sentence per change; the position change only in the working network
        self.assertIn("Stützpunkt 7,0 m verschoben", corrected.loc["10000001_10000002.01", "aenderung"].split("; "))
        self.assertIn("Radfernweg Route C von Hand zugeordnet", corrected.loc["10000001_10000002.01", "aenderung"])
        self.assertIn("Lage korrigiert (nur in ren_netz_korrigiert.gpkg)", customer.loc["10000001_10000002.01", "aenderung"])
        self.assertNotIn("verschoben", customer.loc["10000001_10000002.01", "aenderung"])
        self.assertIn("Verkehrsrichtung: nur in Linienrichtung (R)", customer.loc["10000003_10000004.01", "aenderung"])
        self.assertIn("Fahrbahntyp: richtungsfahrbahn", customer.loc["10000003_10000004.01", "aenderung"])
        self.assertIn("Fahrbahngruppe FG-0001 gebildet", customer.loc["10000003_10000004.01", "aenderung"])  # beschreibung of the app
        self.assertEqual(customer.loc["10000004_10000005.01", "aenderung"], "Kante ausgeschlossen; Ausschlussgrund: Tunnel")
        self.assertIn("Radfernweg Route B entfernt", customer.loc["10000008_10000009.01", "aenderung"])
        self.assertIn("von Hand ins Netz aufgenommen", customer.loc["70000001_70000002.01", "aenderung"])
        self.assertEqual(customer.loc["10000001_0054.02", "aenderung"],
                         "In der App neu gezeichnet (für den Radfernweg D3); Radfernweg Route J von Hand zugeordnet (Abschnitt route-j@0-50)")
        self.assertEqual(customer.loc["10000009_0054.01", "aenderung"],
                         "Kante 10000009_10000010.01 am virtuellen Knoten 0054 geteilt (Teil 1 von 2)")
        self.assertTrue(pd.isna(customer.loc["10000007_10000008.01", "aenderung"]))  # unchanged

        self.check_assignments(stats, by_entry, corrected, customer)
        self.check_drawn_edges_and_splits(stats, corrected, customer)

    def check_drawn_edges_and_splits(self, stats, corrected, customer):
        """Gezeichnete Kanten und Teilung an virtuellen Knoten, in beiden Netzen und ihrer Kartierung."""
        mappings = {"ren_netz": customer, "ren_netz_korrigiert": corrected}
        for name, network in mappings.items():
            # k1/k2: zwischen einem vorhandenen Knoten und dem virtuellen Knoten n1; nn zählt je Knotenpaar
            k2 = network.loc["10000001_0054.02"]
            self.assertEqual((k2["quelle"], k2["routen_fernradweg"], k2["routen_quelle"], k2["eintrag_ids"]),
                             ("neu_gezeichnet", "D3; Route J", "manuell", "k2; z12"), name)
            self.assertEqual((k2["von_knoten"], k2["bis_knoten"]), ("10000001", "0054"), name)
            self.assertEqual(k2["bearbeitet_2025"], "nein", name)
            k1 = network.loc["10000001_0054.01"]
            self.assertEqual((k1["quelle"], k1["strassenname"]), ("neu_gezeichnet", "Testweg"), name)
            # Fahrtrichtung: aus dem Eintrag, ohne Angabe beide Richtungen
            self.assertEqual((k1["verkehrsrichtung"], k2["verkehrsrichtung"]), ("B", "R"), name)
            self.assertTrue(pd.isna(k1["routen_fernradweg"]) and pd.isna(k1["routen_quelle"]), name)
            # die gelöschte k3 fehlt
            self.assertNotIn("10000001_10000009.01", network.index, name)
            # REN+-Kante vom virtuellen Knoten n1 bei 40 m geteilt: die Ursprungskante entfällt
            self.assertNotIn("10000009_10000010.01", network.index, name)
            first, second = network.loc["10000009_0054.01"], network.loc["0054_10000010.01"]
            self.assertEqual((first["ursprung_element_nr"], second["ursprung_element_nr"]), ("10000009_10000010.01",) * 2, name)
            self.assertAlmostEqual(first["laenge_m"], 40.0, delta=0.1, msg=name)
            self.assertAlmostEqual(second["laenge_m"], 60.0, delta=0.1, msg=name)
            self.assertAlmostEqual(first.geometry.geoms[0].coords[-1][0] - X0, 40.0, delta=0.05, msg=name)
            self.assertEqual((first["von_knoten"], first["bis_knoten"]), ("10000009", "0054"), name)
            self.assertEqual(first["eintrag_ids"], "n1", name)
            self.assertEqual(first["quelle"], "radnetz", name)
            self.assertNotEqual(first["lfd_nr"], second["lfd_nr"], name)
            # k4: zwischen zwei vorhandenen Knoten gezeichnet, an n4 selbst geteilt: der Teil trägt die Route
            self.assertNotIn("10000003_10000005.01", network.index, name)
            part = network.loc["10000003_0057.01"]
            other = network.loc["0057_10000005.01"]
            self.assertEqual(part["ursprung_element_nr"], "10000003_10000005.01", name)
            self.assertEqual((part["quelle"], part["routen_fernradweg"], part["routen_quelle"], part["grund_aufnahme"]),
                             ("neu_gezeichnet", "D4", "manuell", "radfernweg_manuell"), name)
            self.assertEqual(part["eintrag_ids"], "k4; n4", name)
            self.assertEqual(other["von_knoten"], "0057", name)
            self.assertAlmostEqual(part["laenge_m"] + other["laenge_m"], LineString([(0, 40), (50, 50), (100, 60)]).length, delta=0.1, msg=name)
            # n2 liegt 60 m neben seiner Trägerkante: sie bleibt ganz
            self.assertFalse(any("0055" in str(number) for number in network.index), name)
        for name in ("ren_netz_kartierung", "ren_netz_kartierung_korrigiert"):
            mapping = gpd.read_file(self.dir / "out" / f"{name}.gpkg", layer="ren_netz")
            numbers = set(mapping["element_nr"])
            self.assertIn("10000009_0054.01", numbers, name)
            self.assertIn("10000003_0057.01", numbers, name)
            self.assertNotIn("10000009_10000010.01", numbers, name)
        self.assertEqual(stats["geteilte_kanten"], 2)
        self.assertEqual(stats["teilkanten"], 4)
        self.assertEqual(stats["knoten_neben_traeger"], 1)

    def check_assignments(self, stats, by_entry, corrected, customer):
        """Abschnitts-Zuordnungen z1 bis z11."""
        for name, network in (("Arbeitsnetz", corrected), ("Kundennetz", customer)):
            # z1: manuell auf eine REN+-Kante, mit der KV-Id und dem Kommentar der Korrektur nebeneinander
            self.assertEqual(network.loc["10000003_10000004.01", "routen_fernradweg"], "Route A", name)
            self.assertEqual(network.loc["10000003_10000004.01", "routen_quelle"], "manuell", name)
            # z2: Detailnetzkante, die im Netz fehlte: neue Zeile, markiert
            added = network.loc["70000001_70000002.01"]
            self.assertEqual((added["quelle"], added["grund_aufnahme"], added["routen_fernradweg"], added["routen_quelle"]),
                             ("detailnetz_manuell", "radfernweg_manuell", "Route A", "manuell"), name)
            self.assertEqual(added["eintrag_ids"], "z2", name)
            self.assertEqual(added["verkehrsrichtung"], "R", name)  # aus dem Detailnetz
            self.assertEqual(added["strassenname"], "Testweg", name)
            self.assertEqual((added["von_knoten"], added["bis_knoten"]), ("70000001", "70000002"), name)
            self.assertEqual(added["bearbeitet_2025"], "nein", name)
            self.assertAlmostEqual(added["laenge_m"], 100.0, delta=0.1, msg=name)
            # z3: Umlegung von Route B: sie liegt jetzt auf ...05_...06 und nicht mehr auf ...08_...09
            self.assertEqual(network.loc["10000005_10000006.01", "routen_fernradweg"], "Route B", name)
            self.assertEqual(network.loc["10000005_10000006.01", "routen_quelle"], "manuell", name)
            self.assertTrue(pd.isna(network.loc["10000008_10000009.01", "routen_fernradweg"]), name)
            self.assertTrue(pd.isna(network.loc["10000008_10000009.01", "routen_quelle"]), name)
            # z4: Umlegung weg von einer automatisch aufgenommenen Detailnetzkante: sie fällt weg
            self.assertNotIn("80000001_80000002.01", network.index, name)
            self.assertEqual(network.loc["10000001_10000002.01", "routen_fernradweg"], "Route C", name)
            # z5: automatische Route D bleibt, E kommt dazu; z6 (Detailnetzkante derselben element_nr): G
            self.assertEqual(network.loc["10000002_10000003.01", "routen_fernradweg"], "Route D; Route E; Route G", name)
            self.assertEqual(network.loc["10000002_10000003.01", "routen_quelle"], "auto; manuell", name)
            # z6: eine Detailnetzkante, die schon als REN+-Kante im Netz liegt, wird nicht doppelt aufgenommen
            self.assertEqual(list(network.index).count("10000002_10000003.01"), 1, name)
            self.assertEqual(network.loc["10000002_10000003.01", "eintrag_ids"], "e2; z5; z6", name)
            # z7 (keine_aktion) und z11 (gelöscht) ändern nichts
            self.assertTrue(pd.isna(network.loc["10000007_10000008.01", "routen_fernradweg"]), name)
            self.assertEqual(len(network), 10 - 1 + 1 + 3 + 1 + 1, name)  # Zuordnung -1 +1, gezeichnet +3, zwei Teilungen +1 +1
        self.assertEqual(stats["zuordnung_zugeordnet"], 7)
        self.assertEqual(stats["zuordnung_keine_aktion"], 1)
        self.assertEqual(stats["zuordnung_aufgenommen"], 1)
        self.assertEqual(stats["zuordnung_umgelegt"], 2)
        self.assertEqual(stats["zuordnung_konflikte"], 3)
        # Konflikte: unbekannter Abschnitt, unbekannte Kante, falscher Radfernweg
        self.assertIn("nicht in radfernweg_abschnitte.gpkg", by_entry.loc["z8", "grund"])
        self.assertIn("ren:99999999_99999999.01 nicht im Netz", by_entry.loc["z9", "grund"])
        self.assertIn("gehört zu Route I", by_entry.loc["z10", "grund"])
        self.assertNotIn("z11", by_entry.index)
        listing = pd.read_csv(self.dir / "out" / "radfernweg_zuordnungen.csv").set_index("eintrag_id")
        self.assertEqual(listing.loc["z7", "art"], "keine_aktion")
        self.assertEqual(listing.loc["z7", "status"], "angewendet")
        self.assertEqual(listing.loc["z1", "kommentar"], "Hinweis")
        self.assertEqual(listing.loc["z8", "status"], "konflikt")
        self.assertIn("ins Netz aufgenommen", listing.loc["z2", "hinweis"])
        self.assertIn("löst 1 automatisch zugeordnete Kanten ab", listing.loc["z3", "hinweis"])

    def test_assignment_to_a_drawn_edge(self):
        self.run_import()
        corrected = gpd.read_file(self.dir / "out" / "ren_netz_korrigiert.gpkg", layer="ren_netz")
        rows = corrected[corrected["eintrag_ids"].fillna("").str.contains("z12")]
        self.assertGreater(len(rows), 0)
        for routes in rows["routen_fernradweg"]:
            self.assertIn("Route J", routes.split("; "))
            self.assertIn("D3", routes.split("; "))
        self.assertTrue(rows["aenderung"].str.contains("Radfernweg Route J von Hand zugeordnet").all())

    def test_split_on_a_corrected_edge(self):
        """Der Knoten sitzt auf der verschobenen Kante: das Arbeitsnetz teilt am Knick, das Kundennetz bei gleichem Anteil."""
        entries = [e for e in build_entries() if e["id"] == "e1"]
        entries.append(stored("nx", {"kind": "virtual_node", "name": "VX", "name_vorschlag": "0060", "nummer": "0060", "lngLat": lnglat(50, 7),
                                     "traeger": {"art": "ren", "ref": "10000001_10000002.01", "station_m": 50.5}}))
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        self.run_import()
        corrected, customer = self.read("ren_netz_korrigiert.gpkg"), self.read("ren_netz.gpkg")
        for network in (corrected, customer):
            self.assertNotIn("10000001_10000002.01", network.index)
        first = corrected.loc["10000001_0060.01"]
        self.assertEqual(first["lage_korrigiert"], "ja")
        self.assertNotIn("lage_korrigiert", customer.columns)
        self.assertAlmostEqual(first.geometry.geoms[0].coords[-1][1] - Y0, 7.0, delta=0.02)
        self.assertAlmostEqual(first["laenge_alt_m"], 49.5, delta=0.7)  # Anteil der Originallänge
        self.assertGreater(first["hausdorff_m"], 1.0)
        # Kundennetz: Originallage, Teilung bei 50/100,5 des Originals
        self.assertAlmostEqual(customer.loc["10000001_0060.01"].geometry.geoms[0].coords[-1][1] - Y0, 0.0, delta=0.001)
        self.assertAlmostEqual(customer.loc["10000001_0060.01", "laenge_m"] + customer.loc["0060_10000002.01", "laenge_m"], 100.0, delta=0.1)
        self.assertEqual(customer.loc["0060_10000002.01", "ursprung_element_nr"], "10000001_10000002.01")

    def test_node_with_detailnetz_host_splits_the_ren_edge_of_the_same_number(self):
        """Die App hat den Knoten auf die Detailnetzebene gesetzt, die Kante liegt aber im REN+: sie wird geteilt."""
        entries = []
        entries.append(stored("nx", {"kind": "virtual_node", "name": "VX", "name_vorschlag": "0060", "nummer": "0060", "lngLat": lnglat(50, 0),
                                     "traeger": {"art": "detailnetz", "ref": "10000001_10000002.01", "station_m": 50.0}}))
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        self.run_import()
        customer = self.read("ren_netz.gpkg")
        self.assertNotIn("10000001_10000002.01", customer.index)
        self.assertEqual(sorted(customer.index[customer["ursprung_element_nr"] == "10000001_10000002.01"]),
                         ["0060_10000002.01", "10000001_0060.01"])

    def test_without_export_gives_the_auto_network(self):
        """Ohne App-Einträge: beide Netze sind das Netz aus Schritt 2, ohne Markierungen."""
        stats, conflicts = imp.run(None, ren_path=self.dir / "ren_netz_auto.gpkg", output_dir=self.dir / "out",
                                   virtual_nodes_path=self.dir / "app-output" / "virtuelle_knoten.gpkg",
                                   new_edges_path=self.dir / "app-output" / "touristische_kanten.gpkg",
                                   registry_path=self.dir / "registry.gpkg", proposals_path=self.dir / "proposals.gpkg")
        self.assertEqual([c["grund"] for c in conflicts], [])  # the open dead end needs no decision
        # ohne Export enthält die Datei nur die Knoten von 2025 (und überschreibt nichts, was schon da ist)
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg")
        self.assertEqual(sorted(nodes["Knotenpunkt-ID"]), ["0001"])
        customer, working = self.read("ren_netz.gpkg"), self.read("ren_netz_korrigiert.gpkg")
        self.assertEqual(len(customer), len(build_network()))
        self.assertEqual(set(customer.columns) | set(imp.LAGE_COLUMNS), set(working.columns))
        for network in (customer, working):
            self.assertTrue((network["ausgeschlossen"] == "nein").all())
            self.assertTrue((network["verkehrsrichtung_korrigiert"] == "nein").all())
            self.assertTrue(network["eintrag_ids"].isna().all())
        self.assertEqual(customer.loc["80000001_80000002.01", "quelle"], "detailnetz_radfernweg")
        self.assertEqual(working.loc["10000002_10000003.01", "routen_quelle"], "auto")
        self.assertTrue((working["lage_korrigiert"] == "nein").all())

    def test_default_direction(self):
        """Radvorrangnetz without a direction becomes B, marked as ours; other networks and set directions stay."""
        network = imp.blank_correction_columns(build_network().iloc[:3].assign(
            verkehrsrichtung=[None, None, "G"],
            radverkehrsnetz=["Radvorrangnetz", "Radergänzungsnetz", "Radvorrangnetz"]))
        self.assertEqual(imp.set_default_direction(network), 1)
        self.assertEqual(network["verkehrsrichtung"].fillna("leer").tolist(), ["B", "leer", "G"])
        self.assertEqual(network["verkehrsrichtung_korrigiert"].tolist(), ["ja", "nein", "nein"])
        self.assertTrue(network["verkehrsrichtung_original"].isna().iloc[0])
        self.assertEqual(network["aenderung"].iloc[0], imp.DEFAULT_DIRECTION_SENTENCE)

    def test_second_run_gives_the_same_files(self):
        self.run_import()
        nodes_before = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg")
        edges_before = gpd.read_file(self.dir / "app-output" / "touristische_kanten.gpkg", layer=imp.NEW_EDGES_LAYER)
        self.run_import()
        nodes_after = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg")
        edges_after = gpd.read_file(self.dir / "app-output" / "touristische_kanten.gpkg", layer=imp.NEW_EDGES_LAYER)
        self.assertEqual(sorted(nodes_after["Knotenpunkt-ID"]), sorted(nodes_before["Knotenpunkt-ID"]))
        self.assertEqual(sorted(edges_after["entry_id"]), sorted(edges_before["entry_id"]))
        self.assertEqual(sorted(edges_after["element_nr"]), sorted(edges_before["element_nr"]))

    def test_writes_nothing_to_data(self):
        """Der Import schreibt nur dorthin, wohin ihn der Aufrufer schickt (output/), nie nach data/."""
        self.assertEqual(imp.VIRTUAL_NODES_PATH.parent, imp.HERE / "output")
        self.assertEqual(imp.NEW_EDGES_PATH.parent, imp.HERE / "output")
        self.run_import()
        self.assertEqual(sorted(path.name for path in self.dir.iterdir() if path.is_file()), ["detailnetz.gpkg", "export.json", "proposals.gpkg", "radfernweg_abschnitte.gpkg", "registry.gpkg", "ren_netz_auto.gpkg"])

    def test_duplicate_number(self):
        entries = build_entries()
        entries.append(stored("n9", {"kind": "virtual_node", "name": "V99", "nummer": "0055", "lngLat": lnglat(10, 7),
                                     "traeger": {"art": "ren", "ref": "10000001_10000002.01", "station_m": 10.0}},
                              created="2026-11-13T09:00:00Z"))
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        self.assertTrue(any(c["eintrag_id"] == "n9" and "schon vergeben" in c["grund"] for c in conflicts))
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg")
        self.assertEqual(sorted(nodes["Knotenpunkt-ID"]).count("0055"), 1)

    def test_number_of_2025_is_taken(self):
        """A node of the app with the number of a 2025 node is a conflict; the 2025 node stays."""
        entries = [stored("nx", {"kind": "virtual_node", "name": "x", "nummer": "1", "lngLat": lnglat(10, 160),
                                 "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 10.0}})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        self.assertTrue(any(c["eintrag_id"] == "nx" and "schon vergeben" in c["grund"] for c in conflicts))
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg").set_index("Knotenpunkt-ID")
        self.assertEqual(nodes.loc["0001", "herkunft"], "2025")
        self.assertEqual(len(nodes), 1)
        # the rejected node does not split its host
        self.assertIn("10000009_10000010.01", self.read("ren_netz.gpkg").index)

    def test_node_without_number_does_not_count(self):
        entries = [stored("nx", {"kind": "virtual_node", "name": "neu-1", "lngLat": lnglat(40, 160),
                                 "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 40.0}}),
                   stored("kx", {"kind": "new_edge", "von": "k:10000001", "bis": "v:nx", "coordinates": coords((0, 0), (40, 160)),
                                 "quelle": "gezeichnet"})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        self.assertTrue(any(c["eintrag_id"] == "nx" and "keine Nummer" in c["grund"] for c in conflicts))
        self.assertTrue(any(c["eintrag_id"] == "kx" and "nicht auffindbar" in c["grund"] for c in conflicts))
        self.assertIn("10000009_10000010.01", self.read("ren_netz.gpkg").index)

    def test_accepted_proposal_gets_its_number(self):
        """The app accepted the dead end proposal as 0070: the proposal id is replaced by the number in both networks,
        the element_nr of the input stays in element_nr_eingabe; a drawn edge on the old 2025 id V2025-1 ends at 0001."""
        network = build_network()
        row = network.index[network["element_nr"] == "10000004_10000005.01"][0]
        network["von_knoten"] = network["von_knoten"].astype(str)
        network["bis_knoten"] = network["bis_knoten"].astype(str)
        network.loc[row, "element_nr"] = f"10000004_{DEAD_END}.01"
        network.loc[row, "bis_knoten"] = DEAD_END
        network.to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        entries = [stored("np", {"kind": "virtual_node", "name": "0070", "nummer": "0070", "herkunft": "vorschlag",
                                 "vorschlag_id": DEAD_END, "lngLat": lnglat(100, 60),
                                 "traeger": {"art": "ren", "ref": f"10000004_{DEAD_END}.01", "station_m": 100.0}}),
                   stored("kv", {"kind": "new_edge", "von": f"k:{DEAD_END}", "bis": "k:V2025-1",
                                 "coordinates": coords((100, 60), (50, 120)), "quelle": "gezeichnet"})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        stats, conflicts = self.run_import()
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            out = self.read(name)
            edge = out.loc["10000004_0070.01"]
            self.assertEqual((edge["von_knoten"], edge["bis_knoten"], edge["element_nr_eingabe"]),
                             ("10000004", "0070", f"10000004_{DEAD_END}.01"), name)
            self.assertFalse(any(DEAD_END in str(number) for number in out.index), name)
            drawn = out[out["eintrag_ids"] == "kv"].iloc[0]
            self.assertEqual((drawn["von_knoten"], drawn["bis_knoten"]), ("0070", "0001"), name)
            self.assertEqual(out.index[out["eintrag_ids"] == "kv"][0], "0070_0001.01", name)
            self.assertEqual(edge["aenderung"], f"Knotenvorschlag {DEAD_END} als 0070 in der App übernommen "
                                                f"(element_nr bisher 10000004_{DEAD_END}.01)", name)
        self.assertFalse(any(imp.OPEN_PROPOSAL_REASON in c["grund"] for c in conflicts))
        self.assertEqual(stats["vorschlaege_uebernommen"], 1)
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg").set_index("Knotenpunkt-ID")
        self.assertEqual((nodes.loc["0070", "herkunft"], nodes.loc["0070", "vorschlag_id"]), ("vorschlag", DEAD_END))

    def replaced_node_run(self, target="10000005", official=None, more=()):
        """10000004_<DEAD_END>.01 ends at the proposal that the app took as 0070 and then replaced by `target`."""
        network = build_network()
        row = network.index[network["element_nr"] == "10000004_10000005.01"][0]
        network["von_knoten"] = network["von_knoten"].astype(str)
        network["bis_knoten"] = network["bis_knoten"].astype(str)
        network.loc[row, "element_nr"] = f"10000004_{DEAD_END}.01"
        network.loc[row, "bis_knoten"] = DEAD_END
        network.to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        entries = [stored("np", {"kind": "virtual_node", "name": "0070", "nummer": "0070", "herkunft": "vorschlag",
                                 "vorschlag_id": DEAD_END, "lngLat": lnglat(100, 60),
                                 "traeger": {"art": "ren", "ref": f"10000004_{DEAD_END}.01", "station_m": 100.0},
                                 "geloescht": True, "geloescht_am": "2026-12-28", "grund": f"ersetzt durch Knoten {target}",
                                 "ersetzt_durch": f"k:{target}"}),
                   stored("kv", {"kind": "new_edge", "von": "v:np", "bis": "k:V2025-1",
                                 "coordinates": coords((100, 60), (50, 120)), "quelle": "gezeichnet"})]
        export = {"gebiet": "test", "exported_at": "x", "entries": entries + list(more)}
        return imp.run(export, ren_path=self.dir / "ren_netz_auto.gpkg", output_dir=self.dir / "out",
                       virtual_nodes_path=self.dir / "app-output" / "virtuelle_knoten.gpkg",
                       new_edges_path=self.dir / "app-output" / "touristische_kanten.gpkg",
                       detail_path=self.dir / "detailnetz.gpkg", sections_path=self.dir / "radfernweg_abschnitte.gpkg",
                       registry_path=self.dir / "registry.gpkg", proposals_path=self.dir / "proposals.gpkg",
                       official_nodes=official)

    def test_a_node_replaced_by_a_detailnetz_node(self):
        """The virtual node 0070 of a proposal was replaced by 10000005: the REN+ edge and the edge drawn to 0070 name
        that node, 0070 stays as a deleted node, the proposal is not open."""
        stats, conflicts = self.replaced_node_run()
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            out = self.read(name)
            edge = out.loc["10000004_10000005.01"]
            self.assertEqual((edge["von_knoten"], edge["bis_knoten"]), ("10000004", "10000005"), name)
            self.assertIn(f"Knotenvorschlag {DEAD_END} durch Knoten 10000005 in der App ersetzt", edge["aenderung"])
            drawn = out[out["eintrag_ids"] == "kv"].iloc[0]
            self.assertEqual((drawn["von_knoten"], drawn["bis_knoten"]), ("10000005", "0001"), name)
        self.assertEqual([c for c in conflicts if c["ref"] == DEAD_END or c["eintrag_id"] in ("np", "kv")], [])
        self.assertEqual(stats["vorschlaege_uebernommen"], 1)
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg").set_index("Knotenpunkt-ID")
        self.assertEqual((nodes.loc["0070", "status"], nodes.loc["0070", "grund"]),
                         ("geloescht", "ersetzt durch Knoten 10000005"))

    def test_a_replaced_node_whose_edge_does_not_reach_the_new_node(self):
        """The correction that moves the end is missing: the edge still ends 10 m beside the node, a conflict."""
        official = gpd.GeoDataFrame({imp.ren.NODE_ID_COLUMN: ["10000005"]}, geometry=[Point(X0 + 110, Y0 + 60)], crs=imp.CRS)
        _, conflicts = self.replaced_node_run(official=official)
        found = [c for c in conflicts if c["eintrag_id"] == "np"]
        self.assertEqual([(c["ref"], c["element_nr"], c["abweichung_m"]) for c in found],
                         [("10000005", "10000004_10000005.01", 10.0)])
        self.assertIn("die Kante endet 10.0 m daneben", found[0]["grund"])

    def test_replaced_node_named_only_by_the_geometric_end(self):
        """The element_nr names 1 and 2, the start lies at the proposal (knoten_anfang): checked like von_knoten."""
        network = gpd.GeoDataFrame(
            {"element_nr": ["1_2.01"], "von_knoten": ["1"], "bis_knoten": ["2"], "knoten_anfang": ["P1-1"], "knoten_ende": ["2"]},
            geometry=[MultiLineString([line((0, 0), (100, 0))])], crs=imp.CRS)
        nodes = SimpleNamespace(replaced={"P1-1": {"node": "1", "number": "0070", "entry": stored("np", {"lngLat": lnglat(0, 0)})}})
        ends = imp.edges_at_proposals(network, nodes.replaced)
        self.assertEqual(ends, [(0, "P1-1")])
        out, _ = imp.apply_accepted_proposals(network, {"P1-1": "1"}, [], nodes.replaced)
        self.assertEqual(out.at[0, "knoten_anfang"], "1")
        found = imp.replaced_node_conflicts(out, network.geometry, nodes, ends, {"1": Point(X0 - 17, Y0)})
        self.assertEqual([c["abweichung_m"] for c in found], [17.0])
        self.assertEqual(imp.replaced_node_conflicts(out, network.geometry, nodes, ends, {"1": Point(X0, Y0)}), [])
        # The other end near the node does not count
        found = imp.replaced_node_conflicts(out, network.geometry, nodes, ends, {"1": Point(X0 + 101, Y0)})
        self.assertEqual([c["abweichung_m"] for c in found], [101.0])
        out["knoten_ende"] = "1"
        self.assertIn("an beiden Enden", imp.replaced_node_conflicts(out, network.geometry, nodes, ends, {"1": Point(X0, Y0)})[0]["grund"])

    def test_a_node_replaced_by_a_node_that_is_gone(self):
        _, conflicts = self.replaced_node_run(target="99999999")
        self.assertTrue(any(c["eintrag_id"] == "np" and "den es nicht (mehr) gibt" in c["grund"] for c in conflicts))
        self.assertIn(f"10000004_{DEAD_END}.01", self.read("ren_netz.gpkg").index)

    def test_an_app_node_on_a_replaced_proposal_does_not_take_it(self):
        """An active node without vorschlag_id on the proposal point: the replacement holds."""
        other = stored("nq", {"kind": "virtual_node", "name": "0071", "nummer": "0071", "lngLat": lnglat(100, 60.05),
                              "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 100.0}})
        self.replaced_node_run(more=[other])
        self.assertIn("10000004_10000005.01", self.read("ren_netz.gpkg").index)

    def test_a_replaced_proposal_taken_by_another_node_is_a_conflict(self):
        other = stored("nq", {"kind": "virtual_node", "name": "0071", "nummer": "0071", "herkunft": "vorschlag",
                              "vorschlag_id": DEAD_END, "lngLat": lnglat(100, 60),
                              "traeger": {"art": "ren", "ref": f"10000004_{DEAD_END}.01", "station_m": 100.0}})
        _, conflicts = self.replaced_node_run(more=[other])
        self.assertIn("10000004_0071.01", self.read("ren_netz.gpkg").index)
        self.assertTrue(any(c["eintrag_id"] == "np" and "das Ersetzen zählt nicht" in c["grund"] for c in conflicts))

    def test_replaced_node_counts_on_after_an_edge_named_the_other_way_round(self):
        network = gpd.GeoDataFrame({"element_nr": ["3_9.01", "P1-1_3.01"], "von_knoten": ["3", "P1-1"], "bis_knoten": ["9", "3"]},
                                   geometry=[line((0, 0), (10, 0)), line((0, 5), (10, 5))], crs=imp.CRS)
        out, _ = imp.apply_accepted_proposals(network, {"P1-1": "9"}, [], {"P1-1": {}})
        self.assertEqual(list(out["element_nr"]), ["3_9.01", "9_3.02"])

    def test_a_node_replaced_whose_proposal_is_gone(self):
        entry = stored("np", {})
        nodes = SimpleNamespace(accepted={"P1-1": "10000005"},
                                replaced={"P1-1": {"node": "10000005", "number": "0070", "entry": entry}})
        proposals = gpd.GeoDataFrame({"id": [], "art": [], "traeger_element_nr": []}, geometry=[], crs=imp.CRS)
        found = imp.proposal_conflicts(proposals, nodes)
        self.assertEqual([(c["ref"], c["eintrag_id"]) for c in found], [("P1-1", "np")])
        self.assertIn("durch Knoten 10000005 ersetzt", found[0]["grund"])

    def test_an_app_node_on_an_open_proposal_takes_it(self):
        """A node set in the app without vorschlag_id within 0.1 m of an open proposal counts as accepting it: the
        proposal id is replaced by its number, it does not split again, no conflict."""
        network = build_network()
        row = network.index[network["element_nr"] == "10000004_10000005.01"][0]
        network["von_knoten"] = network["von_knoten"].astype(str)
        network["bis_knoten"] = network["bis_knoten"].astype(str)
        network.loc[row, "element_nr"] = f"10000004_{DEAD_END}.01"
        network.loc[row, "bis_knoten"] = DEAD_END
        network.to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        entries = [stored("nq", {"kind": "virtual_node", "name": "0071", "nummer": "0071", "lngLat": lnglat(100, 60.05),
                                 "traeger": {"art": "ren", "ref": f"10000004_{DEAD_END}_gone.01", "station_m": 100.0}})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        stats, conflicts = self.run_import()
        self.assertIn("10000004_0071.01", self.read("ren_netz.gpkg").index)
        self.assertEqual(stats["vorschlaege_uebernommen"], 1)
        self.assertFalse(any(c["eintrag_id"] == "nq" for c in conflicts), conflicts)
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg").set_index("Knotenpunkt-ID")
        self.assertEqual(nodes.loc["0071", "vorschlag_id"], DEAD_END)

    def test_a_correction_back_at_the_original_is_skipped(self):
        """A correction reset to the original changes nothing: not applied, no conflict, even when step 1 has moved
        the line since (here its end, 0.3 m)."""
        network = gpd.GeoDataFrame({"element_nr": ["1_2.01"]}, geometry=[MultiLineString([line((0, 0), (100, 0.3))])],
                                   crs=imp.CRS)
        old = coords((0, 0), (50, 0), (100, 0))
        entries = [stored("c", correction("1_2.01", "1_2.01", old, old, {}, [change("zurueckgesetzt")]))]
        corrected, conflicts, stats, _ = imp.apply_corrections(network, entries)
        self.assertEqual((conflicts, stats["angewendet"]), ([], 0))
        self.assertTrue(corrected.geometry.iloc[0].equals(network.geometry.iloc[0]))

    def test_edge_ends_move_onto_their_virtual_node(self):
        """Ends up to 3 m from the virtual node they name end exactly on it; where all edges of a node meet farther
        away, nothing moves and a person decides (conflict)."""
        network = gpd.GeoDataFrame(
            {"element_nr": ["1_0060.01", "0060_2.01", "3_0061.01", "0061_4.01"],
             "von_knoten": ["1", "0060", "3", "0061"], "bis_knoten": ["0060", "2", "0061", "4"],
             "knoten_anfang": [None] * 4, "knoten_ende": [None] * 4},
            geometry=[MultiLineString([line((0, 0), (49, 1))]), MultiLineString([line((50.5, 0), (100, 0))]),
                      MultiLineString([line((0, 100), (40, 100))]), MultiLineString([line((40, 100), (100, 100))])],
            crs=imp.CRS)
        nodes = {"0060": Point(X0 + 50, Y0), "0061": Point(X0 + 50, Y0 + 100)}
        out, original, moved, conflicts = imp.snap_ends_to_virtual_nodes(network, network.geometry, nodes)
        self.assertEqual(moved, 2)
        self.assertTrue(Point(out.geometry.iloc[0].geoms[0].coords[-1]).equals(nodes["0060"]))
        self.assertTrue(Point(out.geometry.iloc[1].geoms[0].coords[0]).equals(nodes["0060"]))
        self.assertTrue(Point(original.iloc[0].geoms[0].coords[-1]).equals(nodes["0060"]))
        self.assertTrue(out.geometry.iloc[2].equals(network.geometry.iloc[2]))  # 10 m away: not moved
        self.assertEqual([(c["ref"], c["abweichung_m"]) for c in conflicts], [("0061", 10.0)])
        self.assertIn("treffen sich 10.0 m neben dem Knoten", conflicts[0]["grund"])

    def test_app_metres_become_metres_of_the_line(self):
        """Berlin-Dresden 54490005_56480001.01 (2026-12-02): the app cut at 1431 m (sphere), node 0459 lies at 1434.9 m
        in EPSG:25833. The station of a part key is converted before snapping to the node."""
        line = LineString([(X0, Y0), (X0 + 2000, Y0 + 1000)])
        app = imp.app_length_m(line)
        self.assertAlmostEqual(line.length / app, 1.0025, places=3)
        self.assertAlmostEqual(imp.app_to_utm_m(line, app / 2), line.length / 2, places=6)

    def test_an_official_node_moved_by_hand_is_a_note(self):
        """Bäkebrücke 40450005 (2026-12-02): a person moved the Detailnetz node with all its edges 18 m. The edges meet
        at the new place: a note (knoten_von_hand), no conflict. Without the corrections it stays a conflict."""
        network = gpd.GeoDataFrame(
            {"element_nr": ["1_40450005.01", "40450005_2.01"], "von_knoten": ["1", "40450005"],
             "bis_knoten": ["40450005", "2"], "knoten_anfang": [None] * 2, "knoten_ende": [None] * 2},
            geometry=[MultiLineString([line((0, 0), (50, 18))]), MultiLineString([line((50, 18), (100, 0))])],
            crs=imp.CRS)
        before = gpd.GeoSeries([MultiLineString([line((0, 0), (50, 0))]), MultiLineString([line((50, 0), (100, 0))])],
                               index=network.index, crs=imp.CRS)
        nodes = {"40450005": Point(X0 + 50, Y0)}
        _, _, _, conflicts = imp.snap_ends_to_virtual_nodes(network, before, nodes)
        self.assertEqual([(c["art"], c["ref"], c["abweichung_m"]) for c in conflicts],
                         [("knoten_von_hand", "40450005", 18.0)])
        _, _, _, conflicts = imp.snap_ends_to_virtual_nodes(network, network.geometry, nodes)
        self.assertEqual([c["art"] for c in conflicts], ["knoten"])
        # 25430011: one end laid by hand onto where the others meet is enough
        one = gpd.GeoSeries([network.geometry.iloc[0], before.iloc[1]], index=network.index, crs=imp.CRS)
        one.iloc[1] = MultiLineString([line((50, 18), (100, 0))])
        one.iloc[0] = MultiLineString([line((0, 0), (50, 0))])
        _, _, _, conflicts = imp.snap_ends_to_virtual_nodes(network, one, nodes)
        self.assertEqual([c["art"] for c in conflicts], ["knoten_von_hand"])

    def test_renamed_element_nr_never_collides(self):
        network = imp.gpd.GeoDataFrame({"element_nr": ["P1-2_5.01", "0070_5.01"], "von_knoten": ["P1-2", "0070"],
                                        "bis_knoten": ["5", "5"]}, geometry=[LineString([(0, 0), (1, 1)])] * 2, crs=imp.CRS)
        out, changed = imp.apply_accepted_proposals(network, {"P1-2": "0070"}, [])
        self.assertEqual(changed, 1)
        self.assertEqual(sorted(out["element_nr"]), ["0070_5.01", "0070_5.02"])
        self.assertEqual(out.loc[0, "element_nr_eingabe"], "P1-2_5.01")

    def test_split_uses_the_actual_end_nodes_of_a_kept_edge(self):
        """A kept edge whose element_nr names other nodes than its ends (knoten_anfang V9): the pieces use the real
        end node, so the app and the file agree."""
        network = build_network()
        network["knoten_anfang"] = None
        network["knoten_ende"] = None
        row = network.index[network["element_nr"] == "10000001_10000002.01"][0]
        network.loc[row, ["knoten_anfang", "knoten_ende"]] = ["V9", "10000002"]
        network.to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        entries = [stored("nx", {"kind": "virtual_node", "name": "VX", "name_vorschlag": "0060", "nummer": "0060", "lngLat": lnglat(50, 0),
                                 "traeger": {"art": "ren", "ref": "10000001_10000002.01", "station_m": 50.0}})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        self.run_import()
        out = self.read("ren_netz.gpkg")
        self.assertNotIn("10000001_10000002.01", out.index)
        first, second = out.loc["V9_0060.01"], out.loc["0060_10000002.01"]
        self.assertEqual((first["von_knoten"], first["bis_knoten"]), ("V9", "0060"))
        self.assertEqual((second["von_knoten"], second["bis_knoten"]), ("0060", "10000002"))
        self.assertEqual(first["ursprung_element_nr"], "10000001_10000002.01")
        self.assertAlmostEqual(first["laenge_m"], 50.0, delta=0.1)

    def test_two_nodes_closer_than_half_a_metre_split_once(self):
        entries = [stored("na", {"kind": "virtual_node", "name": "VA", "name_vorschlag": "0061", "nummer": "0061", "lngLat": lnglat(40, 160),
                                 "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 40.0}}),
                   stored("nb", {"kind": "virtual_node", "name": "VB", "name_vorschlag": "0062", "nummer": "0062", "lngLat": lnglat(40.3, 160),
                                 "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 40.3}})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        out = self.read("ren_netz.gpkg")
        self.assertIn("10000009_0061.01", out.index)
        self.assertIn("0061_10000010.01", out.index)
        self.assertFalse(any("0062" in str(number) for number in out.index))
        self.assertTrue(any(c["eintrag_id"] == "nb" and "teilt die Kante nicht" in c["grund"] for c in conflicts))
        self.assertGreater(out.geometry.length.min(), 0.5)

    def test_host_without_nodes_is_a_conflict_not_a_crash(self):
        """A host edge without von_knoten/bis_knoten (pandas gives NaN, a float) used to stop the split with a TypeError."""
        network = build_network()
        network["von_knoten"] = network["von_knoten"].astype(object)
        network["bis_knoten"] = network["bis_knoten"].astype(object)
        network.loc[network["element_nr"] == "10000009_10000010.01", ["von_knoten", "bis_knoten"]] = None
        network["von_knoten"] = network["von_knoten"].astype("string").astype("str")
        network["bis_knoten"] = network["bis_knoten"].astype("string").astype("str")
        network.loc[network["element_nr"] == "10000009_10000010.01", ["von_knoten", "bis_knoten"]] = float("nan")
        network.to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        entries = [stored("nh", {"kind": "virtual_node", "name": "VH", "name_vorschlag": "0063", "nummer": "0063", "lngLat": lnglat(40, 160),
                                 "traeger": {"art": "ren", "ref": "10000009_10000010.01", "station_m": 40.0}})]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        self.assertTrue(any(c["eintrag_id"] == "nh" and "ohne Knoten" in c["grund"] for c in conflicts))
        self.assertIn("10000009_10000010.01", self.read("ren_netz.gpkg").index)

    def test_undo_fields(self):
        original = [[13.0, 52.0], [13.1, 52.1]]
        inserted = [13.05, 52.07]
        coordinates, attribute = imp.replay(original, [
            {"vorgang_id": "a", "art": "eingefuegt", "index": 1, "nach": inserted},
            {"vorgang_id": "b", "art": "attribut", "feld": "verkehrsrichtung", "nach_wert": "R"},
            # Rücknahme von a: Zurücksetzen, dann alles außer a wiederholen
            {"vorgang_id": "c", "art": "zurueckgesetzt", "macht_rueckgaengig": "a"},
            {"vorgang_id": "c", "art": "attribut", "feld": "verkehrsrichtung", "nach_wert": "R",
             "beschreibung": "Wiederholt: Verkehrsrichtung"},
        ])
        self.assertEqual(coordinates, original)
        self.assertEqual(attribute, {"verkehrsrichtung": "R"})

    def test_replay_like_the_app(self):
        original = [[13.0, 52.0], [13.1, 52.1]]
        moved = [13.0, 52.5]
        # verschoben: Index außerhalb oder negativ wird übersprungen
        for index in (2, -1):
            self.assertEqual(imp.replay(original, [{"art": "verschoben", "index": index, "nach": moved}])[0], original)
        # eingefuegt: Index hinter dem Ende wird übersprungen, am Ende (= Länge) geht
        self.assertEqual(imp.replay(original, [{"art": "eingefuegt", "index": 3, "nach": moved}])[0], original)
        self.assertEqual(imp.replay(original, [{"art": "eingefuegt", "index": 2, "nach": moved}])[0], original + [moved])
        self.assertEqual(imp.replay(original, [{"art": "eingefuegt", "index": -1, "nach": moved}])[0], original)
        # entfernt: nur innere Stützpunkte, die Enden bleiben
        three = [[13.0, 52.0], [13.05, 52.05], [13.1, 52.1]]
        self.assertEqual(imp.replay(three, [{"art": "entfernt", "index": 1}])[0], [three[0], three[2]])
        for index in (0, 2, 5):
            self.assertEqual(imp.replay(three, [{"art": "entfernt", "index": index}])[0], three)
        # unbekannte Art: ignoriert, kein Fehler
        self.assertEqual(imp.replay(original, [{"art": "gibt_es_nicht"}]), (original, {}))
        # attribut nur für die drei Felder
        _, attribute = imp.replay(original, [{"art": "attribut", "feld": "ausgeschlossen", "nach_wert": True},
                                             {"art": "attribut", "feld": "irgendwas", "nach_wert": "x"},
                                             {"art": "attribut", "feld": "fahrbahn_typ", "nach_wert": "einbahnstrasse"}])
        self.assertEqual(attribute, {"fahrbahn_typ": "einbahnstrasse"})
        # ausgeschlossen: nur nach_wert True zählt
        for value, expected in ((True, True), (False, False), ("ja", False), (None, False)):
            self.assertEqual(imp.replay(original, [{"art": "ausgeschlossen", "nach_wert": value}])[1],
                             {"ausgeschlossen": expected})

    def test_missing_duplicate_and_vertex_count(self):
        entries = build_entries()
        a0 = coords((0, 0), (50, 0), (100, 0))
        # Ref fehlt: kein Ausweichen auf eine andere Linie derselben element_nr
        entries.append(stored("x1", correction("10000001_10000002.01#2", "10000001_10000002.01", a0, a0,
                                               {"verkehrsrichtung": "R"}, [change("attribut", feld="verkehrsrichtung", von_wert="B", nach_wert="R")])))
        # Doppelter Eintrag zur selben Kante: keiner wird angewendet
        c0 = coords((0, 40), (100, 40))
        entries.append(stored("x2", correction("10000003_10000004.01", "10000003_10000004.01", c0, c0,
                                               {"verkehrsrichtung": "G"}, [change("attribut", feld="verkehrsrichtung", von_wert="B", nach_wert="G")])))
        # andere Stützpunktzahl als im Netz (3 statt 2), die Linie weicht in der Mitte ab: bei einer Korrektur der Lage
        # eine Abweichung (nur an den Enden wäre es erlaubt, see EndsFromStepOneTest)
        d3 = coords((0, 120), (50, 121), (100, 120))
        entries.append(stored("x3", correction("10000007_10000008.01", "10000007_10000008.01", d3,
                                               coords((0, 120), (50, 122), (100, 120)), {"verkehrsrichtung": "R"}, [])))
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        reasons = {c["eintrag_id"]: c["grund"] for c in conflicts}
        self.assertIn("fehlt im Eingangsnetz", reasons["x1"])
        self.assertIn("Mehrere Einträge", reasons["x2"])
        self.assertIn("Mehrere Einträge", reasons["e3"])
        self.assertIn("andere Stützpunktzahl", reasons["x3"])
        corrected = self.read("ren_netz_korrigiert.gpkg")
        self.assertEqual(corrected.loc["10000003_10000004.01", "verkehrsrichtung_korrigiert"], "nein")

    def test_direction_cleared(self):
        """Direction set to "nicht erfasst" (null) in the app: empty in both networks, marked as corrected."""
        entries = [entry for entry in build_entries() if entry["data"].get("kante", {}).get("ref") != "10000007_10000008.01"]
        d0 = coords((0, 120), (100, 120))
        entries.append(stored("x4", correction("10000007_10000008.01", "10000007_10000008.01", d0, d0,
                                               {"verkehrsrichtung": None},
                                               [change("attribut", feld="verkehrsrichtung", von_wert="B", nach_wert=None)])))
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        self.assertNotIn("x4", {c["eintrag_id"] for c in conflicts})
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            network = self.read(name)
            # Radvorrangnetz: not recorded counts as both ways (set_default_direction)
            self.assertEqual(network.loc["10000007_10000008.01", "verkehrsrichtung"], "B", name)
            self.assertEqual(network.loc["10000007_10000008.01", "verkehrsrichtung_original"], "B", name)
            self.assertEqual(network.loc["10000007_10000008.01", "verkehrsrichtung_korrigiert"], "ja", name)

    def class_entry(self, entry_id, ref, value, begruendung="Die Linie des Senats verläuft dort, wo es keinen Weg gibt",
                    von_wert="Radvorrangnetz"):
        """An attribute-only correction of the network class of an edge of build_network()."""
        original = coords(*line_points(ref))
        row = {"art": "attribut", "feld": "radverkehrsnetz", "von_wert": von_wert, "nach_wert": value,
               **({"begruendung": begruendung} if begruendung is not None else {})}
        return stored(entry_id, correction(ref, ref, original, original, {"radverkehrsnetz": value}, [change(**row)]))

    def test_network_class_correction(self):
        """The class of the input is rerouted on purpose: the corrected class is in both networks, the mark columns say what it was."""
        ref = "10000009_10000010.01"  # the virtual node n1 splits it, both pieces carry the class
        entries = build_entries() + [self.class_entry("c1", ref, imp.ren.RVN_ERGAENZUNG)]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        stats, conflicts = self.run_import()
        self.assertNotIn("c1", {c["eintrag_id"] for c in conflicts})
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            network = self.read(name)
            pieces = network[network["eintrag_ids"].fillna("").str.contains("c1")]
            self.assertEqual(len(pieces), 2, name)
            self.assertEqual(set(pieces["radverkehrsnetz"]), {"Radergänzungsnetz"}, name)
            self.assertEqual(set(pieces["radverkehrsnetz_original"]), {"Radvorrangnetz"}, name)
            self.assertEqual(set(pieces["radverkehrsnetz_korrigiert"]), {"ja"}, name)
            for text in pieces["aenderung"]:
                self.assertIn("Netzklasse: Radergänzungsnetz (vorher: Radvorrangnetz), Begründung: Die Linie des Senats "
                              "verläuft dort, wo es keinen Weg gibt", text, name)
            # An edge without a correction stays as it was
            plain = network.loc["10000003_10000004.01"]
            self.assertEqual((plain["radverkehrsnetz"], plain["radverkehrsnetz_original"], plain["radverkehrsnetz_korrigiert"]),
                             ("Radvorrangnetz", "Radvorrangnetz", "nein"), name)
            self.assertNotIn("Netzklasse", str(plain["aenderung"]), name)
            self.assertEqual(set(network.loc[~network.index.isin(pieces.index), "radverkehrsnetz_korrigiert"]), {"nein"}, name)
        self.assertEqual(stats["klasse_korrigiert"], 2)
        # The mapping files read the same class
        for name in ("ren_netz_kartierung", "ren_netz_kartierung_korrigiert"):
            mapping = gpd.read_file(self.dir / "out" / f"{name}.gpkg", layer="ren_netz")
            self.assertEqual(set(mapping.loc[mapping["radverkehrsnetz_korrigiert"] == "ja", "radverkehrsnetz"]),
                             {"Radergänzungsnetz"}, name)

    def test_network_class_correction_survives_processing_preparation(self):
        """prepare_ren_netz (processing) takes the class of the step 3 files as it is; netz_aenderung comes from the history."""
        sys.path.append(str(Path(__file__).resolve().parent.parent / "processing"))
        sys.path.append(str(Path(__file__).resolve().parent.parent / "processing" / "scripts"))
        import prepare_ren_netz as prn
        ref = "10000003_10000004.01"
        entries = [self.class_entry("c1", ref, imp.ren.RVN_KEIN)]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        self.run_import()
        no_nodes = gpd.GeoDataFrame({prn.vk.ID_COLUMN: [], "geometry": []}, geometry="geometry", crs=imp.CRS)
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            source = gpd.read_file(self.dir / "out" / name, layer="ren_netz")
            source = source[source["element_nr"] == ref].reset_index(drop=True)
            self.assertEqual(source.loc[0, "radverkehrsnetz"], "Kein Radverkehrsnetz vorhanden", name)
            prepared = prn.vorbereiten(source, no_nodes, name != "ren_netz.gpkg", modus="warnung")
            self.assertEqual(prepared.loc[0, "radverkehrsnetz"], "Kein Radverkehrsnetz vorhanden", name)

    def test_network_class_without_reason_or_with_unknown_value_is_a_conflict(self):
        entries = [self.class_entry("c1", "10000003_10000004.01", imp.ren.RVN_ERGAENZUNG, begruendung=None),
                   self.class_entry("c2", "10000004_10000005.01", imp.ren.RVN_ERGAENZUNG, begruendung="   "),
                   self.class_entry("c3", "10000005_10000006.01", "Radschnellweg")]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        reasons = {c["eintrag_id"]: c["grund"] for c in conflicts}
        self.assertIn("ohne Begründung", reasons["c1"])
        self.assertIn("ohne Begründung", reasons["c2"])
        self.assertIn("Radschnellweg", reasons["c3"])
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            network = self.read(name)
            for element_nr in ("10000003_10000004.01", "10000004_10000005.01", "10000005_10000006.01"):
                self.assertEqual(network.loc[element_nr, "radverkehrsnetz"], "Radvorrangnetz", (name, element_nr))
                self.assertEqual(network.loc[element_nr, "radverkehrsnetz_korrigiert"], "nein", (name, element_nr))

    def test_network_class_set_back_to_the_input_class_is_not_marked(self):
        entries = [self.class_entry("c1", "10000003_10000004.01", imp.ren.RVN_VORRANG)]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        self.run_import()
        network = self.read("ren_netz.gpkg")
        self.assertEqual(network.loc["10000003_10000004.01", "radverkehrsnetz"], "Radvorrangnetz")
        self.assertEqual(network.loc["10000003_10000004.01", "radverkehrsnetz_korrigiert"], "nein")

    def main_road_entry(self, entry_id, ref, value, begruendung="Ersetzt die ausgeschlossene Mittellinie"):
        """An attribute-only correction of `hauptverkehrsstrasse` of an edge of build_network() (nein in the input)."""
        original = coords(*line_points(ref))
        row = {"art": "attribut", "feld": "hauptverkehrsstrasse", "von_wert": "nein", "nach_wert": value,
               "begruendung": begruendung}
        return stored(entry_id, correction(ref, ref, original, original, {"hauptverkehrsstrasse": value}, [change(**row)]))

    def test_main_road_correction(self):
        """The same path as the network class: value in all result files, original and reason kept, nothing else changed."""
        ref = "10000009_10000010.01"  # the virtual node n1 splits it, both pieces carry the value
        entries = build_entries() + [self.main_road_entry("h1", ref, "ja")]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        self.assertNotIn("h1", {c["eintrag_id"] for c in conflicts})
        for name in ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg"):
            network = self.read(name)
            pieces = network[network["eintrag_ids"].fillna("").str.contains("h1")]
            self.assertEqual(len(pieces), 2, name)
            self.assertEqual(set(pieces["hauptverkehrsstrasse"]), {"ja"}, name)
            self.assertEqual(set(pieces["hauptverkehrsstrasse_original"]), {"nein"}, name)
            self.assertEqual(set(pieces["hauptverkehrsstrasse_korrigiert"]), {"ja"}, name)
            self.assertEqual(set(pieces["radverkehrsnetz_korrigiert"]), {"nein"}, name)
            for text in pieces["aenderung"]:
                self.assertIn("Hauptverkehrsstraße: ja (vorher: nein), Begründung: Ersetzt die ausgeschlossene Mittellinie",
                              text, name)
            others = network.loc[~network.index.isin(pieces.index)]
            self.assertEqual(set(others["hauptverkehrsstrasse_korrigiert"]), {"nein"}, name)
            self.assertNotIn("ja", set(others["hauptverkehrsstrasse"]), name)
        for name in ("ren_netz_kartierung", "ren_netz_kartierung_korrigiert"):
            mapping = gpd.read_file(self.dir / "out" / f"{name}.gpkg", layer="ren_netz")
            self.assertEqual(int((mapping["hauptverkehrsstrasse"] == "ja").sum()), 2, name)

    def test_same_reason_with_semicolon_on_both_fields_stays_whole(self):
        ref, reason = "10000003_10000004.01", "Mittellinie raus;\nFahrbahnen gelten"
        entry = self.class_entry("c1", ref, imp.ren.RVN_ERGAENZUNG, begruendung=reason)
        road = self.main_road_entry("c1", ref, "ja", begruendung=reason)
        entry["data"]["attribute"].update(road["data"]["attribute"])
        entry["data"]["aenderungen"] += road["data"]["aenderungen"]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": [entry]}), encoding="utf-8")
        self.run_import()
        text = self.read("ren_netz.gpkg").loc[ref, "aenderung"]
        self.assertEqual(text.count("Begründung: Mittellinie raus, Fahrbahnen gelten"), 2)

    def test_main_road_without_reason_or_with_unknown_value_is_a_conflict(self):
        entries = [self.main_road_entry("h1", "10000003_10000004.01", "ja", begruendung="  "),
                   self.main_road_entry("h2", "10000004_10000005.01", "vielleicht")]
        self.export.write_text(json.dumps({"gebiet": "test", "exported_at": "x", "entries": entries}), encoding="utf-8")
        _, conflicts = self.run_import()
        reasons = {c["eintrag_id"]: c["grund"] for c in conflicts}
        self.assertIn("Hauptverkehrsstraße ohne Begründung", reasons["h1"])
        self.assertIn("vielleicht", reasons["h2"])
        self.assertNotIn("ja", set(self.read("ren_netz.gpkg")["hauptverkehrsstrasse"]))

    def test_replay_of_the_network_class(self):
        original = [[13.0, 52.0], [13.1, 52.1]]
        _, attribute = imp.replay(original, [{"art": "attribut", "feld": "radverkehrsnetz", "nach_wert": "Radergänzungsnetz",
                                              "begruendung": "x"},
                                             {"art": "attribut", "feld": "irgendwas", "nach_wert": "x"}])
        self.assertEqual(attribute, {"radverkehrsnetz": "Radergänzungsnetz"})  # an unknown field stays ignored

    def test_replay(self):
        original = [[13.0, 52.0], [13.1, 52.1]]
        coordinates, attribute = imp.replay(original, [
            {"art": "eingefuegt", "index": 1, "nach": [13.05, 52.07]},
            {"art": "verschoben", "index": 0, "nach": [13.0, 52.01]},
            {"art": "attribut", "feld": "verkehrsrichtung", "nach_wert": "R"},
            {"art": "ausgeschlossen", "nach_wert": True},
        ])
        self.assertEqual(coordinates, [[13.0, 52.01], [13.05, 52.07], [13.1, 52.1]])
        self.assertEqual(attribute, {"verkehrsrichtung": "R", "ausgeschlossen": True})
        coordinates, attribute = imp.replay(original, [{"art": "attribut", "feld": "fahrbahn_typ", "nach_wert": "einbahnstrasse"},
                                                       {"art": "zurueckgesetzt"}])
        self.assertEqual((coordinates, attribute), (original, {}))


def part_network():
    """Netz für die Teile von Kanten: REN+-Kante mit der element_nr der Detailnetzkante (nur die ersten 265 m, ihr Ende ist der
    Vorschlag P389311-5821624), zu teilende und nicht geteilte Kanten."""
    rows = [
        # element_nr, Geometrie, Routen (auto), knoten_ende
        ("47550027_47550059.01", MultiLineString([line((0, 1000), (265, 1000))]), None, "P389311-5821624"),
        ("10000001_10000002.01", MultiLineString([line((0, 0), (100, 0))]), None, None),
        ("10000003_10000004.01", MultiLineString([line((0, 40), (100, 40))]), "Route B; Route Z", None),
        ("10000005_10000006.01", MultiLineString([line((0, 80), (100, 80))]), None, None),
    ]
    network = gpd.GeoDataFrame(
        {"lfd_nr": list(range(1, len(rows) + 1)), "element_nr": [r[0] for r in rows], "bearbeitet_2025": ["nein"] * len(rows),
         "laenge_m": [round(r[1].length, 1) for r in rows], "element_nr_berechnet": ["nein"] * len(rows),
         "von_knoten": pd.array([int(r[0].split("_")[0]) for r in rows], dtype="Int64"),
         "bis_knoten": pd.array([int(r[0].split("_")[1].split(".")[0]) for r in rows], dtype="Int64"),
         "knoten_anfang": [None] * len(rows), "knoten_ende": [r[3] for r in rows],
         "bezirksnummer": pd.array([1] * len(rows), dtype="Int64"), "strassenname": [None] * len(rows),
         "radverkehrsnetz": ["Radvorrangnetz"] * len(rows), "strassenklasse": [None] * len(rows),
         "netz_quellen": ["radverkehrsnetz"] * len(rows), "in_detailnetz": ["ja"] * len(rows),
         "hauptverkehrsstrasse": ["nein"] * len(rows), "anteil_2025": [0.0] * len(rows), "verkehrsrichtung": ["B"] * len(rows),
         "quelle": ["radnetz"] * len(rows), "grund_aufnahme": [None] * len(rows),
         "routen_fernradweg": [r[2] for r in rows], "routen_quelle": [("auto" if r[2] else None) for r in rows]},
        geometry=[r[1] for r in rows], crs=imp.CRS)
    return network


def part_detailnetz():
    """Die Detailnetzkante ist 390 m lang, REN+ trägt nur die ersten 265 m unter derselben element_nr. Die zweite Detailnetzkante
    liegt gar nicht im REN+."""
    return gpd.GeoDataFrame(
        {"element_nr": ["47550027_47550059.01", "47550030_47550031.01"], "beginnt_bei_vp": ["47550027", "47550030"],
         "endet_bei_vp": ["47550059", "47550031"], "strassenname": ["Testweg", "Nebenweg"], "verkehrsebene": [0, 0],
         "okstra_id": ["x", "y"], "verkehrsrichtung": ["R", "R"], "strassenklasse1": ["V", "V"], "strassenklasse2": ["STRA", "STRA"]},
        geometry=[MultiLineString([line((0, 1000), (390, 1000))]), MultiLineString([line((0, 1200), (200, 1200))])], crs=imp.CRS)


def part_sections():
    rows = [("route-a@0-100", "Route A", ""), ("route-b@0-100", "Route B", "ren:10000003_10000004.01"),
            ("route-z@0-100", "Route Z", "ren:10000003_10000004.01")]
    rows += [(f"route-{name}@0-100", f"Route {name.upper()}", "") for name in "cdefghijkl"]
    return gpd.GeoDataFrame(
        {"id": [r[0] for r in rows], "radfernweg": [r[1] for r in rows], "kanten": [r[2] for r in rows]},
        geometry=[line((0, 500 + 10 * i), (100, 500 + 10 * i)) for i in range(len(rows))], crs=imp.CRS)


def part_entries():
    def node(entry_id, number, x, y, host):
        return stored(entry_id, {"kind": "virtual_node", "name": number, "name_vorschlag": number, "nummer": number,
                                 "lngLat": lnglat(x, y), "traeger": host})

    def part(entry_id, section, route, *keys):
        return assignment(entry_id, f"route-{section}@0-100", route, "zugeordnet", list(keys))

    detail = "detailnetz:47550027_47550059.01"
    return [
        node("nA", "0054", 40, 0, {"art": "ren", "ref": "10000001_10000002.01", "station_m": 40.0}),
        node("nB", "0055", 50, 40, {"art": "ren", "ref": "10000003_10000004.01", "station_m": 50.0}),
        node("nC", "0060", 100, 1200, {"art": "detailnetz", "ref": "47550030_47550031.01", "station_m": 100.0}),
        stored("k5", {"kind": "new_edge", "von": "k:10000001", "bis": "k:10000002", "coordinates": coords((0, 200), (100, 200)),
                      "quelle": "gezeichnet"}, created="2026-11-12T09:30:00Z"),
        node("nD", "0057", 50, 200, {"art": "neu", "ref": "k5", "station_m": 50.0}),
        # REN+ und gezeichnete Kante: die Route bekommt nur die Teilkante innerhalb von a-b
        part("zA", "a", "Route A", "ren:10000001_10000002.01@40-100"),
        part("zK", "k", "Route K", "neu:k5@50-100"),
        # Detailnetzkante: nur das Stück ab 265 m kommt ins Netz; dasselbe Stück (264 rastet bei 265 ein) einmal, mit beiden Routen
        part("zC", "c", "Route C", detail + "@265-390"),
        part("zD", "d", "Route D", detail + "@264-391"),
        # Stück zwischen Kantenanfang und virtuellem Knoten 0060
        part("zE", "e", "Route E", "detailnetz:47550030_47550031.01@0-100"),
        # Umlegung: Route B liegt automatisch auf 10000003_10000004.01, ein Teil davon nennt die Kante, Route Z wird auf eine
        # andere Kante gelegt und verliert sie dort
        part("zB", "b", "Route B", "ren:10000003_10000004.01@0-50"),
        part("zZ", "z", "Route Z", "ren:10000001_10000002.01@0-40"),
        # Konflikte: leerer Bereich, fehlende Kanten, kein Knoten an der Grenze, Kante nicht geteilt, keine Teilkante im Bereich
        part("zF", "f", "Route F", detail + "@500-600"),
        part("zG", "g", "Route G", "detailnetz:99999999_99999998.01@0-10"),
        part("zH", "h", "Route H", detail + "@150-390"),
        part("zI", "i", "Route I", "ren:10000005_10000006.01@0-50"),
        part("zJ", "j", "Route J", "ren:99999999_99999999.01@0-10"),
        part("zL", "l", "Route L", "neu:k5@0-10"),
    ]


class PartAssignmentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        part_network().to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        part_sections().to_file(self.dir / "radfernweg_abschnitte.gpkg", layer=imp.SECTIONS_LAYER, driver="GPKG")
        part_detailnetz().to_file(self.dir / "detailnetz.gpkg", driver="GPKG")
        build_registry().to_file(self.dir / "registry.gpkg", layer=imp.VIRTUAL_NODES_LAYER, driver="GPKG")
        build_proposals().iloc[0:0].to_file(self.dir / "proposals.gpkg", layer=imp.ren.PROPOSALS_LAYER, driver="GPKG")

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, entries=None):
        export = {"gebiet": "test", "exported_at": "x", "entries": part_entries() if entries is None else entries}
        stats, conflicts = imp.run(export, ren_path=self.dir / "ren_netz_auto.gpkg", output_dir=self.dir / "out",
                                   virtual_nodes_path=self.dir / "app-output" / "virtuelle_knoten.gpkg",
                                   new_edges_path=self.dir / "app-output" / "touristische_kanten.gpkg",
                                   detail_path=self.dir / "detailnetz.gpkg", sections_path=self.dir / "radfernweg_abschnitte.gpkg",
                                   registry_path=self.dir / "registry.gpkg", proposals_path=self.dir / "proposals.gpkg")
        networks = {name: gpd.read_file(self.dir / "out" / name, layer="ren_netz") for name in
                    ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg")}
        return stats, conflicts, networks

    def test_split_key(self):
        self.assertEqual(imp.split_part_key("detailnetz:47550027_47550059.01@265-390"), ("detailnetz:47550027_47550059.01", 265, 390))
        self.assertEqual(imp.split_part_key("ren:P389311-5821624_44560041.01@0-50"), ("ren:P389311-5821624_44560041.01", 0, 50))
        self.assertEqual(imp.split_part_key("neu:abc#2@5-9"), ("neu:abc#2", 5, 9))
        self.assertEqual(imp.split_part_key("ren:10000001_10000002.01"), ("ren:10000001_10000002.01", None, None))

    def test_detailnetz_part_is_a_new_row_with_its_own_element_nr(self):
        _, conflicts, networks = self.run_import()
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            self.assertTrue(by_nr.index.is_unique, name)
            # the REN+ row with the same element_nr as the Detailnetz edge gets no route
            ren_row = by_nr.loc["47550027_47550059.01"]
            self.assertTrue(pd.isna(ren_row["routen_fernradweg"]), name)
            self.assertEqual(ren_row["quelle"], "radnetz")
            # the piece 265-390 m: node at the end of REN+ and the end of the edge, both routes, taken in once
            piece = by_nr.loc["P389311-5821624_47550059.01"]
            self.assertEqual(piece["quelle"], "detailnetz_manuell")
            self.assertEqual(piece["grund_aufnahme"], "radfernweg_manuell")
            self.assertEqual(piece["routen_fernradweg"], "Route C; Route D")
            self.assertEqual(piece["routen_quelle"], "manuell")
            self.assertAlmostEqual(piece["laenge_m"], 125.0, delta=0.1)
            self.assertEqual(piece["ursprung_element_nr"], "47550027_47550059.01")
            self.assertEqual(piece["eintrag_ids"], "zC; zD")
            self.assertIn("Stück 265–390 m der Detailnetzkante 47550027_47550059.01", piece["aenderung"])
            self.assertEqual((piece["von_knoten"], piece["bis_knoten"]), ("P389311-5821624", "47550059"))
            geometry = piece.geometry.geoms[0]
            self.assertAlmostEqual(geometry.coords[0][0] - X0, 265.0, delta=0.1)
            self.assertAlmostEqual(geometry.coords[-1][0] - X0, 390.0, delta=0.1)
            # the piece before the virtual node of the app 0060 at 100 m: named by the number of the node
            first = by_nr.loc["47550030_0060.01"]
            self.assertEqual(first["routen_fernradweg"], "Route E")
            self.assertAlmostEqual(first["laenge_m"], 100.0, delta=0.1)
            self.assertEqual(list(network["element_nr"]).count("P389311-5821624_47550059.01"), 1)

    def test_node_with_detailnetz_host_splits_the_ren_row_it_lies_on(self):
        """Träger `detailnetz`: geteilt wird die REN+-Zeile, auf der der Knoten liegt, auch wenn sie eine andere element_nr hat
        als die Detailnetzkante; liegt dort keine REN+-Zeile, teilt der Knoten nichts."""
        def node(entry_id, number, x, y, ref):
            return stored(entry_id, {"kind": "virtual_node", "name": number, "name_vorschlag": number, "nummer": number,
                                     "lngLat": lnglat(x, y), "traeger": {"art": "detailnetz", "ref": ref, "station_m": float(x)}})
        entries = [
            node("nE", "0070", 100, 1000, "47550027_47550059.01"),   # gleiche Nummer, REN+ trägt die ersten 265 m
            node("nF", "0071", 50, 80, "99999999_99999998.01"),      # andere Nummer, Lage auf 10000005_10000006.01
            node("nG", "0072", 300, 1000, "47550027_47550059.01"),   # hinter dem REN+-Ende: nichts zu teilen
            node("nH", "0073", 100, 1200, "47550030_47550031.01"),   # nicht im REN+
        ]
        _, conflicts, networks = self.run_import(entries)
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            for gone in ("47550027_47550059.01", "10000005_10000006.01"):
                self.assertNotIn(gone, by_nr.index, name)
            self.assertEqual(sorted(by_nr.index[by_nr["ursprung_element_nr"] == "47550027_47550059.01"]),
                             ["0070_P389311-5821624.01", "47550027_0070.01"], name)
            self.assertEqual(sorted(by_nr.index[by_nr["ursprung_element_nr"] == "10000005_10000006.01"]),
                             ["0071_10000006.01", "10000005_0071.01"], name)
            self.assertFalse(by_nr.index.str.contains("0072|0073").any(), name)

    def test_part_of_ren_edge_gets_the_route_only_where_it_lies(self):
        _, conflicts, networks = self.run_import()
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            # 10000001_10000002.01 is split at 40 m: Route A (40-100) only on the second part, Route Z (0-40) only on the first
            self.assertEqual(by_nr.loc["0054_10000002.01", "routen_fernradweg"], "Route A")
            self.assertEqual(by_nr.loc["10000001_0054.01", "routen_fernradweg"], "Route Z")
            self.assertIn("Teil 40–100 m der Kante", by_nr.loc["0054_10000002.01", "aenderung"])
            self.assertTrue(pd.isna(by_nr.loc["10000005_10000006.01", "routen_fernradweg"]))

    def test_part_of_a_drawn_edge(self):
        _, conflicts, networks = self.run_import()
        for name, network in networks.items():
            drawn = network[network["quelle"] == "neu_gezeichnet"]
            self.assertEqual(len(drawn), 2, name)  # the drawn edge is split at its node 0057
            routes = {nr: row for nr, row in zip(drawn["element_nr"], drawn["routen_fernradweg"])}
            carrying = [nr for nr, route in routes.items() if isinstance(route, str) and "Route K" in route]
            self.assertEqual(len(carrying), 1, name)
            second = drawn[drawn["element_nr"] == carrying[0]].iloc[0]
            self.assertAlmostEqual(second.geometry.geoms[0].coords[0][0] - X0, 50.0, delta=0.1)

    def test_part_names_its_whole_edge_for_the_relaying(self):
        _, conflicts, networks = self.run_import()
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            # Route B lay automatically on 10000003_10000004.01; the part names the edge: both parts keep the route
            for nr in ("10000003_0055.01", "0055_10000004.01"):
                self.assertIn("Route B", by_nr.loc[nr, "routen_fernradweg"].split("; "), name)
                self.assertNotIn("Radfernweg Route B entfernt", str(by_nr.loc[nr, "aenderung"]), name)
            # Route Z moved to another edge: the edge that the entry names in no way loses it
            for nr in ("10000003_0055.01", "0055_10000004.01"):
                self.assertNotIn("Route Z", by_nr.loc[nr, "routen_fernradweg"].split("; "), name)
                self.assertIn("Radfernweg Route Z entfernt", by_nr.loc[nr, "aenderung"], name)

    def test_conflicts_of_parts(self):
        stats, conflicts, networks = self.run_import()
        reasons = {c["eintrag_id"]: c["grund"] for c in conflicts if str(c["eintrag_id"]).startswith("z")}
        self.assertIn("Bereich 500–600 m ist leer", reasons["zF"])
        self.assertIn("Kante detailnetz:99999999_99999998.01 nicht im Netz", reasons["zG"])
        self.assertIn("bei 150 m liegt kein Knoten", reasons["zH"])
        self.assertIn("keine Teilkante liegt ganz zwischen 0 und 50 m", reasons["zI"])
        self.assertIn("Kante ren:99999999_99999999.01 nicht im Netz", reasons["zJ"])
        self.assertIn("keine Teilkante liegt ganz zwischen 0 und 10 m", reasons["zL"])
        for key in ("zA", "zC", "zD", "zE", "zB", "zZ", "zK"):
            self.assertNotIn(key, reasons)
        for network in networks.values():
            routes = "; ".join(network["routen_fernradweg"].dropna())
            for name in "FGHIJL":
                self.assertNotIn(f"Route {name}", routes)
            self.assertNotIn("Route F", "; ".join(network["aenderung"].dropna()))

    def test_without_part_keys_nothing_changes(self):
        """A whole key still gives the route to the REN+ row with that element_nr (existing behaviour)."""
        entries = [entry for entry in part_entries() if not entry["id"].startswith("z")]
        entries.append(assignment("zW", "route-a@0-100", "Route A", "zugeordnet", ["detailnetz:47550027_47550059.01"]))
        _, conflicts, networks = self.run_import(entries)
        by_nr = networks["ren_netz.gpkg"].set_index("element_nr")
        self.assertEqual(by_nr.loc["47550027_47550059.01", "routen_fernradweg"], "Route A")
        self.assertNotIn("P389311-5821624_47550059.01", by_nr.index)


def t_junction_network():
    """Source REN+ network with T-junctions: a through edge that is not split where another REN+ edge ends on it."""
    rows = [
        # element_nr, Geometrie, knoten_ende
        # 57470008 ends 0.5 m beside 57470004_57470005.02 at 23.3 m (as in Berlin): cut without a virtual node
        ("57470004_57470005.02", MultiLineString([line((0, 2000), (100, 2000))]), None),
        ("57470007_57470008.02", MultiLineString([line((23.3, 2060), (23.3, 2000.5))]), None),
        # T-junction at 60 m and a virtual node of the app at 30 m on the same edge; a second end at 31 m lies within 2 m of the
        # virtual node, a third at 99 m within 2 m of the edge end: both cut nothing
        ("20000001_20000002.01", MultiLineString([line((0, 2100), (100, 2100))]), None),
        ("20000003_20000004.01", MultiLineString([line((60, 2160), (60, 2100.8))]), None),
        ("20000005_20000006.01", MultiLineString([line((31, 2160), (31, 2100.5))]), None),
        ("20000007_20000008.01", MultiLineString([line((99, 2160), (99, 2100.5))]), None),
        # an end 3 m beside the edge is no T-junction
        ("30000001_30000002.01", MultiLineString([line((0, 2200), (100, 2200))]), None),
        ("30000003_30000004.01", MultiLineString([line((50, 2260), (50, 2203))]), None),
        # a drawn-in end (knoten_ende set, as in step 1): its node is the one of knoten_ende
        ("40000001_40000002.01", MultiLineString([line((0, 2300), (100, 2300))]), None),
        ("40000003_40000004.01", MultiLineString([line((40, 2360), (40, 2300))]), "P111111-2222222"),
    ]
    return gpd.GeoDataFrame(
        {"lfd_nr": list(range(1, len(rows) + 1)), "element_nr": [r[0] for r in rows], "bearbeitet_2025": ["nein"] * len(rows),
         "laenge_m": [round(r[1].length, 1) for r in rows], "element_nr_berechnet": ["nein"] * len(rows),
         "von_knoten": pd.array([int(r[0].split("_")[0]) for r in rows], dtype="Int64"),
         "bis_knoten": pd.array([int(r[0].split("_")[1].split(".")[0]) for r in rows], dtype="Int64"),
         "knoten_anfang": [None] * len(rows), "knoten_ende": [r[2] for r in rows],
         "bezirksnummer": pd.array([1] * len(rows), dtype="Int64"), "strassenname": [None] * len(rows),
         "radverkehrsnetz": ["Radvorrangnetz"] * len(rows), "strassenklasse": [None] * len(rows),
         "netz_quellen": ["radverkehrsnetz"] * len(rows), "in_detailnetz": ["ja"] * len(rows),
         "hauptverkehrsstrasse": ["nein"] * len(rows), "anteil_2025": [0.0] * len(rows), "verkehrsrichtung": ["B"] * len(rows),
         "quelle": ["radnetz"] * len(rows), "grund_aufnahme": [None] * len(rows),
         "routen_fernradweg": [None] * len(rows), "routen_quelle": [None] * len(rows)},
        geometry=[r[1] for r in rows], crs=imp.CRS)


class TJunctionTest(unittest.TestCase):
    """A REN+ edge that ends on the interior of another one splits it at the existing node (no new node)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        t_junction_network().to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        sections = gpd.GeoDataFrame({"id": ["route-t@0-100", "route-u@0-100"], "radfernweg": ["Route T", "Route U"],
                                     "kanten": ["", ""]},
                                    geometry=[line((0, 500), (100, 500)), line((0, 510), (100, 510))], crs=imp.CRS)
        sections.to_file(self.dir / "radfernweg_abschnitte.gpkg", layer=imp.SECTIONS_LAYER, driver="GPKG")
        part_detailnetz().to_file(self.dir / "detailnetz.gpkg", driver="GPKG")
        build_registry().to_file(self.dir / "registry.gpkg", layer=imp.VIRTUAL_NODES_LAYER, driver="GPKG")
        build_proposals().iloc[0:0].to_file(self.dir / "proposals.gpkg", layer=imp.ren.PROPOSALS_LAYER, driver="GPKG")

    def tearDown(self):
        self.tmp.cleanup()

    def entries(self):
        node = stored("nT", {"kind": "virtual_node", "name": "0070", "name_vorschlag": "0070", "nummer": "0070",
                             "lngLat": lnglat(30, 2100), "traeger": {"art": "ren", "ref": "20000001_20000002.01", "station_m": 30.0}})
        return [node,
                assignment("tA", "route-t@0-100", "Route T", "zugeordnet", ["ren:57470004_57470005.02@0-23"]),
                assignment("tB", "route-u@0-100", "Route U", "zugeordnet", ["ren:57470004_57470005.02@23-100"])]

    def run_import(self, entries=None):
        export = {"gebiet": "test", "exported_at": "x", "entries": self.entries() if entries is None else entries}
        stats, conflicts = imp.run(export, ren_path=self.dir / "ren_netz_auto.gpkg", output_dir=self.dir / "out",
                                   virtual_nodes_path=self.dir / "app-output" / "virtuelle_knoten.gpkg",
                                   new_edges_path=self.dir / "app-output" / "touristische_kanten.gpkg",
                                   detail_path=self.dir / "detailnetz.gpkg", sections_path=self.dir / "radfernweg_abschnitte.gpkg",
                                   registry_path=self.dir / "registry.gpkg", proposals_path=self.dir / "proposals.gpkg")
        networks = {name: gpd.read_file(self.dir / "out" / name, layer="ren_netz") for name in
                    ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg")}
        return stats, conflicts, networks

    @staticmethod
    def stations(row):
        coordinates = list(row.geometry.geoms[0].coords)
        return round(coordinates[0][0] - X0, 1), round(coordinates[-1][0] - X0, 1)

    def test_t_junction_splits_without_a_virtual_node(self):
        _, conflicts, networks = self.run_import([])
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            self.assertTrue(by_nr.index.is_unique, name)
            self.assertNotIn("57470004_57470005.02", by_nr.index, name)
            first, second = by_nr.loc["57470004_57470008.01"], by_nr.loc["57470008_57470005.01"]
            self.assertEqual((first["von_knoten"], first["bis_knoten"]), ("57470004", "57470008"))
            self.assertEqual((second["von_knoten"], second["bis_knoten"]), ("57470008", "57470005"))
            self.assertEqual(first["ursprung_element_nr"], "57470004_57470005.02")
            self.assertEqual(self.stations(first), (0.0, 23.3))
            self.assertEqual(self.stations(second), (23.3, 100.0))
            self.assertIn("am Knoten 57470008, an dem eine andere REN+-Kante endet", first["aenderung"])
            self.assertTrue(pd.isna(first["eintrag_ids"]) or first["eintrag_ids"] == "")
            # the edge that ends there stays whole
            self.assertIn("57470007_57470008.02", by_nr.index)
        self.assertFalse([c for c in conflicts if "57470004" in str(c["element_nr"])])

    def test_t_junction_and_virtual_node_on_one_edge(self):
        stats, conflicts, networks = self.run_import()
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            self.assertNotIn("20000001_20000002.01", by_nr.index, name)
            pieces = by_nr[by_nr["ursprung_element_nr"] == "20000001_20000002.01"]
            self.assertEqual(len(pieces), 3, name)  # the ends at 31 m and 99 m cut nothing
            self.assertEqual([(r["von_knoten"], r["bis_knoten"]) for _, r in pieces.sort_values("lfd_nr").iterrows()],
                             [("20000001", "0070"), ("0070", "20000004"), ("20000004", "20000002")], name)
            self.assertEqual(sorted(self.stations(r) for _, r in pieces.iterrows()), [(0.0, 30.0), (30.0, 60.0), (60.0, 100.0)], name)
            self.assertIn("nT", by_nr.loc["20000001_0070.01", "eintrag_ids"])
            self.assertTrue(pd.isna(by_nr.loc["20000004_20000002.01", "eintrag_ids"]))
        self.assertEqual(stats["geteilte_kanten"], 3)  # 57470004_57470005.02, 20000001_20000002.01 and 40000001_40000002.01
        self.assertEqual(stats["schnitte_an_ren_enden"], 3)

    def test_no_cut_for_an_end_beside_the_edge_and_the_knoten_ende_is_used(self):
        _, _, networks = self.run_import([])
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            self.assertIn("30000001_30000002.01", by_nr.index, name)  # the end 3 m away does not cut
            self.assertNotIn("40000001_40000002.01", by_nr.index, name)
            self.assertIn("40000001_P111111-2222222.01", by_nr.index, name)  # knoten_ende, not bis_knoten
            self.assertIn("P111111-2222222_40000002.01", by_nr.index, name)

    def test_part_assignment_lands_on_the_piece(self):
        _, conflicts, networks = self.run_import()
        self.assertFalse([c for c in conflicts if str(c["eintrag_id"]) in ("tA", "tB")], conflicts)
        for name, network in networks.items():
            by_nr = network.set_index("element_nr")
            self.assertEqual(by_nr.loc["57470004_57470008.01", "routen_fernradweg"], "Route T", name)
            self.assertEqual(by_nr.loc["57470008_57470005.01", "routen_fernradweg"], "Route U", name)
            self.assertIn("Teil 0–23 m der Kante", by_nr.loc["57470004_57470008.01", "aenderung"])
            self.assertEqual(by_nr.loc["57470004_57470008.01", "eintrag_ids"], "tA")

    def test_part_of_an_edge_without_a_cut_is_still_a_conflict(self):
        entries = [assignment("tC", "route-t@0-100", "Route T", "zugeordnet", ["ren:30000001_30000002.01@0-50"])]
        _, conflicts, networks = self.run_import(entries)
        reasons = {c["eintrag_id"]: c["grund"] for c in conflicts}
        self.assertIn("keine Teilkante liegt ganz zwischen 0 und 50 m", reasons["tC"])


CENTER_NODE = "20000002"


def node_network():
    """Four edges at one node (20000002), a fifth one far away."""
    rows = [
        ("20000001_20000002.01", MultiLineString([line((0, 3000), (100, 3000))])),
        ("20000002_20000003.01", MultiLineString([line((100, 3000), (200, 3000))])),
        ("20000004_20000002.01", MultiLineString([line((100, 2900), (100, 3000))])),
        ("20000002_20000005.01", MultiLineString([line((100, 3000), (100, 3100))])),
        ("20000009_20000010.01", MultiLineString([line((500, 3000), (600, 3000))])),
    ]
    return gpd.GeoDataFrame(
        {"lfd_nr": list(range(1, len(rows) + 1)), "element_nr": [r[0] for r in rows], "bearbeitet_2025": ["nein"] * len(rows),
         "laenge_m": [round(r[1].length, 1) for r in rows], "element_nr_berechnet": ["nein"] * len(rows),
         "von_knoten": pd.array([int(r[0].split("_")[0]) for r in rows], dtype="Int64"),
         "bis_knoten": pd.array([int(r[0].split("_")[1].split(".")[0]) for r in rows], dtype="Int64"),
         "knoten_anfang": [None] * len(rows), "knoten_ende": [None] * len(rows),
         "bezirksnummer": pd.array([1] * len(rows), dtype="Int64"), "strassenname": [None] * len(rows),
         "radverkehrsnetz": ["Radvorrangnetz"] * len(rows), "strassenklasse": [None] * len(rows),
         "netz_quellen": ["radverkehrsnetz"] * len(rows), "in_detailnetz": ["ja"] * len(rows),
         "hauptverkehrsstrasse": ["nein"] * len(rows), "anteil_2025": [0.0] * len(rows), "verkehrsrichtung": ["B"] * len(rows),
         "quelle": ["radnetz"] * len(rows), "grund_aufnahme": [None] * len(rows),
         "routen_fernradweg": [None] * len(rows), "routen_quelle": [None] * len(rows)},
        geometry=[r[1] for r in rows], crs=imp.CRS)


class NodeNetworkTestCase(unittest.TestCase):
    """Fixture: four edges meeting at one node (CENTER_NODE) and one edge elsewhere, run through step 3 (run_import)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        node_network().to_file(self.dir / "ren_netz_auto.gpkg", layer="ren_netz", driver="GPKG")
        sections = gpd.GeoDataFrame({"id": ["route-t@0-100"], "radfernweg": ["Route T"], "kanten": [""]},
                                    geometry=[line((0, 500), (100, 500))], crs=imp.CRS)
        sections.to_file(self.dir / "radfernweg_abschnitte.gpkg", layer=imp.SECTIONS_LAYER, driver="GPKG")
        part_detailnetz().to_file(self.dir / "detailnetz.gpkg", driver="GPKG")
        build_registry().to_file(self.dir / "registry.gpkg", layer=imp.VIRTUAL_NODES_LAYER, driver="GPKG")
        build_proposals().iloc[0:0].to_file(self.dir / "proposals.gpkg", layer=imp.ren.PROPOSALS_LAYER, driver="GPKG")
        self.official = gpd.GeoDataFrame({imp.ren.NODE_ID_COLUMN: [CENTER_NODE]}, geometry=[Point(X0 + 100, Y0 + 3000)], crs=imp.CRS)

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, entries):
        export = {"gebiet": "test", "exported_at": "x", "entries": entries}
        stats, conflicts = imp.run(export, ren_path=self.dir / "ren_netz_auto.gpkg", output_dir=self.dir / "out",
                                   virtual_nodes_path=self.dir / "app-output" / "virtuelle_knoten.gpkg",
                                   new_edges_path=self.dir / "app-output" / "touristische_kanten.gpkg",
                                   detail_path=self.dir / "detailnetz.gpkg", sections_path=self.dir / "radfernweg_abschnitte.gpkg",
                                   registry_path=self.dir / "registry.gpkg", proposals_path=self.dir / "proposals.gpkg",
                                   official_nodes=self.official)
        networks = {name: gpd.read_file(self.dir / "out" / name, layer="ren_netz").set_index("element_nr") for name in
                    ("ren_netz.gpkg", "ren_netz_korrigiert.gpkg")}
        return stats, conflicts, networks


class SeparateLevelsTest(NodeNetworkTestCase):
    """„Kanten trennen“ (bridge_check with `getrennt`): the edges below get a virtual node of their own where they end."""

    LOWER = "0098"
    BELOW = ["ren:20000004_20000002.01", "ren:20000002_20000005.01"]
    ABOVE = ["ren:20000001_20000002.01", "ren:20000002_20000003.01"]

    def separation(self, node="k:" + CENTER_NODE, unten=None, **fields):
        unten = self.BELOW if unten is None else unten
        data = {"kind": "bridge_check", "knoten": node, "ergebnis": "getrennt", "unten": unten,
                "unten_knoten": "v:lower", "kanten": sorted({*self.ABOVE, *self.BELOW, *unten}), **fields}
        return stored(f"test:bauwerk:bw-{node.removeprefix('k:')}", data)

    def lower_node(self, **fields):
        """The virtual node of the lower level, stored 2 m beside the place it belongs to."""
        return stored("lower", {"kind": "virtual_node", "name": self.LOWER, "nummer": self.LOWER, "herkunft": "trennung", "lngLat": lnglat(102, 3000),
                                "traeger": {"art": "ren", "ref": "20000004_20000002.01", "station_m": 100}, **fields})

    def run_import(self, entries):
        """With the lower node, unless the entries hold a node of their own."""
        has_node = any(entry["data"]["kind"] == "virtual_node" for entry in entries)
        return super().run_import(entries if has_node else [*entries, self.lower_node()])

    def node_rows(self):
        nodes = gpd.read_file(self.dir / "app-output" / "virtuelle_knoten.gpkg")
        return nodes[nodes["herkunft"] == "trennung"]

    @staticmethod
    def ends(network, element_nr):
        """The nodes the edge really ends at."""
        row = network.loc[element_nr]
        return tuple(row[actual] if isinstance(row[actual], str) else str(row[named]) for actual, named in (("knoten_anfang", "von_knoten"), ("knoten_ende", "bis_knoten")))

    def level_conflicts(self, conflicts):
        return [c["grund"] for c in conflicts if c["art"] == "bridge_check"]

    def test_edges_below_get_their_own_node_at_the_same_place(self):
        _, _, before = self.run_import([])
        stats, conflicts, networks = self.run_import([self.separation()])
        self.assertEqual(self.level_conflicts(conflicts), [])
        self.assertEqual((stats["ebenen_getrennt"], stats["ebenen_kantenenden"]), (1, 2))
        for name, network in networks.items():
            self.assertEqual(self.ends(network, "20000004_20000002.01"), ("20000004", self.LOWER), name)
            self.assertEqual(self.ends(network, "20000002_20000005.01"), (self.LOWER, "20000005"), name)
            self.assertEqual(self.ends(network, "20000001_20000002.01"), ("20000001", CENTER_NODE), name)
            self.assertEqual(self.ends(network, "20000002_20000003.01"), (CENTER_NODE, "20000003"), name)
            self.assertEqual(network.loc["20000004_20000002.01", "bis_knoten"], CENTER_NODE)  # the node of its number
            self.assertIn("getrennt", network.loc["20000004_20000002.01", "aenderung"])
            self.assertIn("bauwerk", network.loc["20000004_20000002.01", "eintrag_ids"])
            self.assertTrue(network.geometry.geom_equals_exact(before[name].loc[network.index].geometry, 1e-9).all(), name)

    def test_the_lower_node_is_a_normal_virtual_node(self):
        _, conflicts, networks = self.run_import([self.separation()])
        row = self.node_rows().iloc[0]
        self.assertEqual((row["Knotenpunkt-ID"], row["status"]), (self.LOWER, "aktiv"))
        self.assertLess(row.geometry.distance(self.official.geometry.iloc[0]), 1e-6)  # where the node above lies
        self.assertEqual([c for c in conflicts if c["eintrag_id"] == "lower"], [])
        self.assertFalse(networks["ren_netz.gpkg"]["ursprung_element_nr"].notna().any())  # it cuts no edge

    def test_without_its_node_nothing_is_separated(self):
        _, reference_conflicts, _ = self.run_import([])
        self.assertTrue(self.node_rows().empty)  # no edge ends at it
        for entries in ([self.separation(unten_knoten=None)], [self.separation(), self.lower_node(geloescht=True)]):
            stats, conflicts, networks = self.run_import(entries)
            self.assertIn("keinen eigenen Knoten", " ".join(self.level_conflicts(conflicts)))
            self.assertEqual(stats["ebenen_nicht_getrennt"], 1)
            self.assertFalse(any(self.LOWER in self.ends(network, nr) for network in networks.values() for nr in network.index))

    def test_a_node_moved_by_hand_takes_its_lower_node_along(self):
        entries = [self.separation()]
        for i, (nr, a, b, end) in enumerate([("20000001_20000002.01", (0, 3000), (100, 3000), 1),
                                             ("20000002_20000003.01", (100, 3000), (200, 3000), 0),
                                             ("20000004_20000002.01", (100, 2900), (100, 3000), 1),
                                             ("20000002_20000005.01", (100, 3000), (100, 3100), 0)]):
            now = [a, b]
            now[end] = (100, 3010)
            before, after = coords(a, b), coords(*now)
            entries.append(stored(f"c{i}", correction(nr, nr, before, after, {}, [
                change("verschoben", index=end, von=before[end], nach=after[end], knoten=True)])))
        _, conflicts, networks = self.run_import(entries)
        point = self.node_rows().geometry.iloc[0]
        self.assertLess(point.distance(Point(X0 + 100, Y0 + 3010)), 0.1)
        for element_nr in [key.removeprefix("ren:") for key in self.BELOW]:
            self.assertLess(networks["ren_netz_korrigiert.gpkg"].geometry[element_nr].boundary.distance(point), 0.1)
        self.assertEqual({c["ref"] for c in conflicts if c["art"] == "knoten_von_hand"}, {CENTER_NODE, self.LOWER})
        self.assertEqual([c for c in conflicts if c["art"] == "virtual_node"], [])

    def test_the_lower_node_does_not_cut_a_detailnetz_edge(self):
        detail = gpd.read_file(self.dir / "detailnetz.gpkg")
        row = detail.iloc[:1].copy()
        row["element_nr"], row["beginnt_bei_vp"], row["endet_bei_vp"] = "20000006_20000007.01", "20000006", "20000007"
        row = row.set_geometry([MultiLineString([line((50, 2950), (150, 3050))])], crs=imp.CRS)
        pd.concat([detail, row], ignore_index=True).to_file(self.dir / "detailnetz.gpkg", driver="GPKG")
        ref = "20000006_20000007.01"
        host = {"art": "detailnetz", "ref": ref, "station_m": 70.6}
        entry = assignment("a1", "route-t@0-100", "Route T", "zugeordnet", [f"detailnetz:{ref}@0-71", f"detailnetz:{ref}@71-141"])
        _, conflicts, networks = self.run_import([entry, self.separation(unten=[f"detailnetz:{ref}"]), self.lower_node(traeger=host)])
        self.assertEqual(self.level_conflicts(conflicts), [])
        taken = networks["ren_netz.gpkg"].query("quelle == 'detailnetz_manuell'")
        self.assertEqual(sorted(taken.index), ["20000002_20000007.01", "20000006_20000002.01"])
        self.assertTrue(all(self.LOWER in self.ends(taken, nr) for nr in taken.index))

    def test_an_edge_drawn_to_the_lower_node_counts_below(self):
        drawn = stored("drawn", {"kind": "new_edge", "von": "v:lower", "bis": "k:20000003", "quelle": "gezeichnet",
                                 "coordinates": [lnglat(100, 3000), lnglat(150, 3050), lnglat(200, 3000)]})
        stats, conflicts, networks = self.run_import([self.separation(unten=self.BELOW[:1], kanten=self.BELOW + self.ABOVE), drawn, self.lower_node()])
        self.assertEqual((self.level_conflicts(conflicts), stats["ebenen_kantenenden"]), ([], 2))
        self.assertEqual(self.ends(networks["ren_netz.gpkg"], f"{self.LOWER}_20000003.01"), (self.LOWER, "20000003"))

    def test_ends_beside_the_node_snap_onto_it_on_both_levels(self):
        official = self.official.geometry.iloc[0]
        self.official = self.official.set_geometry([Point(official.x + 0.5, official.y)], crs=imp.CRS)
        _, _, networks = self.run_import([self.separation()])
        for element_nr in [key.removeprefix("ren:") for key in self.ABOVE + self.BELOW]:
            line_now = networks["ren_netz_korrigiert.gpkg"].geometry[element_nr]
            self.assertLess(line_now.boundary.distance(self.official.geometry.iloc[0]), 1e-6, element_nr)

    def test_without_effect(self):
        """`ok` of the earlier check, a withdrawn separation and one at a node of the app that was deleted."""
        _, reference_conflicts, reference = self.run_import([])
        for entry in (self.separation(ergebnis="ok", unten=[], bauwerk={"name": "Teststeg", "art": "BR"}),
                      self.separation(geloescht=True), self.separation(node="v:gone")):
            _, conflicts, networks = self.run_import([entry])
            self.assertEqual(conflicts, reference_conflicts)
            for name, network in networks.items():
                pd.testing.assert_frame_equal(pd.DataFrame(network.drop(columns="geometry")),
                                              pd.DataFrame(reference[name].drop(columns="geometry")))

    def test_conflicts(self):
        def run(entry):
            stats, conflicts, networks = self.run_import([entry])
            network = networks["ren_netz.gpkg"]
            lower = {nr for nr in network.index if self.LOWER in self.ends(network, nr)}
            return " | ".join(self.level_conflicts(conflicts)), lower

        text, lower = run(self.separation(node="k:99999999"))
        self.assertIn("gibt es nicht mehr", text)
        self.assertEqual(lower, set())
        # One edge alone on a level would be a dead end
        for unten in (self.BELOW[:1], self.BELOW + self.ABOVE[:1]):
            text, lower = run(self.separation(unten=unten))
            self.assertIn("nicht getrennt", text)
            self.assertEqual(lower, set())
        # An edge that does not end there, and one that came later: both reported, the rest is separated
        text, lower = run(self.separation(unten=self.BELOW + ["ren:20000009_20000010.01"]))
        self.assertIn("endet nicht mehr", text)
        self.assertEqual(lower, {key.removeprefix("ren:") for key in self.BELOW})
        # A second entry for the node: the newest counts, both levels never share one node
        old = {**self.separation(unten=self.ABOVE), "id": "test:bauwerk:bw-old", "updated_at": "2026-01-01T00:00:00Z"}
        new = {**self.separation(), "updated_at": "2026-02-01T00:00:00Z"}
        stats, conflicts, networks = self.run_import([old, new])
        self.assertEqual(stats["ebenen_getrennt"], 1)
        self.assertEqual([c["eintrag_id"] for c in conflicts if c["art"] == "bridge_check"], ["test:bauwerk:bw-old"])
        self.assertEqual({nr for nr in networks["ren_netz.gpkg"].index if self.LOWER in self.ends(networks["ren_netz.gpkg"], nr)},
                         {key.removeprefix("ren:") for key in self.BELOW})
        text, lower = run(self.separation(kanten=self.BELOW + self.ABOVE[:1]))
        self.assertIn("20000002_20000003.01; zählt als oben", text)
        self.assertEqual(lower, {key.removeprefix("ren:") for key in self.BELOW})


class DrawnEdgeClassTest(NodeNetworkTestCase):
    def test_a_drawn_edge_carries_the_values_set_in_the_app(self):
        def drawn(entry_id, y, **fields):
            return stored(entry_id, {"kind": "new_edge", "von": "k:20000001", "bis": "k:20000003", "quelle": "gezeichnet",
                                     "coordinates": [lnglat(0, 3000), lnglat(100, y), lnglat(200, 3000)], **fields})
        _, _, networks = self.run_import([drawn("a", 3050, radverkehrsnetz="Radvorrangnetz", hauptverkehrsstrasse="ja"), drawn("b", 3070)])
        for name, network in networks.items():
            rows = network[network["quelle"] == "neu_gezeichnet"].set_index("eintrag_ids")
            columns = ["radverkehrsnetz", "radverkehrsnetz_original", "radverkehrsnetz_korrigiert"]
            self.assertEqual(list(rows.loc["a", columns]), ["Radvorrangnetz", imp.ren.RVN_KEIN, "ja"], name)
            self.assertIn("Netzklasse: Radvorrangnetz", rows.loc["a", "aenderung"])
            self.assertIn("Hauptverkehrsstraße: ja", rows.loc["a", "aenderung"])
            main_road = ["hauptverkehrsstrasse", "hauptverkehrsstrasse_original", "hauptverkehrsstrasse_korrigiert"]
            self.assertEqual(list(rows.loc["a", main_road]), ["ja", "nein", "ja"], name)
            self.assertEqual(list(rows.loc["b", main_road]), ["nein", "nein", "nein"], name)
            self.assertEqual(list(rows.loc["b", columns]), [imp.ren.RVN_KEIN, imp.ren.RVN_KEIN, "nein"], name)


def dead_end_check(node, result="sackgasse", **fields):
    data = {"kind": "dead_end_check", "knoten": node, "kante": "ren:20000009_20000010.01",
            "neben": "ren:20000001_20000002.01", "ergebnis": result, **fields}
    return stored(f"test:sackgasse:se-{node.removeprefix('k:')}", data)


class DeadEndTest(NodeNetworkTestCase):
    """Dead ends: an edge end at a node where no other edge ends gets `sackgasse = ja` with its sources."""

    def setUp(self):
        super().setUp()
        # In the Detailnetz 20000009 is a dead end, 20000010 is not (a second Detailnetz edge ends there)
        detail = gpd.GeoDataFrame(
            {"element_nr": ["20000009_20000010.01", "20000010_20000011.01"], "beginnt_bei_vp": ["20000009", "20000010"],
             "endet_bei_vp": ["20000010", "20000011"], "strassenname": ["A", "B"], "verkehrsebene": [0, 0],
             "okstra_id": ["x", "y"], "verkehrsrichtung": ["B", "B"], "strassenklasse1": ["V", "V"],
             "strassenklasse2": ["STRA", "STRA"]},
            geometry=[MultiLineString([line((500, 3000), (600, 3000))]), MultiLineString([line((600, 3000), (700, 3000))])],
            crs=imp.CRS)
        (self.dir / "detailnetz.gpkg").unlink()
        detail.to_file(self.dir / "detailnetz.gpkg", driver="GPKG")
        self.official = gpd.GeoDataFrame(
            {imp.ren.NODE_ID_COLUMN: [CENTER_NODE, "20000009", "20000010"]},
            geometry=[Point(X0 + 100, Y0 + 3000), Point(X0 + 500, Y0 + 3000), Point(X0 + 600, Y0 + 3000)], crs=imp.CRS)

    def test_sources_of_a_dead_end(self):
        stats, _, networks = self.run_import([dead_end_check("k:20000010", kommentar="Wendehammer")])
        for name, network in networks.items():
            # 20000009: dead end in the Detailnetz; 20000010: confirmed in the app
            self.assertEqual(network.loc["20000009_20000010.01", "sackgasse"], "ja", name)
            self.assertEqual(network.loc["20000009_20000010.01", "sackgasse_quelle"], "pruefung; detailnetz", name)
            self.assertIn("Ende am Knoten 20000010 als Sackgasse bestätigt (Prüfung in der App: Wendehammer)",
                          network.loc["20000009_20000010.01", "aenderung"], name)
            # Ends of the network that nobody confirmed and the Detailnetz does not know stay unmarked
            self.assertTrue(pd.isna(network.loc["20000001_20000002.01", "sackgasse"]), name)
        self.assertEqual((stats["sackgasse_kanten"], stats["sackgasse_pruefung"], stats["sackgasse_detailnetz"]), (1, 1, 1))

    def test_a_confirmed_node_that_is_no_dead_end_changes_nothing(self):
        stats, _, networks = self.run_import([dead_end_check("k:" + CENTER_NODE)])
        network = networks["ren_netz.gpkg"]
        self.assertTrue(pd.isna(network.loc["20000001_20000002.01", "sackgasse_quelle"]))
        self.assertEqual(stats["sackgasse_bestaetigt_ohne_sackgasse"], 1)

    def test_a_deleted_check_does_not_count(self):
        _, _, networks = self.run_import([dead_end_check("k:20000010", geloescht=True)])
        self.assertEqual(networks["ren_netz.gpkg"].loc["20000009_20000010.01", "sackgasse_quelle"], "detailnetz")



class AttributeOnlyCorrectionTest(NodeNetworkTestCase):
    """A correction that changes only attributes survives a new input file with another line."""

    def test_an_exclusion_stays_when_the_line_has_other_points(self):
        # Stored on an older input file: one more point than the line has now
        original = [lnglat(500, 3000), lnglat(500.01, 3000), lnglat(600, 3000)]
        data = {"kind": "edge_correction",
                "kante": {"art": "ren", "ref": "20000009_20000010.01", "element_nr": "20000009_20000010.01"},
                "original_coordinates": original, "coordinates": original,
                "original_attribute": {"verkehrsrichtung": "B"}, "attribute": {"ausgeschlossen": True},
                "aenderungen": [{"art": "ausgeschlossen", "von_wert": False, "nach_wert": True,
                                 "beschreibung": "Kante ausgeschlossen", "vorgang_id": "v1", "von_nutzer": "test",
                                 "am": "2026-12-01T13:37:01Z"}]}
        _, conflicts, networks = self.run_import([stored("test:korrektur:x", data)])
        self.assertEqual([c for c in conflicts if c["art"] == "edge_correction"], [])
        for name, network in networks.items():
            self.assertEqual(network.loc["20000009_20000010.01", "ausgeschlossen"], "ja", name)
            self.assertEqual(len(network.loc["20000009_20000010.01", "geometry"].geoms[0].coords), 2, name)

    def exclusion(self, original, changes=()):
        data = {"kind": "edge_correction",
                "kante": {"art": "ren", "ref": "20000009_20000010.01", "element_nr": "20000009_20000010.01"},
                "original_coordinates": original, "coordinates": original,
                "original_attribute": {"verkehrsrichtung": "B"}, "attribute": {"ausgeschlossen": True},
                "aenderungen": [*changes, {"art": "ausgeschlossen", "von_wert": False, "nach_wert": True,
                                           "beschreibung": "Kante ausgeschlossen", "vorgang_id": "v1",
                                           "von_nutzer": "test", "am": "2026-12-01T13:37:01Z"}]}
        return stored("test:korrektur:x", data)

    def test_not_on_a_line_whose_end_moved_far(self):
        _, conflicts, networks = self.run_import([self.exclusion([lnglat(500, 3000), lnglat(620, 3000)])])
        reasons = [c["grund"] for c in conflicts if c["art"] == "edge_correction"]
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("weiter weg", reasons[0])
        self.assertEqual(networks["ren_netz.gpkg"].loc["20000009_20000010.01", "ausgeschlossen"], "nein")

    def test_not_when_the_log_moved_a_point_and_back(self):
        a, b, moved = lnglat(500, 3000), lnglat(600, 3000), lnglat(500, 3010)
        rows = [{"art": "verschoben", "index": 0, "von": a, "nach": moved, "vorgang_id": "v0", "von_nutzer": "test",
                 "am": "2026-12-01T13:00:00Z", "beschreibung": "x"},
                {"art": "verschoben", "index": 0, "von": moved, "nach": a, "vorgang_id": "v0", "von_nutzer": "test",
                 "am": "2026-12-01T13:01:00Z", "beschreibung": "x"}]
        self.assertFalse(imp.is_attribute_only(self.exclusion([a, lnglat(500.01, 3000), b], rows)["data"]))



class EndsFromStepOneTest(unittest.TestCase):
    """Zehlendorf, node 0396 (proposal P382051-5813293): step 1 handed the edge over once with its end on the proposal
    point plus a 0.3 m hook point, once without them. A correction made on one run did not fit the next (other number
    of points), so it fell out as a conflict on every second run. A correction stays valid when the lines differ only
    at their ends, and the corrected line takes the ends of the input."""

    # The edge as step 1 hands it over: with the end on the node and the hook point, or without both
    WITH_HOOK = ((0, 0), (0.3, -0.2), (40, 10), (80, 10), (120, 30))
    WITHOUT_HOOK = WITH_HOOK[1:]

    def run_on(self, input_points, original_points, removed_index):
        network = gpd.GeoDataFrame({"element_nr": ["P1_2.01"]},
                                   geometry=[MultiLineString([line(*input_points)])], crs=imp.CRS)
        original = coords(*original_points)
        current = original[:removed_index] + original[removed_index + 1:]
        data = correction("P1_2.01", "P1_2.01", original, current, {},
                          [change("entfernt", index=removed_index, von=original[removed_index],
                                  beschreibung="Stützpunkt entfernt")])
        return imp.apply_corrections(network, [stored("c", data)])

    def test_made_with_the_hook_applied_without_it(self):
        corrected, conflicts, stats, _ = self.run_on(self.WITHOUT_HOOK, self.WITH_HOOK, removed_index=1)
        self.assertEqual((conflicts, stats["angewendet"], stats["enden_neu"]), ([], 1, 1))
        result = list(corrected.geometry.iloc[0].geoms[0].coords)
        # the start is where the input has it now; the middle is the corrected one
        self.assertAlmostEqual(result[0][0], X0 + 0.3, places=6)
        self.assertEqual(len(result), 4)

    def test_made_without_the_hook_applied_with_it(self):
        corrected, conflicts, stats, _ = self.run_on(self.WITH_HOOK, self.WITHOUT_HOOK, removed_index=1)
        self.assertEqual((conflicts, stats["angewendet"]), ([], 1))
        result = list(corrected.geometry.iloc[0].geoms[0].coords)
        self.assertEqual(result[0], (X0, Y0))
        self.assertNotIn((X0 + 40, Y0 + 10), [(round(x, 3), round(y, 3)) for x, y in result])

    def test_a_change_in_the_middle_is_still_a_conflict(self):
        moved_middle = ((0, 0), (0.3, -0.2), (40, 14), (80, 10), (120, 30))
        _, conflicts, stats, _ = self.run_on(moved_middle, self.WITH_HOOK, removed_index=1)
        self.assertEqual((len(conflicts), stats["angewendet"]), (1, 0))

    def test_an_end_moved_by_hand_stays(self):
        network = gpd.GeoDataFrame({"element_nr": ["P1_2.01"]},
                                   geometry=[MultiLineString([line(*self.WITHOUT_HOOK)])], crs=imp.CRS)
        original = coords(*self.WITH_HOOK)
        moved = lnglat(-2, 1)
        current = [moved] + original[1:]
        data = correction("P1_2.01", "P1_2.01", original, current, {},
                          [change("verschoben", index=0, von=original[0], nach=moved,
                                  beschreibung="Knoten verschoben")])
        corrected, conflicts, _, _ = imp.apply_corrections(network, [stored("c", data)])
        self.assertEqual(conflicts, [])
        start = corrected.geometry.iloc[0].geoms[0].coords[0]
        self.assertAlmostEqual(start[0], X0 - 2, places=1)



class KeptEndsTest(unittest.TestCase):
    """A dead end connected by hand (an end laid onto the edge beside it) stays connected when the rest of the
    correction no longer fits a new input (Neukölln, 51440032_51440031.01: step 1 handed it over with 10 instead of 9
    points, the correction fell out and the dead end 51440032 was back). The conflict stays: a person looks."""

    POINTS = ((0, 0), (40, 10), (80, 10), (120, 30))

    def run_on(self, input_points):
        network = gpd.GeoDataFrame({"element_nr": ["A_B.01"]},
                                   geometry=[MultiLineString([line(*input_points)])], crs=imp.CRS)
        original = coords(*self.POINTS)
        moved = lnglat(-2.5, 1)
        data = correction("A_B.01", "A_B.01", original, [moved] + original[1:], {},
                          [change("verschoben", index=0, von=original[0], nach=moved,
                                  beschreibung="Knoten verschoben")])
        return imp.apply_corrections(network, [stored("c", data)])

    def test_moved_end_holds_when_the_middle_changed(self):
        changed = ((0, 0), (40, 14), (60, 12), (80, 10), (120, 30))
        corrected, conflicts, stats, _ = self.run_on(changed)
        self.assertEqual((len(conflicts), stats["angewendet"], stats["nur_enden"]), (1, 0, 1))
        self.assertIn("Anschluss bleibt", conflicts[0]["grund"])
        result = list(corrected.geometry.iloc[0].geoms[0].coords)
        self.assertEqual(len(result), 5)  # the line of the input ...
        self.assertAlmostEqual(result[0][0], X0 - 2.5, places=1)  # ... with the end where the person put it
        self.assertAlmostEqual(result[1][1], Y0 + 14, places=3)
        self.assertEqual(corrected["lage_korrigiert"].iloc[0], "ja")

    def test_nothing_kept_without_a_moved_end(self):
        network = gpd.GeoDataFrame({"element_nr": ["A_B.01"]},
                                   geometry=[MultiLineString([line((0, 0), (40, 14), (120, 30))])], crs=imp.CRS)
        original = coords(*self.POINTS)
        middle = lnglat(40, 12)
        data = correction("A_B.01", "A_B.01", original, [original[0], middle] + original[2:], {},
                          [change("verschoben", index=1, von=original[1], nach=middle, beschreibung="verschoben")])
        corrected, conflicts, stats, _ = imp.apply_corrections(network, [stored("c", data)])
        self.assertEqual((len(conflicts), stats["nur_enden"]), (1, 0))
        self.assertEqual(len(corrected.geometry.iloc[0].geoms[0].coords), 3)


class MissingEdgeCorrectionTest(unittest.TestCase):
    """A correction whose edge step 1 no longer has: obsolete when a person merged that edge away in the app (Parallele
    Kanten, zusammenlegen), skipped when retired in the app (`verworfen`), a conflict otherwise."""

    def network(self):
        return gpd.GeoDataFrame({"element_nr": ["P1_2.01"]}, geometry=[MultiLineString([line((0, 0), (100, 0))])],
                                crs=imp.CRS)

    def excluded(self, ref, **extra):
        points = coords((0, 1), (100, 1))
        return {**correction(ref, ref, points, points, {"ausgeschlossen": True},
                             [change("ausgeschlossen", von_wert=False, nach_wert=True)]), **extra}

    def merge(self, behalten=None):
        return stored("pk", {"kind": "parallel_check", "kanten": ["ren:P1_2.01", "ren:P1_9.01"],
                             "ergebnis": "zusammenlegen", **({"behalten": behalten} if behalten else {})})

    def test_merged_away_edge_is_no_conflict(self):
        for behalten in (None, "ren:P1_2.01"):
            with self.assertLogs(level="INFO") as logs:
                _, conflicts, stats, _ = imp.apply_corrections(
                    self.network(), [stored("c", self.excluded("P1_9.01")), self.merge(behalten)])
            self.assertEqual((conflicts, stats["zusammengelegt"], stats["angewendet"]), ([], 1, 0))
            self.assertTrue(any("merged away in the app" in line for line in logs.output))

    def test_the_kept_edge_missing_is_still_a_conflict(self):
        _, conflicts, _, _ = imp.apply_corrections(
            self.network(), [stored("c", self.excluded("P1_9.01")), self.merge("ren:P1_9.01")])
        self.assertEqual(len(conflicts), 1)

    def test_missing_edge_without_a_merge_is_a_conflict(self):
        _, conflicts, _, _ = imp.apply_corrections(self.network(), [stored("c", self.excluded("P1_9.01"))])
        self.assertEqual(len(conflicts), 1)

    def test_a_retired_correction_is_skipped(self):
        for ref in ("P1_9.01", "P1_2.01"):
            corrected, conflicts, stats, _ = imp.apply_corrections(
                self.network(), [stored("c", self.excluded(ref, verworfen=True, verworfen_am="2026-12-10T10:00:00Z"))])
            self.assertEqual((conflicts, stats["edge_correction"], stats["angewendet"]), ([], 0, 0))
            self.assertNotEqual(corrected["ausgeschlossen"].iloc[0], "ja")


if __name__ == "__main__":
    unittest.main()
