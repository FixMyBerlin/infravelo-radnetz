#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test für start_aggregation.py, Schema tilda und Netzattribute (synthetische Kanten; nur der Ausgabetest schreibt
in ein temporäres Verzeichnis).

    .venv/bin/python processing/test_start_aggregation.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pyogrio
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent))
import start_aggregation as agg  # noqa: E402
from helpers.datensatz_c import read_datensatz_c  # noqa: E402


def segments(rows):
    """Teilsegmente einer Kante (element_nr 1, ri 0) hintereinander auf der x-Achse, je Zeile (Länge, Attribute)."""
    x = 0.0
    records, geoms = [], []
    for length, attrs in rows:
        records.append({"element_nr": "1", "ri": 0, **attrs})
        geoms.append(LineString([(x, 0), (x + length, 0)]))
        x += length
    return gpd.GeoDataFrame(records, geometry=geoms, crs=25833)


def aggregate(rows):
    """Aggregiert die Segmente wie process() im Schema tilda."""
    gdf = segments(rows).rename(columns={src: a for a, src in agg.TILDA_SOURCE_COLUMNS.items()})
    gdf = agg.add_helper_columns(gdf, "tilda")
    return agg.aggregate_edge_group_tilda(gdf)


class TildaSchemaTest(unittest.TestCase):
    def test_detect_schema(self):
        self.assertEqual(agg.detect_schema(segments([(10, {"fuehr": "Radweg"})])), "infravelo")
        self.assertEqual(agg.detect_schema(segments([(10, {"routing_category": "cycleway_adjoining"})])), "tilda")
        # Ohne fuehr und ohne routing_category bleibt es beim bisherigen Verhalten
        self.assertEqual(agg.detect_schema(segments([(10, {"tilda_id": "way/1"})])), "infravelo")

    def test_rules_skip_crossings_and_write_shares(self):
        edge = aggregate([
            (60, {"routing_category": "cycleway_adjoining", "tilda_width": "2.0", "tilda_surface": "asphalt",
                  "tilda_maxspeed": "50", "tilda_id": "way/1"}),
            (30, {"routing_category": "cycleway_adjoining", "tilda_width": "1.5", "tilda_surface": "paving_stones",
                  "tilda_maxspeed": "30", "tilda_id": "way/2"}),
            # Kreuzung: zählt nicht für category, width und maxspeed, aber für surface
            (100, {"routing_category": "crossing", "tilda_width": "0.8", "tilda_surface": "paving_stones",
                   "tilda_maxspeed": "60", "tilda_id": "way/3"}),
        ])
        self.assertEqual(edge["category"], "cycleway_adjoining")
        self.assertEqual(edge["width"], 1.5)
        self.assertEqual(edge["maxspeed"], 50)
        self.assertEqual(edge["surface"], "paving_stones")
        self.assertEqual(edge["tilda_id"], "way/1;way/2;way/3")
        self.assertEqual(edge["Länge"], 190.0)
        self.assertIsInstance(edge["Länge"], float)
        self.assertEqual(edge["category_anteile"], "47 % cycleway_adjoining; 53 % crossing")
        self.assertEqual(
            edge["width_anteile"],
            "16 % 1,50 m (cycleway_adjoining); 53 % 0,80 m (nicht gewertet, da Kreuzungsbereich); "
            "32 % 2,00 m (cycleway_adjoining)",
        )
        self.assertEqual(
            edge["surface_anteile"],
            "68 % paving_stones (crossing / cycleway_adjoining); 32 % asphalt (cycleway_adjoining)",
        )

    def test_category_like_fuehr(self):
        # Straße überwiegt: Mischverkehr, wie „Mischverkehr mit motorisiertem Verkehr“ in Berlin
        edge = aggregate([
            (80, {"routing_category": "mixedTrafficMotor", "tilda_road": "residential", "tilda_width": "6.0"}),
            (20, {"routing_category": "cyclewayOnHighway_advisory", "tilda_road": "secondary", "tilda_width": "1.2"}),
        ])
        self.assertEqual(edge["category"], "mixedTrafficMotor")
        self.assertEqual(edge["road"], "residential")
        self.assertEqual(edge["category_anteile"], "80 % mixedTrafficMotor; 20 % cyclewayOnHighway_advisory")
        self.assertEqual(edge["width_anteile"], "20 % 1,20 m (cyclewayOnHighway_advisory); 80 % 6,00 m (mixedTrafficMotor)")
        # Kreuzung zählt nur, wenn es nichts anderes gibt
        edge = aggregate([
            (20, {"routing_category": "mixedTrafficFoot"}),
            (80, {"routing_category": "crossing"}),
        ])
        self.assertEqual(edge["category"], "mixedTrafficFoot")
        edge = aggregate([(10, {"routing_category": "crossing"}), (5, {"routing_category": "crossing"})])
        self.assertEqual(edge["category"], "crossing")

    def test_missing_ways_count_like_keine_radinfrastruktur(self):
        edge = aggregate([
            (90, {"routing_category": None}),
            (10, {"routing_category": "mixedTrafficFoot", "tilda_road": "footway"}),
        ])
        self.assertIsNone(edge["category"])
        self.assertEqual(edge["category_anteile"], "90 % ohne Wert; 10 % mixedTrafficFoot")
        edge = aggregate([
            (40, {"routing_category": None}),
            (60, {"routing_category": "mixedTrafficFoot", "tilda_road": "footway"}),
        ])
        self.assertEqual(edge["category"], "mixedTrafficFoot")

    def test_aggregation_without_helper_columns(self):
        gdf = segments([(10, {"routing_category": "crossing"}), (5, {"routing_category": "cycleway_adjoining"})])
        gdf = gdf.rename(columns={src: a for a, src in agg.TILDA_SOURCE_COLUMNS.items()})
        self.assertEqual(agg.aggregate_edge_group_tilda(gdf)["category"], "cycleway_adjoining")

    def test_length_rounded_to_10_cm(self):
        # Länge in Metern auf 10 cm gerundet: 12,34 + 7,77 = 20,11 m -> 20,1; 3,26 + 0,6 = 3,86 m -> 3,9
        edge = aggregate([(12.34, {"routing_category": "crossing"}), (7.77, {"routing_category": "crossing"})])
        self.assertEqual(edge["Länge"], 20.1)
        edge = aggregate([(3.26, {"routing_category": "crossing"}), (0.6, {"routing_category": "crossing"})])
        self.assertEqual(edge["Länge"], 3.9)

    def test_segment_without_way_stays_empty(self):
        edge = aggregate([(10, {"routing_category": None, "tilda_width": None, "tilda_id": None})])
        self.assertIsNone(edge["category"])
        self.assertIsNone(edge["width"])
        self.assertEqual(edge["category_anteile"], "100 % ohne Wert")
        self.assertNotIn("tilda_link", edge)



def aggregate_infravelo(rows):
    """Aggregiert die Segmente wie process() im Schema infravelo."""
    return agg.aggregate_edge_group(agg.add_helper_columns(segments(rows), "infravelo"))


RADWEG = {"fuehr": "Radweg", "verkehrsri": "Einrichtungsverkehr", "trennstreifen": "entfällt", "ofm": "Asphalt",
          "tilda_category": "cycleway_adjoining"}
KREUZUNG = {"fuehr": "Kreuzungsweg", "verkehrsri": "Zweirichtungsverkehr", "trennstreifen": "nein", "ofm": "Pflaster",
            "tilda_category": "crossing"}
MITTELLAGE = {**RADWEG, "fuehr": "Radfahrstreifen", "tilda_category": "cyclewayOnHighwayBetweenLanes"}


class EinheitlicheRegelnTest(unittest.TestCase):
    def test_crossings_count_for_no_attribute(self):
        edge = aggregate_infravelo([(10, KREUZUNG), (100, RADWEG)])
        self.assertEqual(edge["verkehrsri"], "Einrichtungsverkehr")
        self.assertEqual(edge["trennstreifen"], "entfällt")
        self.assertEqual(edge["ofm"], "Asphalt")

    def test_only_crossings_count_when_nothing_else(self):
        edge = aggregate_infravelo([(10, KREUZUNG), (20, KREUZUNG)])
        self.assertEqual(edge["trennstreifen"], "nein")

    def test_width_worst_only_over_50_m_in_sum(self):
        edge = aggregate_infravelo([
            (30, {**RADWEG, "breite": 1.0}), (100, {**RADWEG, "breite": 2.0}),
            (30, {**RADWEG, "breite": 1.5}), (30, {**RADWEG, "breite": 1.5}),
        ])
        # 1,0 m hat nur 30 m; 1,5 m zählt mit zusammen 60 m
        self.assertEqual(edge["breite"], 1.5)

    def test_width_longest_when_no_value_reaches_50_m(self):
        edge = aggregate_infravelo([(20, {**RADWEG, "breite": 1.0}), (30, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite"], 2.0)

    def test_width_tie_takes_the_smaller(self):
        edge = aggregate_infravelo([(20, {**RADWEG, "breite": 2.0}), (20, {**RADWEG, "breite": 1.0})])
        self.assertEqual(edge["breite"], 1.0)

    def test_missing_width_over_50_m_marks_todo(self):
        edge = aggregate_infravelo([(60, RADWEG), (100, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite"], agg.MISSING_WIDTH)

    def test_short_missing_width_does_not_count(self):
        edge = aggregate_infravelo([(40, RADWEG), (100, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite"], 2.0)

    def test_short_missing_width_marks_todo_when_no_width_found(self):
        # Kürzer als 50 m, aber ohne jede andere Breite: die Lücke ist nachzutragen; der Kreuzungsweg zählt nicht
        edge = aggregate_infravelo([(30, RADWEG), (20, {**KREUZUNG, "breite": 0.8})])
        self.assertEqual(edge["breite"], agg.MISSING_WIDTH)

    def test_short_missing_width_on_mixed_traffic_edge_stays_empty(self):
        # Die Kante ist Mischverkehr: ein kurzer Radweg ohne Breite (unter 50 m) ist kein TODO
        mischverkehr = {**RADWEG, "fuehr": "Mischverkehr mit motorisiertem Verkehr", "breite": None}
        self.assertIsNone(aggregate_infravelo([(100, mischverkehr), (30, RADWEG)])["breite"])

    def test_missing_width_not_needed_on_mixed_traffic_and_crossings(self):
        mischverkehr = {**RADWEG, "fuehr": "Mischverkehr mit motorisiertem Verkehr"}
        edge = aggregate_infravelo([(60, mischverkehr), (60, KREUZUNG), (100, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite"], 2.0)

    def test_speed_and_buffer_with_50_m(self):
        edge = aggregate_infravelo([
            (20, {**RADWEG, "tempolimit_nach_osm": 50, "trennstreifen": "nein"}),
            (100, {**RADWEG, "tempolimit_nach_osm": 30, "trennstreifen": "ja"}),
        ])
        self.assertEqual(edge["tempolimit_nach_osm"], 30)
        self.assertEqual(edge["trennstreifen"], "ja")

    def test_usage_restriction_without_min_length(self):
        edge = aggregate_infravelo([
            (5, {**RADWEG, "nutz_beschr": "Physische Sperre"}), (100, {**RADWEG, "nutz_beschr": "keine"}),
        ])
        self.assertEqual(edge["nutz_beschr"], "Physische Sperre")

    def test_direction_from_the_edge_type(self):
        schutzstreifen = {**RADWEG, "fuehr": "Schutzstreifen", "verkehrsri": "Zweirichtungsverkehr"}
        edge = aggregate_infravelo([(40, schutzstreifen), (60, RADWEG), (30, RADWEG)])
        self.assertEqual(edge["fuehr"], "Radweg")
        self.assertEqual(edge["verkehrsri"], "Einrichtungsverkehr")



class FuehrSpaltenTest(unittest.TestCase):
    """Spalten `<attr>_fuehr`: nur Segmente mit der Führungsform der Kante; die Spalten ohne Endung bleiben gleich."""

    SCHUTZSTREIFEN = {**RADWEG, "fuehr": "Schutzstreifen", "trennstreifen": "nein", "ofm": "Pflaster"}

    def test_values_only_from_the_edge_type(self):
        edge = aggregate_infravelo([
            (100, {**RADWEG, "breite": 2.0, "tempolimit_nach_osm": 30, "zustand_nach_osm": "good"}),
            (60, {**self.SCHUTZSTREIFEN, "breite": 1.0, "tempolimit_nach_osm": 50, "zustand_nach_osm": "bad"}),
        ])
        self.assertEqual(edge["fuehr"], "Radweg")
        # Spalten ohne Endung über alle Segmente
        self.assertEqual(edge["breite"], 1.0)
        self.assertEqual(edge["trennstreifen"], "nein")
        self.assertEqual(edge["tempolimit_nach_osm"], 50)
        # Spalten mit Endung nur über den Radweg
        self.assertEqual(edge["breite_fuehr"], 2.0)
        self.assertEqual(edge["trennstreifen_fuehr"], "entfällt")
        self.assertEqual(edge["ofm_fuehr"], "Asphalt")
        self.assertEqual(edge["zustand_nach_osm_fuehr"], "good")
        self.assertEqual(edge["tempolimit_nach_osm_fuehr"], 30)

    def test_crossings_do_not_count(self):
        edge = aggregate_infravelo([(30, {**KREUZUNG, "breite": 0.8}), (100, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite_fuehr"], 2.0)

    def test_edges_of_only_crossings_like_the_plain_columns(self):
        edge = aggregate_infravelo([(10, {**KREUZUNG, "breite": 1.5}), (20, KREUZUNG)])
        # Wie die Spalten ohne Endung: keine Breite, die übrigen Werte von den Kreuzungswegen
        self.assertIsNone(edge["breite"])
        self.assertIsNone(edge["breite_fuehr"])
        self.assertEqual(edge["ofm_fuehr"], edge["ofm"])

    def test_missing_width_of_the_edge_type_marks_todo(self):
        edge = aggregate_infravelo([(60, RADWEG), (100, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite_fuehr"], agg.MISSING_WIDTH)

    def test_single_segment(self):
        edge = aggregate_infravelo([(80, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite_fuehr"], 2.0)
        self.assertEqual(edge["ofm_fuehr"], "Asphalt")


class KreuzungswegRegelTest(unittest.TestCase):
    """Regel 1: Kreuzungswege zählen bei keinem Attribut, außer die Kante besteht nur aus ihnen."""

    def test_only_crossings_have_no_width(self):
        # Eine Kante nur aus Kreuzungswegen hat keine ermittelbare Breite, auch wenn die Segmente eine haben
        kreuzung = {**KREUZUNG, "breite": 1.2}
        for fuehr in ("Kreuzungsweg", "Kreuzungsweg (Konvertiert)"):
            several = aggregate_infravelo([(30, {**kreuzung, "fuehr": fuehr}), (20, {**kreuzung, "fuehr": fuehr, "breite": 2.0})])
            self.assertIsNone(several["breite"])
            self.assertEqual(several["Kommentar"], "Breite nicht ermittelbar (nur Kreuzungswege vorhanden)")
        one = aggregate_infravelo([(30, kreuzung)])
        self.assertIsNone(one["breite"])
        self.assertEqual(one["Kommentar"], "Breite nicht ermittelbar (nur Kreuzungswege vorhanden)")

    def test_single_converted_crossing_keeps_its_width(self):
        edge = aggregate_infravelo([(30, {**KREUZUNG, "fuehr": "Kreuzungsweg (Konvertiert)", "breite": 1.2})])
        self.assertEqual(edge["breite"], 1.2)
        self.assertNotIn("Kommentar", edge)

    def test_only_crossings_are_not_flagged_for_a_missing_width(self):
        for fuehr in ("Kreuzungsweg", "Kreuzungsweg (Konvertiert)"):
            edge = aggregate_infravelo([(60, {**KREUZUNG, "fuehr": fuehr, "breite": None}),
                                        (60, {**KREUZUNG, "fuehr": fuehr, "breite": None})])
            self.assertIsNone(edge["breite"])

    def test_crossing_width_does_not_count_next_to_other_sections(self):
        edge = aggregate_infravelo([(30, {**KREUZUNG, "breite": 0.8}), (100, {**RADWEG, "breite": 2.0})])
        self.assertEqual(edge["breite"], 2.0)

    def test_direction_ignores_crossings_in_the_fallback(self):
        # Kein Abschnitt der Führungsform der Kante hat eine Richtung; der Kreuzungsweg zählt nicht, auch nicht als
        # erster Abschnitt
        radweg = {**RADWEG, "verkehrsri": None}
        edge = aggregate_infravelo([
            (10, KREUZUNG), (60, radweg), (30, {**RADWEG, "fuehr": "Schutzstreifen", "verkehrsri": "Zweirichtungsverkehr"}),
        ])
        self.assertEqual(edge["fuehr"], "Radweg")
        self.assertEqual(edge["verkehrsri"], "Zweirichtungsverkehr")
        edge = aggregate_infravelo([(10, KREUZUNG), (60, radweg)])
        self.assertIsNone(edge["verkehrsri"])

    def test_direction_of_a_crossing_only_edge(self):
        edge = aggregate_infravelo([(10, KREUZUNG), (20, {**KREUZUNG, "verkehrsri": "Einrichtungsverkehr"})])
        self.assertEqual(edge["verkehrsri"], "Einrichtungsverkehr")


class SingleSegmentTest(unittest.TestCase):
    """Ein einzelnes Segment bekommt dieselben Werte wie eine Kante aus mehreren gleichen Segmenten."""

    def test_same_values_as_several_equal_segments(self):
        row = {**RADWEG, "breite": "1.8", "trennstreifen": None, "nutz_beschr": None, "tempolimit_nach_osm": "30.0"}
        one = aggregate_infravelo([(40, row)])
        several = aggregate_infravelo([(20, row), (20, row)])
        for attr in ("fuehr", "breite", "trennstreifen", "nutz_beschr", "ofm", "tempolimit_nach_osm", "verkehrsri"):
            self.assertEqual(one[attr], several[attr], attr)
        self.assertEqual(one["trennstreifen"], "entfällt")
        self.assertEqual(one["breite"], 1.8)
        self.assertIsInstance(one["breite"], float)
        self.assertEqual(one["tempolimit_nach_osm"], 30)
        self.assertIsInstance(one["tempolimit_nach_osm"], int)


class MissingWidthTest(unittest.TestCase):
    """„[TODO] Breite fehlt“ bei Segmenten ohne Breite, außer Kreuzungswege, Mischverkehr und „Keine Radinfrastruktur
    vorhanden“ (bei einem einzelnen Segment wie bei mehreren)."""

    def flagged(self, fuehr):
        row = {**RADWEG, "fuehr": fuehr}
        return aggregate_infravelo([(60, row), (100, {**row, "breite": 2.0})])["breite"] == agg.MISSING_WIDTH

    def test_forms_flagged(self):
        for fuehr in ("Radweg", "Schutzstreifen", "Fahrradstraße /-zone (Z 244)"):
            self.assertTrue(self.flagged(fuehr), fuehr)

    def test_forms_not_flagged(self):
        for fuehr in ("Mischverkehr mit motorisiertem Verkehr", "Kreuzungsweg", "Kreuzungsweg (Konvertiert)",
                      "Keine Radinfrastruktur vorhanden"):
            self.assertFalse(self.flagged(fuehr), fuehr)

    def test_single_segment_is_flagged_too(self):
        self.assertEqual(aggregate_infravelo([(60, {**RADWEG, "breite": None})])["breite"], agg.MISSING_WIDTH)
        mischverkehr = {**RADWEG, "fuehr": "Mischverkehr mit motorisiertem Verkehr", "breite": None}
        self.assertIsNone(aggregate_infravelo([(60, mischverkehr)])["breite"])


class MittellageTest(unittest.TestCase):
    """Radfahrstreifen in Mittellage zählen nicht für `breite` und `breite_fuehr`, sonst wie jeder Abschnitt."""

    STREIFEN = {**MITTELLAGE, "tilda_category": "cyclewayOnHighway_exclusive"}

    def test_width_does_not_count(self):
        edge = aggregate_infravelo([(80, {**MITTELLAGE, "breite": 1.5}), (100, {**self.STREIFEN, "breite": 1.9})])
        self.assertEqual(edge["fuehr"], "Radfahrstreifen")
        self.assertEqual(edge["breite"], 1.9)
        self.assertEqual(edge["breite_fuehr"], 1.9)
        self.assertEqual(edge["breite_anteile"], "56 % 1,90 m (Radfahrstreifen); "
                                                 "44 % 1,50 m (nicht gewertet, da Radfahrstreifen in Mittellage)")

    def test_missing_width_is_no_gap(self):
        edge = aggregate_infravelo([(80, {**MITTELLAGE, "breite": None}), (100, {**self.STREIFEN, "breite": 1.9})])
        self.assertEqual(edge["breite"], 1.9)
        self.assertEqual(edge["breite_anteile"], "56 % 1,90 m (Radfahrstreifen); "
                                                 "44 % ohne Wert (nicht gewertet, da Radfahrstreifen in Mittellage)")

    def test_missing_width_of_other_pieces_still_marks_todo(self):
        edge = aggregate_infravelo([(80, {**MITTELLAGE, "breite": 1.5}), (60, {**self.STREIFEN, "breite": None})])
        self.assertEqual(edge["breite"], agg.MISSING_WIDTH)

    def test_edge_without_other_width_stays_empty(self):
        for width in (1.5, None):
            for rows in ([(80, {**MITTELLAGE, "breite": width})],
                         [(80, {**MITTELLAGE, "breite": width}), (10, {**KREUZUNG, "breite": 1.7})]):
                edge = aggregate_infravelo(rows)
                self.assertIsNone(edge["breite"])
                self.assertIsNone(edge["breite_fuehr"])
        single = {**MITTELLAGE, "fuehr": "Kreuzungsweg (Konvertiert)", "breite": 1.5}
        self.assertIsNone(aggregate_infravelo([(30, single)])["breite"])

    def test_other_attributes_count(self):
        edge = aggregate_infravelo([(80, {**MITTELLAGE, "breite": 1.5, "ofm": "Pflaster"}), (20, {**self.STREIFEN, "breite": 1.9})])
        self.assertEqual(edge["ofm"], "Pflaster")

    def test_missing_category_column_fails(self):
        row = {k: v for k, v in RADWEG.items() if k != "tilda_category"}
        with self.assertRaisesRegex(KeyError, "tilda_category"):
            aggregate_infravelo([(60, {**row, "breite": 2.0})])


class SignificantChangesTest(unittest.TestCase):
    """Das Log der signifikanten Änderungen zählt einen Wert nach Regel 2: alle Abschnitte mit dem Wert zusammen."""

    def changes(self, rows):
        return agg.detect_significant_changes(agg.EdgeGroup.from_frame(agg.add_helper_columns(segments(rows))))

    def test_sections_of_one_value_count_together(self):
        asphalt = {**RADWEG, "ofm": "Asphalt", "breite": 2.0, "nutz_beschr": None, "pflicht": None, "protek": None}
        pflaster = {**RADWEG, "ofm": "Gepflastert", "breite": 1.0, "nutz_beschr": None, "pflicht": None, "protek": None}
        # Je Wert zwei Abschnitte von 30 m: einzeln unter 50 m, zusammen 60 m
        changes = self.changes([(30, asphalt), (30, pflaster), (30, asphalt), (30, pflaster)])
        self.assertTrue(any(c.startswith("Oberflächenmaterial-Änderung") for c in changes), changes)
        self.assertTrue(any(c.startswith("Breiten-Änderung") for c in changes), changes)

    def test_short_values_do_not_count(self):
        asphalt = {**RADWEG, "ofm": "Asphalt", "breite": 2.0, "nutz_beschr": None, "pflicht": None, "protek": None}
        pflaster = {**RADWEG, "ofm": "Gepflastert", "breite": 1.0, "nutz_beschr": None, "pflicht": None, "protek": None}
        self.assertEqual(self.changes([(100, asphalt), (30, pflaster), (10, pflaster)]), [])


class HelperColumnsTest(unittest.TestCase):
    def test_width_and_speed_as_numbers(self):
        gdf = agg.add_helper_columns(segments([
            (10, {"tilda_category": "cycleway_adjoining", "fuehr": "Radweg", "breite": "1.5", "tempolimit_nach_osm": "30"}),
            (10, {"fuehr": "Radweg", "breite": None, "tempolimit_nach_osm": "300"}),
            (10, {"fuehr": "Mischverkehr mit motorisiertem Verkehr", "breite": None, "tempolimit_nach_osm": "abc"}),
        ]))
        self.assertEqual(gdf[agg.WIDTH_COLUMN].tolist()[0], 1.5)
        self.assertTrue(gdf[agg.WIDTH_COLUMN].isna().tolist()[1:] == [True, True])
        self.assertEqual(gdf[agg.MISSING_WIDTH_COLUMN].tolist(), [False, True, False])
        self.assertEqual(gdf[agg.SPEED_COLUMNS["tempolimit_nach_osm"]].tolist()[0], 30)
        self.assertTrue(gdf[agg.SPEED_COLUMNS["tempolimit_nach_osm"]].isna().tolist()[1:] == [True, True])
        self.assertFalse(any(c in agg.HELPER_COLUMNS for c in ("breite", "tempolimit_nach_osm")))


class TempolimitNachOsmTest(unittest.TestCase):
    """Tempo je Kante und Richtung: `tempolimit_nach_osm` (höchstes Tempo der Woche), dazu aus `tilda_maxspeed_day`
    und `tilda_maxspeed_timed` die Spalten `tempolimit_tagsueber_nach_osm` und `tempolimit_zeitweise_nach_osm`."""

    def test_day_and_timed_speed_of_a_school_zone(self):
        schule = {**RADWEG, "tempolimit_nach_osm": "50", "tilda_maxspeed_day": "30",
                  "tilda_maxspeed_timed": "50 (night_and_weekend)"}
        edge = aggregate_infravelo([(80, schule), (100, {**RADWEG, "tempolimit_nach_osm": "50", "tilda_maxspeed_day": "50"})])
        self.assertEqual(edge["tempolimit_nach_osm"], 50)
        self.assertEqual(edge["tempolimit_tagsueber_nach_osm"], 50)
        self.assertEqual(edge["tempolimit_zeitweise_nach_osm"], "50 (night_and_weekend)")
        self.assertNotIn("tilda_maxspeed_day", edge)
        self.assertNotIn("tilda_maxspeed_timed", edge)

    def test_single_segment_keeps_its_values(self):
        nachts = {**RADWEG, "tempolimit_nach_osm": "50", "tilda_maxspeed_day": "50", "tilda_maxspeed_timed": "30 (night)"}
        edge = aggregate_infravelo([(30, nachts)])
        self.assertEqual(edge["tempolimit_tagsueber_nach_osm"], 50)
        self.assertEqual(edge["tempolimit_zeitweise_nach_osm"], "30 (night)")
        self.assertNotIn("tilda_maxspeed_timed", edge)

    def test_timed_speed_highest_over_50_m(self):
        edge = aggregate_infravelo([
            (60, {**RADWEG, "tilda_maxspeed_timed": "30 (night)"}),
            (60, {**RADWEG, "tilda_maxspeed_timed": "50 (night)"}),
            (60, {**RADWEG, "tilda_maxspeed_timed": "50 (night_and_weekend)"}),
            (20, {**RADWEG, "tilda_maxspeed_timed": "none (night)"}),
        ])
        self.assertEqual(edge["tempolimit_zeitweise_nach_osm"], "50 (night_and_weekend)")

    def test_short_timed_speed_counts_only_when_it_is_the_longest(self):
        edge = aggregate_infravelo([(20, {**RADWEG, "tilda_maxspeed_timed": "30 (night)"}), (100, RADWEG)])
        self.assertIsNone(edge["tempolimit_zeitweise_nach_osm"])
        edge = aggregate_infravelo([(40, {**RADWEG, "tilda_maxspeed_timed": "30 (night)"}), (20, RADWEG)])
        self.assertEqual(edge["tempolimit_zeitweise_nach_osm"], "30 (night)")

    def test_crossings_and_unknown_values_do_not_count(self):
        edge = aggregate_infravelo([
            (100, {**KREUZUNG, "tilda_maxspeed_day": "60", "tilda_maxspeed_timed": "60 (night)"}),
            (60, {**RADWEG, "tilda_maxspeed_day": "30", "tilda_maxspeed_timed": "300 (night)"}),
        ])
        self.assertEqual(edge["tempolimit_tagsueber_nach_osm"], 30)
        self.assertIsNone(edge["tempolimit_zeitweise_nach_osm"])


class ZustandNachOsmTest(unittest.TestCase):
    """Attribut 23 „Zustand nach OSM“ (`zustand_nach_osm`, im Matching `tilda_smoothness`), Schema infravelo."""

    def test_longest_section_without_crossings(self):
        edge = agg.aggregate_edge_group(segments([
            (60, {"fuehr": "Radweg", "zustand_nach_osm": "good", "tilda_smoothness_source": "tag"}),
            (40, {"fuehr": "Radweg", "zustand_nach_osm": "bad", "tilda_smoothness_source": "surface_to_smoothness"}),
            (200, {"fuehr": "Kreuzungsweg", "zustand_nach_osm": "excellent", "tilda_smoothness_source": "tag"}),
        ]))
        self.assertEqual(edge["zustand_nach_osm"], "good")
        self.assertIn("zustand_nach_osm_anteile", edge)
        self.assertNotIn("tilda_smoothness", edge)
        # tilda_smoothness_source bleibt eine `;`-Liste wie die übrigen tilda_*-Spalten
        self.assertEqual(edge["tilda_smoothness_source"], "surface_to_smoothness;tag")

    def test_tie_takes_worse(self):
        edge = agg.aggregate_edge_group(segments([
            (50, {"fuehr": "Radweg", "zustand_nach_osm": "good"}),
            (50, {"fuehr": "Radweg", "zustand_nach_osm": "bad"}),
        ]))
        self.assertEqual(edge["zustand_nach_osm"], "bad")

    def test_estimated_flag_follows_the_chosen_value(self):
        """`zustand_nach_osm_geschaetzt` beschreibt den gewählten Wert, nicht irgendein Segment der Kante."""
        def flag(*rows):
            return agg.aggregate_edge_group(segments([
                (length, {"fuehr": "Radweg", "zustand_nach_osm": value, "tilda_smoothness_source": source})
                for length, value, source in rows
            ]))[agg.SMOOTHNESS_ESTIMATED_COLUMN]

        # Der längere, geschätzte Wert gewinnt; das kurze getaggte Segment mit anderem Wert zählt nicht
        self.assertEqual(flag((80, "good", "surface_to_smoothness"), (20, "bad", "tag")), "ja")
        # Umgekehrt: der gewinnende Wert ist getaggt, das geschätzte Segment mit anderem Wert ändert nichts
        self.assertEqual(flag((80, "good", "tag"), (20, "bad", "parent_highway_tag")), "nein")
        self.assertEqual(flag((80, "good", "tag_normalized"), (20, "bad", "surface_to_smoothness")), "nein")
        # Gleiche Länge: die schlechtere Fahrqualität gewinnt, und deren Herkunft zählt
        self.assertEqual(flag((50, "good", "tag"), (50, "bad", "surface_to_smoothness")), "ja")
        self.assertEqual(flag((50, "good", "surface_to_smoothness"), (50, "bad", "tag")), "nein")
        # Der gewählte Wert liegt auf mehreren Segmenten: der größere Längenanteil entscheidet, bei Gleichstand getaggt
        self.assertEqual(flag((30, "good", "tag"), (50, "good", "surface_to_smoothness"), (20, "bad", "tag")), "ja")
        self.assertEqual(flag((50, "good", "tag"), (30, "good", "surface_to_smoothness"), (20, "bad", "tag")), "nein")
        self.assertEqual(flag((40, "good", "tag"), (40, "good", "surface_to_smoothness"), (20, "bad", "tag")), "nein")

    def test_estimated_flag_ignores_crossings_and_missing_values(self):
        edge = agg.aggregate_edge_group(segments([
            (60, {"fuehr": "Radweg", "zustand_nach_osm": "good", "tilda_smoothness_source": "surface_to_smoothness"}),
            (200, {"fuehr": "Kreuzungsweg", "zustand_nach_osm": "excellent", "tilda_smoothness_source": "tag"}),
        ]))
        self.assertEqual(edge["zustand_nach_osm"], "good")
        self.assertEqual(edge[agg.SMOOTHNESS_ESTIMATED_COLUMN], "ja")
        # Ohne Wert auch keine Angabe
        edge = agg.aggregate_edge_group(segments([
            (60, {"fuehr": "Radweg", "zustand_nach_osm": None, "tilda_smoothness_source": None}),
        ]))
        self.assertIsNone(edge["zustand_nach_osm"])
        self.assertIsNone(edge[agg.SMOOTHNESS_ESTIMATED_COLUMN])

    def test_estimated_flag_column_follows_the_value(self):
        order = agg.AGGREGATED_COLUMN_ORDER
        self.assertEqual(order.index(agg.SMOOTHNESS_ESTIMATED_COLUMN),
                         order.index("zustand_nach_osm_anteile") + 1)

    def test_conversion_renames_matching_column(self):
        import start_bikelane_conversion as conversion
        self.assertEqual(
            conversion.OUTPUT_RENAMES,
            {"tilda_smoothness": "zustand_nach_osm", "tilda_maxspeed": "tempolimit_nach_osm"},
        )


class NetzattributTests:
    """Netzattribut (helpers/netzattribut.py): Wert mit dem größten Längenanteil und <attr>_anteile, in beiden
    Schemas. Unterklassen setzen ATTR und die Werte KURZ (30 m) und LANG (70 m)."""
    ATTR = KURZ = LANG = None

    def rows(self, kontext):
        return [(30, {**kontext, self.ATTR: self.KURZ}), (70, {**kontext, self.ATTR: self.LANG})]

    def test_infravelo(self):
        edge = agg.aggregate_edge_group(segments(self.rows({"fuehr": "Radweg"})))
        self.assertEqual(edge[self.ATTR], self.LANG)
        self.assertEqual(edge[self.ATTR + "_anteile"], f"70 % {self.LANG}; 30 % {self.KURZ}")

    def test_einzelsegment(self):
        edge = agg.aggregate_edge_group(segments(self.rows({"fuehr": "Radweg"})[:1]))
        self.assertEqual(edge[self.ATTR], self.KURZ)
        self.assertEqual(edge[self.ATTR + "_anteile"], f"100 % {self.KURZ}")

    def test_tilda(self):
        edge = aggregate(self.rows({"routing_category": "cycleway"}))
        self.assertEqual(edge[self.ATTR], self.LANG)
        self.assertEqual(edge[self.ATTR + "_anteile"], f"70 % {self.LANG}; 30 % {self.KURZ}")

    def test_leer(self):
        # Netz ohne Wert (hauptverkehrsstrasse beim RVN 2025): beide Spalten leer, kein Abbruch
        for wert in (None, ""):
            rows = [(30, {"fuehr": "Radweg", self.ATTR: wert}), (70, {"fuehr": "Radweg", self.ATTR: wert})]
            for edge in (agg.aggregate_edge_group(segments(rows)),
                         aggregate([(length, {"routing_category": "cycleway", self.ATTR: wert})
                                    for length, _ in rows])):
                self.assertIsNone(edge[self.ATTR])
                self.assertIsNone(edge[self.ATTR + "_anteile"])

    def test_spaltenreihenfolge(self):
        for order in (agg.AGGREGATED_COLUMN_ORDER, agg.TILDA_COLUMN_ORDER):
            self.assertEqual(order.index(self.ATTR + "_anteile"), order.index(self.ATTR) + 1)


class RadverkehrsnetzTest(NetzattributTests, unittest.TestCase):
    ATTR, KURZ, LANG = "radverkehrsnetz", "Radvorrangnetz", "Radergänzungsnetz"


class RoutenFernradwegTest(NetzattributTests, unittest.TestCase):
    # LANG ist eine Kombination mehrerer Routen: als ganzer Text gewertet, nicht in Einzelrouten zerlegt
    ATTR, KURZ, LANG = "routen_fernradweg", "Kein Radfernweg vorhanden", "Berlin-Dresden; Spreeradweg"

    def test_reihenfolge_nach_radverkehrsnetz(self):
        for order in (agg.AGGREGATED_COLUMN_ORDER, agg.TILDA_COLUMN_ORDER):
            self.assertEqual(order.index("routen_fernradweg"), order.index("radverkehrsnetz_anteile") + 1)


class HauptverkehrsstrasseTest(NetzattributTests, unittest.TestCase):
    ATTR, KURZ, LANG = "hauptverkehrsstrasse", "ja", "nein"

    def test_reihenfolge_nach_routen_fernradweg(self):
        for order in (agg.AGGREGATED_COLUMN_ORDER, agg.TILDA_COLUMN_ORDER):
            self.assertEqual(order.index("hauptverkehrsstrasse"), order.index("routen_fernradweg_anteile") + 1)


class KanteQuelleTest(unittest.TestCase):
    """kante_quelle: Netzattribut ohne Anteile (eine Herkunft je Kante), in beiden Schemas."""

    def rows(self, kontext):
        return [(length, {**kontext, "kante_quelle": "Neu gezeichnet"}) for length in (30, 70)]

    def test_wert_ohne_anteile(self):
        for edge in (agg.aggregate_edge_group(segments(self.rows({"fuehr": "Radweg"}))),
                     aggregate(self.rows({"routing_category": "cycleway"}))):
            self.assertEqual(edge["kante_quelle"], "Neu gezeichnet")
            self.assertNotIn("kante_quelle_anteile", edge)

    def test_gemischte_werte_warnen(self):
        rows = [(30, {"fuehr": "Radweg", "kante_quelle": "Senatsnetz"}),
                (70, {"fuehr": "Radweg", "kante_quelle": "Neu gezeichnet"})]
        with self.assertLogs(level="WARNING") as log:
            edge = agg.aggregate_edge_group(segments(rows))
        self.assertEqual(edge["kante_quelle"], "Neu gezeichnet")
        self.assertIn("mehrere Werte", "\n".join(log.output))

    def test_leer_ohne_anteile(self):
        edge = agg.aggregate_edge_group(segments([(10, {"fuehr": "Radweg", "kante_quelle": None})]))
        self.assertIsNone(edge["kante_quelle"])
        self.assertNotIn("kante_quelle_anteile", edge)

    def test_spaltenreihenfolge(self):
        for order in (agg.AGGREGATED_COLUMN_ORDER, agg.TILDA_COLUMN_ORDER):
            self.assertEqual(order.index("kante_quelle"), order.index("hauptverkehrsstrasse_anteile") + 1)
            self.assertNotIn("kante_quelle_anteile", order)


class NetzAenderungTest(unittest.TestCase):
    """netz_aenderung: wie kante_quelle ein Netzattribut ohne Anteile."""

    def rows(self, kontext):
        return [(length, {**kontext, "netz_aenderung": "Neu im Radverkehrsnetz"}) for length in (30, 70)]

    def test_wert_ohne_anteile(self):
        for edge in (agg.aggregate_edge_group(segments(self.rows({"fuehr": "Radweg"}))),
                     aggregate(self.rows({"routing_category": "cycleway"}))):
            self.assertEqual(edge["netz_aenderung"], "Neu im Radverkehrsnetz")
            self.assertNotIn("netz_aenderung_anteile", edge)

    def test_gemischte_werte_warnen(self):
        rows = [(30, {"fuehr": "Radweg", "netz_aenderung": "Unverändert"}),
                (70, {"fuehr": "Radweg", "netz_aenderung": "Netzklasse geändert"})]
        with self.assertLogs(level="WARNING") as log:
            edge = agg.aggregate_edge_group(segments(rows))
        self.assertEqual(edge["netz_aenderung"], "Netzklasse geändert")
        self.assertIn("mehrere Werte", "\n".join(log.output))

    def test_leer_ohne_anteile(self):
        edge = agg.aggregate_edge_group(segments([(10, {"fuehr": "Radweg", "netz_aenderung": None})]))
        self.assertIsNone(edge["netz_aenderung"])
        self.assertNotIn("netz_aenderung_anteile", edge)

    def test_spaltenreihenfolge(self):
        for order in (agg.AGGREGATED_COLUMN_ORDER, agg.TILDA_COLUMN_ORDER):
            self.assertEqual(order.index("netz_aenderung"), order.index("kante_quelle") + 1)
            self.assertNotIn("netz_aenderung_anteile", order)


class DatenstandardTest(unittest.TestCase):
    """fuehr_nr und ofm_nr in C: aus dem aggregierten fuehr/verkehrsri/ofm abgeleitet (derive_datenstandard_numbers
    in process(), nach der Aggregation), nicht aus dem ersten Segment (B)."""

    def numbers(self, rows):
        """Aggregiert die Segmente (Schema infravelo) und leitet die Nummern ab wie process(): (fuehr_nr, ofm_nr)."""
        edge = agg.aggregate_edge_group(segments(rows))
        gdf = agg.derive_datenstandard_numbers(gpd.GeoDataFrame([edge], geometry="geometry", crs=25833))
        return gdf.loc[0, "fuehr_nr"], gdf.loc[0, "ofm_nr"]

    def test_nummer_passt_zum_laengsten_abschnitt(self):
        # B-Werte der ersten Zeile (Schutzstreifen, 103) dürfen nicht durchschlagen: längster Abschnitt Radfahrstreifen
        rows = [(20, {"fuehr": "Schutzstreifen", "ofm": "Asphalt", "fuehr_nr": "103", "ofm_nr": "110"}),
                (80, {"fuehr": "Radfahrstreifen", "ofm": "Ungebunden", "fuehr_nr": "200", "ofm_nr": "300"})]
        self.assertEqual(agg.aggregate_edge_group(segments(rows))["fuehr"], "Radfahrstreifen")
        self.assertEqual(self.numbers(rows), ("200", "300"))

    def test_radweg_nach_verkehrsrichtung(self):
        self.assertEqual(self.numbers([(10, {"fuehr": "Radweg", "verkehrsri": "Einrichtungsverkehr"})])[0], "301")
        self.assertEqual(self.numbers([(10, {"fuehr": "Radweg", "verkehrsri": "Zweirichtungsverkehr"})])[0], "302")
        self.assertIsNone(self.numbers([(10, {"fuehr": "Radweg", "verkehrsri": None})])[0])

    def test_gemeinsamer_geh_und_radweg_immer_401(self):
        for ri in ("Zweirichtungsverkehr", "Einrichtungsverkehr", None):
            self.assertEqual(
                self.numbers([(10, {"fuehr": "Gemeinsamer Geh- und Radweg mit Z240", "verkehrsri": ri})])[0], "401")

    def test_kreuzungsweg_und_keine_radinfrastruktur_ohne_nummer(self):
        self.assertEqual(self.numbers([(10, {"fuehr": "Kreuzungsweg", "ofm": "Asphalt"})]), (None, "110"))
        self.assertEqual(self.numbers([(10, {"fuehr": "Kreuzungsweg (Konvertiert)"})])[0], None)
        # In process() setzt die NULL-Setzung ofm vorher auf NULL; die Ableitung folgt danach
        self.assertEqual(self.numbers([(10, {"fuehr": "Keine Radinfrastruktur vorhanden", "ofm": None})]),
                         (None, None))

    def test_typografischer_bindestrich_und_varianten(self):
        busstreifen = "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022\u201010)"
        self.assertIsNone(self.numbers([(10, {"fuehr": busstreifen})])[0])
        gehweg = 'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022\u201010)'
        self.assertEqual(self.numbers([(10, {"fuehr": gehweg})])[0], "402")
        self.assertEqual(self.numbers([(10, {"fuehr": "Radfahrstreifen (OSM:Kurzer Schutzstreifen)"})])[0], "200")
        self.assertEqual(self.numbers([(10, {"fuehr": "Mischverkehr mit motorisiertem Verkehr"})])[0], "100")

    def test_ofm_zwei_nummern(self):
        self.assertEqual(self.numbers([(10, {"fuehr": "Radweg", "ofm": "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)"})])[1],
                         "131 & 140")
        self.assertEqual(self.numbers([(10, {"fuehr": "Radweg", "ofm": "Gepflastert (Berliner Platte, Mosaik, Kleinstein\u2026)"})])[1],
                         "131 & 140")
        self.assertIsNone(self.numbers([(10, {"fuehr": "Radweg", "ofm": "Sonstige"})])[1])
        self.assertIsNone(self.numbers([(10, {"fuehr": "Radweg", "ofm": "NICHT-GEFUNDEN"})])[1])

    def test_abweichend(self):
        from helpers import datenstandard
        gdf = segments([(10, {"fuehr": "Schutzstreifen", "ofm": "Asphalt"}), (10, {"fuehr": "Schutzstreifen", "ofm": "Asphalt"})])
        datenstandard.ergaenze(gdf)
        self.assertFalse(datenstandard.abweichend(gdf).any())
        gdf.loc[1, "fuehr_nr"] = "200"
        self.assertEqual(list(datenstandard.abweichend(gdf)), [False, True])

    def test_spaltenreihenfolge(self):
        order = agg.AGGREGATED_COLUMN_ORDER
        self.assertEqual(order.index("fuehr_nr"), order.index("fuehr_anteile") + 1)
        self.assertEqual(order.index("ofm_nr"), order.index("ofm_anteile") + 1)
        self.assertNotIn("fuehr_nr_anteile", order)

    def test_tilda_schema_ohne_spalten(self):
        edge = aggregate([(10, {"routing_category": "cycleway", "tilda_surface": "asphalt"})])
        self.assertNotIn("fuehr_nr", edge)
        self.assertNotIn("ofm_nr", edge)
        self.assertNotIn("fuehr_nr", agg.TILDA_COLUMN_ORDER)
        self.assertNotIn("ofm_nr", agg.TILDA_COLUMN_ORDER)


class AusgabeTest(unittest.TestCase):
    """Datensatz C hat wie B einen Layer mit beiden Richtungen; alte Dateien mit zwei Layern bleiben lesbar."""

    def edges(self):
        gdf = gpd.GeoDataFrame(
            {"element_nr": ["1", "1", "2"], "ri": [0, 1, 0]},
            geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (0, 0)]), LineString([(0, 5), (8, 5)])],
            crs=25833)
        return agg.add_afid_column(gdf)

    def test_one_layer_with_both_directions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/aggregated_rvn_final.gpkg"
            # Eine alte Datei mit zwei Layern wird ganz ersetzt
            self.edges().to_file(path, layer="hinrichtung", driver="GPKG")
            agg.write_output(self.edges(), path)
            self.assertEqual(list(pyogrio.list_layers(path)[:, 0]), ["aggregated_rvn_final"])
            gdf = gpd.read_file(path)
            self.assertEqual(sorted(gdf["ri"]), [0, 0, 1])
            self.assertEqual(list(gdf["afid"]), [1, 2, 3])

    def test_read_old_two_layer_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = f"{tmp}/alt.gpkg"
            edges = self.edges()
            edges[edges["ri"] == 0].to_file(path, layer="hinrichtung", driver="GPKG")
            edges[edges["ri"] == 1].to_file(path, layer="gegenrichtung", driver="GPKG", mode="a")
            self.assertEqual(sorted(read_datensatz_c(path)["ri"]), [0, 0, 1])


if __name__ == "__main__":
    unittest.main()
