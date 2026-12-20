#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test for the class and the Radschnellverbindung of step 1 by geometry (source_cover.py) and for the rules of
merge_networks.py around it (geometry of the source of highest priority, remainders of lower sources, decided pairs
that no longer lie on each other). Invented lines in metres, modelled on Berlin places.

    .venv/bin/python ren-network/test_source_cover.py
"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, MultiLineString

sys.path.append(str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parent.parent / "processing"))

import merge_networks as mn  # noqa: E402
import source_cover as sc  # noqa: E402

X0, Y0 = 395000.0, 5815000.0
CRS = "EPSG:25833"
V, E = sc.RVN_VORRANG, sc.RVN_ERGAENZUNG
RVN, HSN, RSV = sc.RVN, "hauptstrassennetz", sc.RSV


def line(*points):
    return LineString([(X0 + x, Y0 + y) for x, y in points])


def lines(rvn=(), rsv=()):
    """rvn: (class, LineString); rsv: LineStrings."""
    return sc.SourceLines([g for _, g in rvn], [c for c, _ in rvn], list(rsv))


def network(rows):
    """rows: (element_nr, netz_quellen, radverkehrsnetz, LineString)."""
    return gpd.GeoDataFrame({
        "element_nr": [r[0] for r in rows], "netz_quellen": [r[1] for r in rows],
        "radverkehrsnetz": [r[2] for r in rows], "netz_quellen_teilweise": [None] * len(rows),
    }, geometry=[MultiLineString([r[3]]) for r in rows], crs=CRS)


def pieces(result):
    """(class, rounded length, Radschnellverbindung) per row, from west to east."""
    rows = sorted(result.to_dict("records"), key=lambda r: r["geometry"].bounds[0])
    return [(r["radverkehrsnetz"], round(r["geometry"].length), sc.RSV in (r["netz_quellen"] or "")) for r in rows]


class SplitByClassTest(unittest.TestCase):
    """Klemkestraße 44610041_45610001.01: the WFS uses one number for 116 m Radvorrangnetz and 254 m
    Radergänzungsnetz. Step 1 had them as one edge of the higher class."""

    def setUp(self):
        self.lines = lines(rvn=[(V, line((0, 0), (116, 0))), (E, line((116, 0), (370, 0)))])

    def test_cut_where_the_class_changes(self):
        net = network([("44610041_45610001.01", RVN, V, line((0, 0), (370, 0)))])
        result, cut = sc.split_at_source_changes(net, self.lines)
        self.assertEqual(cut, 1)
        self.assertEqual(pieces(result), [(V, 116, False), (E, 254, False)])
        # Both pieces keep the number here; auto_nodes numbers them like the pieces of an edge split at a node
        self.assertEqual(list(result["element_nr"]), ["44610041_45610001.01"] * 2)

    def test_pieces_are_marked_for_the_numbering(self):
        net = network([("44610041_45610001.01", RVN, V, line((0, 0), (370, 0))),
                       ("44610041_44610042.01", RVN, V, line((0, 50), (116, 50)))])
        source = lines(rvn=[(V, line((0, 0), (116, 0))), (E, line((116, 0), (370, 0))), (V, line((0, 50), (116, 50)))])
        result, _ = sc.split_at_source_changes(net, source, mark_column="vorab_geteilt")
        marked = [(r["element_nr"], r["vorab_geteilt"] if isinstance(r["vorab_geteilt"], str) else None)
                  for r in result.to_dict("records")]
        self.assertEqual(marked, [("44610041_45610001.01", "klasse:0:0"), ("44610041_45610001.01", "klasse:0:0"),
                                  ("44610041_44610042.01", None)])

    def test_parts_of_one_number_are_no_family(self):
        # 41540002_41530048.01: three lines with one number, of two classes; none of them is cut
        source = lines(rvn=[(E, line((0, 0), (80, 0))), (V, line((0, 50), (296, 50)))])
        net = gpd.GeoDataFrame({"element_nr": ["41540002_41530048.01"], "netz_quellen": [RVN], "radverkehrsnetz": [V],
                                "netz_quellen_teilweise": [None]},
                               geometry=[MultiLineString([line((0, 0), (80, 0)), line((0, 50), (296, 50))])], crs=CRS)
        result, _ = sc.split_at_source_changes(net, source, mark_column="vorab_geteilt")
        self.assertEqual(pieces(result), [(E, 80, False), (V, 296, False)])
        self.assertNotIn("vorab_geteilt", result.columns)

    def test_stretch_with_both_classes_at_an_end_is_no_cut(self):
        # 42530041_42530048.01 (Radergänzungsnetz, 111 m) runs its last 17 m along the Radvorrangnetz line
        # 42530048_42530044.02 (150 m) to the shared node 42530048: no cut 17 m before the node
        source = lines(rvn=[(E, line((0, 0), (111, 0))), (V, line((94, 0), (244, 0)))])
        net = network([("42530041_42530048.01", RVN, E, line((0, 0), (111, 0)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 0)
        self.assertEqual(pieces(result), [(E, 111, False)])

    def test_short_line_of_the_other_class_on_a_shared_stretch_is_cut(self):
        # Like Päwesiner Weg, but the Radergänzungsnetz line also runs over the 10.4 m of Radvorrangnetz
        source = lines(rvn=[(V, line((0, 0), (10.4, 0))), (E, line((0, 0), (276.4, 0)))])
        net = network([("31560027_31560015.02", RVN, E, line((0, 0), (276.4, 0)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 1)

    def test_cut_at_the_end_of_the_wfs_line(self):
        net = network([("44610041_45610001.01", RVN, V, line((0, 0), (370, 0)))])
        result, _ = sc.split_at_source_changes(net, self.lines)
        ends = sorted(round(g.geoms[0].coords[-1][0] - X0, 6) for g in result.geometry)
        self.assertEqual(ends, [116.0, 370.0])

    def test_short_run_at_a_junction_is_no_cut(self):
        # 8 m of a crossing Radvorrangnetz line at the end of a Radergänzungsnetz edge
        source = lines(rvn=[(V, line((-8, 0), (0, 0))), (E, line((0, 0), (300, 0)))])
        net = network([("a", RVN, V, line((-8, 0), (300, 0)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 0)
        self.assertEqual(pieces(result), [(E, 308, False)])

    def test_crossing_street_at_an_end_is_no_cut(self):
        # Zeppelinpark: the edge runs 20 m along the Radvorrangnetz of the Brunsbütteler Damm before it turns north
        source = lines(rvn=[(V, line((-200, 0), (300, 0))), (E, line((20, 0), (20, 400)))])
        net = network([("27570001_28560007.02", RVN, E, line((0, 0), (20, 0), (20, 400)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 0)
        self.assertEqual(pieces(result), [(E, 420, False)])
        self.assertEqual(len(sc.source_report(result, source).query("art == 'klasse'")), 0)

    def test_short_line_of_its_own_at_an_end_is_cut(self):
        # Päwesiner Weg 31560027_31560015.02: 10.4 m Radvorrangnetz before 266 m Radergänzungsnetz
        source = lines(rvn=[(V, line((0, 0), (10.4, 0))), (E, line((10.4, 0), (276.4, 0)))])
        net = network([("31560027_31560015.02", RVN, E, line((0, 0), (276.4, 0)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 1)
        self.assertEqual(pieces(result), [(V, 10, False), (E, 266, False)])

    def test_edge_of_another_source_keeps_no_class(self):
        # Tunnel Tiergarten: a Hauptstraßennetz line under the street of the Radverkehrsnetz
        net = network([("44540049_44550045.02", HSN, None, line((0, 0), (370, 0)))])
        result, cut = sc.split_at_source_changes(net, self.lines)
        self.assertEqual(cut, 0)
        self.assertEqual(pieces(result), [(None, 370, False)])

    def test_class_from_a_line_beside_the_edge(self):
        # Oberbaumstraße: the app kept the line of the Hauptstraßennetz, the WFS line lies 10 m beside it
        source = lines(rvn=[(E, line((0, 10), (200, 10)))])
        net = network([("b", f"{HSN};{RVN}", V, line((0, 0), (200, 0)))])
        result, changed = sc.set_source_attributes(net, source)
        self.assertEqual(changed, 1)
        self.assertEqual(pieces(result), [(E, 200, False)])
        report = sc.source_report(result, source)
        self.assertEqual(list(report["art"]), ["versatz"])

    def test_no_wfs_line_left_drops_the_source(self):
        net = network([("c", f"{HSN};{RVN}", E, line((0, 100), (200, 100)))])
        result, _ = sc.set_source_attributes(net, self.lines)
        self.assertEqual(list(result["netz_quellen"]), [HSN])
        self.assertIsNone(result["radverkehrsnetz"].iloc[0])


class RadschnellverbindungTest(unittest.TestCase):
    """Y-Trasse: the Radschnellverbindung is drawn beside the Radverkehrsnetz, 0 to 23 m away."""

    def test_on_top_of_the_radverkehrsnetz_within_15_m(self):
        source = lines(rvn=[(V, line((0, 0), (300, 0)))], rsv=[line((0, 10), (300, 10))])
        net = network([("d", RVN, V, line((0, 0), (300, 0)))])
        result, _ = sc.set_source_attributes(net, source)
        self.assertEqual(pieces(result), [(V, 300, True)])

    def test_less_than_half_on_the_edge(self):
        source = lines(rvn=[(V, line((0, 0), (300, 0)))], rsv=[line((0, 10), (120, 10))])
        net = network([("d", f"{RVN};{RSV}", V, line((0, 0), (300, 0)))])
        result, _ = sc.set_source_attributes(net, source)
        self.assertEqual(pieces(result), [(V, 300, False)])
        self.assertEqual(list(sc.source_report(result, source)["art"]), [])

    def test_other_edges_only_within_3_m(self):
        source = lines(rsv=[line((0, 10), (300, 10))])
        net = network([("e", HSN, None, line((0, 0), (300, 0)))])
        result, _ = sc.set_source_attributes(net, source)
        self.assertEqual(pieces(result), [(None, 300, False)])

    def test_a_radschnellverbindung_does_not_cut(self):
        source = lines(rvn=[(V, line((0, 0), (300, 0)))], rsv=[line((0, 0), (100, 0))])
        net = network([("f", f"{RVN};{RSV}", V, line((0, 0), (300, 0)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 0)
        # Before the numbering the Radschnellverbindung stays as it came (a line that differs there is not joined
        # at a point where only two lines meet); set_source_attributes measures it after the merges
        self.assertEqual(pieces(result), [(V, 300, True)])
        result, _ = sc.set_source_attributes(result, source)
        self.assertEqual(pieces(result), [(V, 300, False)])

    def test_the_cut_keeps_the_radschnellverbindung_it_came_with(self):
        source = lines(rvn=[(V, line((0, 0), (116, 0))), (E, line((116, 0), (370, 0)))])
        net = network([("g", f"{RVN};{RSV}", V, line((0, 0), (370, 0)))])
        result, cut = sc.split_at_source_changes(net, source)
        self.assertEqual(cut, 1)
        self.assertEqual(pieces(result), [(V, 116, True), (E, 254, True)])


class ReportTest(unittest.TestCase):

    def setUp(self):
        self.lines = lines(rvn=[(V, line((0, 0), (116, 0))), (E, line((116, 0), (370, 0)))])

    def test_exact_network_has_no_rows(self):
        net = network([("a", RVN, V, line((0, 0), (116, 0))), ("b", RVN, E, line((116, 0), (370, 0)))])
        self.assertEqual(len(sc.source_report(net, self.lines)), 0)

    def test_wrong_class_and_line_without_edge(self):
        net = network([("a", RVN, V, line((0, 0), (370, 0)))])
        report = sc.source_report(net, self.lines)
        self.assertEqual(sorted(report["art"]), ["klasse", "rvn_linie_ohne_kante"])
        row = report[report["art"] == "klasse"].iloc[0]
        self.assertEqual((row["vorrang_m"], row["ergaenzung_m"]), (116.0, 254.0))

    def test_end_laid_onto_its_node_is_no_row(self):
        # The edge runs on 20 m beyond the WFS line to its node
        net = network([("a", RVN, V, line((-20, 0), (116, 0))), ("b", RVN, E, line((116, 0), (370, 0)))])
        self.assertEqual(len(sc.source_report(net, self.lines)), 0)


class GeometryPriorityTest(unittest.TestCase):

    def test_remainder_beyond_the_line_of_higher_priority(self):
        covered = line((0, 0), (200, 0))
        lower = line((0, 2), (200, 2), (260, 2))
        result = mn._remainder_pieces(lower, covered)
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0].coords[0][0] - X0, 200.0, places=6)
        self.assertAlmostEqual(result[0].coords[-1][0] - X0, 260.0, places=6)

    def test_no_remainder_where_the_line_only_leaves_for_a_while(self):
        covered = line((0, 0), (300, 0))
        lower = line((0, 2), (100, 2), (150, 23), (200, 2), (300, 2))
        self.assertEqual(mn._remainder_pieces(lower, covered), [])

    def sources(self, rows):
        """rows: (element_nr, netz, LineString) -> source rows as from load_sources."""
        return gpd.GeoDataFrame({
            "element_nr": [r[0] for r in rows], "radverkehrsnetz": [V if r[1] == RVN else None for r in rows],
            "strassenname": [None] * len(rows), "strassenklasse": [None] * len(rows),
            "netz": [r[1] for r in rows], "element_nr_berechnet": [False] * len(rows),
        }, geometry=[r[2] for r in rows], crs=CRS)

    def test_line_with_a_remainder_is_numbered_as_a_piece(self):
        # 30630001_31620001.01: the Radverkehrsnetz has 308 m, the Hauptstraßennetz the same number for 2088 m
        result = mn.merge_by_element_nr(self.sources([
            ("30630001_31620001.01", RVN, line((0, 0), (308, 0))),
            ("30630001_31620001.01", HSN, line((0, 2), (308, 2), (2088, 2)))]))
        rows = {r["element_nr"] if isinstance(r["element_nr"], str) else None: r for r in result.to_dict("records")}
        self.assertEqual(round(rows["30630001_31620001.01"]["geometry"].length), 308)
        self.assertEqual(round(rows[None]["geometry"].length), 1780)
        # both are numbered as the one line of the Hauptstraßennetz would be
        self.assertEqual({r[mn.auto_nodes.PRESPLIT_COLUMN] for r in rows.values()}, {"rest:30630001_31620001.01"})

    def test_number_at_another_place_in_the_lower_source_is_no_piece(self):
        # Jülicher Straße: the Radschnellverbindungen carry the number of the neighbouring edge
        result = mn.merge_by_element_nr(self.sources([
            ("45580029_45580023.02", RVN, line((0, 0), (87, 0))),
            ("45580029_45580023.02", RSV, line((87, 0), (206, 0)))]))
        self.assertTrue(result[mn.auto_nodes.PRESPLIT_COLUMN].isna().all())

    def test_decided_pair_must_still_lie_on_each_other(self):
        # Cecilienstraße: the second number now names the piece after the first one
        self.assertFalse(mn.decided_pair_still_parallel(line((0, 0), (226, 0)), line((226, 0), (397, 0))))
        self.assertTrue(mn.decided_pair_still_parallel(line((0, 0), (226, 0)), line((0, 20), (180, 20))))


if __name__ == "__main__":
    unittest.main()
