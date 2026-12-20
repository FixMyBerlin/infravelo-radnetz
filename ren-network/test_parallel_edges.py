#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test for two rules of step 1 with an invented network modelled on Berlin, 27570001 (Spandau):

1. Lines of different sources between the same two nodes that lie close together are one edge
   (merge_networks.merge_parallel_edges by the nodes the element_nr names, auto_nodes.merge_parallel_pieces by the end
   nodes after splitting). Lines of the same source stay separate.
2. A line end within a few metres of the official node its element_nr names ends on that node
   (auto_nodes.snap_ends_to_named_nodes) instead of creating a node proposal.

    .venv/bin/python ren-network/test_parallel_edges.py

Network (metres): official nodes 27570001 (0,0), 28560007 (0,800), 28570001 (270,0), 27570002 (-340,0).
Hauptstraßennetz: Am Zeppelinpark 27570001_28560007.02 (x=0), Brunsbütteler Damm 27570001_28570001.02 and
27570002_27570001.03 (y=0). Radverkehrsnetz with the older numbers .01: both lines start at (-10,1), 10 m before
27570001 on the Brunsbütteler Damm, and run 8 m and 1 m beside the Hauptstraßennetz.
"""

import sys
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiLineString, Point

sys.path.append(str(Path(__file__).resolve().parent))

import auto_nodes as an  # noqa: E402
import merge_networks as mn  # noqa: E402

X0, Y0 = 372949.0, 5822269.0
CRS = "EPSG:25833"
ID = "Knotenpunkt-ID"
RVN, HSN, RSV = "radverkehrsnetz", "hauptstrassennetz", "radschnellverbindungen"
EMPTY_2025 = gpd.GeoDataFrame({ID: []}, geometry=[], crs=CRS)


def line(*points):
    return LineString([(X0 + x, Y0 + y) for x, y in points])


def point(x, y):
    return Point(X0 + x, Y0 + y)


def official(**nodes):
    return gpd.GeoDataFrame({ID: list(nodes)}, geometry=[point(*xy) for xy in nodes.values()], crs=CRS)


def network(rows):
    """rows: (element_nr, source, strassenname, geometry) -> network as after merge_by_element_nr."""
    return gpd.GeoDataFrame({
        "element_nr": [r[0] for r in rows],
        "netz_quellen": [r[1] for r in rows],
        "radverkehrsnetz": [mn.RVN_ERGAENZUNG if r[1] == RVN else None for r in rows],
        "strassenname": [r[2] for r in rows],
        "strassenklasse": [None] * len(rows),
        "netz_quellen_teilweise": [None] * len(rows),
        "element_nr_berechnet": ["nein"] * len(rows),
    }, geometry=[MultiLineString([r[3]]) for r in rows], crs=CRS)


def spandau():
    nodes = official(**{"27570001": (0, 0), "28560007": (0, 800), "28570001": (270, 0), "27570002": (-340, 0)})
    net = network([
        ("27570001_28560007.02", HSN, "Am Zeppelinpark", line((0, 0), (0, 800))),
        ("27570001_28570001.02", HSN, "Brunsbütteler Damm", line((0, 0), (270, 0))),
        ("27570002_27570001.03", HSN, "Brunsbütteler Damm", line((-340, 0), (0, 0))),
        ("27570001_28560007.01", RVN, None, line((-10, 1), (8, 20), (8, 790))),
        ("27570001_28570001.01", RVN, None, line((-10, 1), (270, 1))),
    ])
    return net, nodes


def lines_of(net):
    return net.explode(index_parts=False).reset_index(drop=True)


class SpandauTest(unittest.TestCase):
    def test_without_the_rules_the_extra_lines_get_02_and_a_proposal_splits_the_street(self):
        net, nodes = spandau()
        result, proposals, _ = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, [], ID)
        # 5 lines -> 7: Brunsbütteler Damm 27570002_27570001.03 split at the proposal, and the Radverkehrsnetz line
        # 27570001_28570001.01 split at 27570001, where the Hauptstraßennetz edge .02 along it ends (overlap rule)
        self.assertEqual(len(result), 7)
        self.assertEqual(sorted(result["element_nr"])[:4], ["27570001_28560007.01", "27570001_28560007.02",
                                                             "27570001_28570001.02", "27570001_28570001.03"])
        # on_edge where the Radverkehrsnetz starts 10 m before 27570001, dead_end 12.8 m before 28560007
        proposals = proposals.set_index("art")
        self.assertEqual(sorted(proposals.index), ["dead_end", "on_edge"])
        self.assertEqual(proposals.loc["on_edge", "geteilte_element_nr"], "27570002_27570001.03")

    def test_with_the_rules_one_edge_per_stretch_and_no_proposal(self):
        net, nodes = spandau()
        net, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual(sorted((nr, node) for nr, node, _ in moved),
                         [("27570001_28560007.01", "27570001"), ("27570001_28560007.01", "28560007"),
                          ("27570001_28570001.01", "27570001")])
        detail = ["27570001_28560007.02", "27570001_28570001.02", "27570002_27570001.03"]
        net = mn.merge_parallel_edges(net, frozenset(detail))
        result, proposals, _ = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, detail, ID,
                                                  combine=mn.combine_parallel)

        self.assertEqual(len(proposals), 0)
        self.assertEqual(sorted(result["element_nr"]),
                         ["27570001_28560007.02", "27570001_28570001.02", "27570002_27570001.03"])
        # the merged edge keeps the number the Detailnetz has (.02), not the older Radverkehrsnetz one (.01)
        edge = result.set_index("element_nr").loc["27570001_28560007.02"]
        self.assertEqual(edge["netz_quellen"], f"{HSN};{RVN}")
        self.assertEqual(edge["strassenname"], "Am Zeppelinpark")
        self.assertEqual(edge["radverkehrsnetz"], mn.RVN_ERGAENZUNG)
        # geometry of the Radverkehrsnetz (priority, not more than 10 m shorter), now from node to node
        geometry = edge.geometry.geoms[0]
        self.assertEqual(geometry.coords[0], (X0, Y0))
        self.assertEqual(geometry.coords[-1], (X0, Y0 + 800))
        self.assertIn((X0 + 8, Y0 + 20), list(geometry.coords))
        self.assertTrue(pd.isna(edge["knoten_anfang"]) and pd.isna(edge["knoten_ende"]))


class ClassOfMergedEdgeTest(unittest.TestCase):
    """Network class radverkehrsnetz of an edge made of several lines: a Radverkehrsnetz line that covers the edge only
    partly (netz_quellen_teilweise) does not raise it. Modelled on Jülicher Straße (Berlin): the Radschnellverbindung
    45580023_46590005.02 (242 m) lies on the Ergänzungsnetz line 45580018_46580014.02. The Radverkehrsnetz of the Senate
    has a Radvorrangnetz line with the number 45580023_46590005.02, but only 118 m, elsewhere; merge_by_element_nr
    marks the Radverkehrsnetz as partial there and still gives that edge the class Radvorrangnetz."""

    def jülicher(self, partial_class=mn.RVN_VORRANG):
        nodes = official(**{"45580018": (0, 0), "46580014": (0, 242)})
        net = network([
            ("45580018_46580014.02", RVN, None, line((0, 0), (0, 242))),
            ("45580023_46590005.02", RSV, None, line((0, 0), (0, 242))),
        ])
        net["netz_quellen"] = [f"{RSV};{RVN}"] * 2
        net["radverkehrsnetz"] = [mn.RVN_ERGAENZUNG, partial_class]
        net["netz_quellen_teilweise"] = [None, RVN]
        return net, nodes

    def merged(self, net, nodes):
        detail = ["45580018_46580014.02"]
        result, _, _ = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, detail, ID, combine=mn.combine_parallel)
        return result

    def test_a_partly_covering_radvorrang_line_does_not_raise_the_class(self):
        result = self.merged(*self.jülicher())
        self.assertEqual(list(result["element_nr"]), ["45580018_46580014.02"])
        edge = result.iloc[0]
        self.assertEqual(edge["radverkehrsnetz"], mn.RVN_ERGAENZUNG)
        self.assertEqual(edge["netz_quellen"], f"{RSV};{RVN}")
        self.assertEqual(edge["netz_quellen_teilweise"], RVN)

    def test_a_fully_covering_radvorrang_line_still_wins_among_covering_rows(self):
        net, nodes = self.jülicher()
        net["netz_quellen_teilweise"] = [None, None]
        self.assertEqual(self.merged(net, nodes).iloc[0]["radverkehrsnetz"], mn.RVN_VORRANG)

    def test_without_a_class_of_a_covering_row_the_partial_class_is_used(self):
        net, nodes = self.jülicher()
        net["radverkehrsnetz"] = [None, mn.RVN_ERGAENZUNG]
        self.assertEqual(self.merged(net, nodes).iloc[0]["radverkehrsnetz"], mn.RVN_ERGAENZUNG)
        net["radverkehrsnetz"] = [None, None]
        self.assertTrue(pd.isna(self.merged(net, nodes).iloc[0]["radverkehrsnetz"]))

    def test_one_element_nr_with_two_classes_stays_radvorrangnetz(self):
        """Klemkestraße 44610041_45610001.01: the WFS has the number twice (Radvorrangnetz 116 m, Ergänzungsnetz 253 m).
        The merge keeps the higher class; the cut by class afterwards (source_cover.py) gives each piece its own."""
        sources = gpd.GeoDataFrame({
            "element_nr": ["44610041_45610001.01"] * 2,
            "radverkehrsnetz": [mn.RVN_VORRANG, mn.RVN_ERGAENZUNG],
            "strassenname": [None, None], "strassenklasse": [None, None],
            "netz": [RVN, RVN], "element_nr_berechnet": [False, False],
        }, geometry=[line((0, 0), (0, 116)), line((0, 116), (0, 369))], crs=CRS)
        result = mn.merge_by_element_nr(sources)
        self.assertEqual(list(result["radverkehrsnetz"]), [mn.RVN_VORRANG])


class NamedNodeTest(unittest.TestCase):
    def test_overshoot_is_cut_and_far_ends_stay(self):
        nodes = official(**{"1": (0, 0), "2": (200, 0)})
        net = network([("1_2.01", RVN, None, line((0, 0), (206, 0))),         # 6 m beyond node 2
                       ("1_2.02", RVN, None, line((0, 0), (100, 5), (180, 5)))])  # 20.6 m before node 2: too far
        moved_net, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual([(nr, node) for nr, node, _ in moved], [("1_2.01", "2")])
        self.assertEqual(list(moved_net.geometry.iloc[0].geoms[0].coords), [(X0, Y0), (X0 + 200, Y0)])
        self.assertTrue(moved_net.geometry.iloc[1].equals(net.geometry.iloc[1]))

    def test_end_on_a_2025_node_stays(self):
        nodes = official(**{"1": (0, 0), "2": (200, 0)})
        nodes_2025 = gpd.GeoDataFrame({ID: ["0004"]}, geometry=[point(190, 0)], crs=CRS)
        net = network([("1_2.01", RVN, None, line((0, 0), (190, 0)))])
        _, moved = an.snap_ends_to_named_nodes(net, nodes, ID, nodes_2025)
        self.assertEqual(moved, [])

    def test_ends_that_met_a_moved_end_follow_it(self):
        nodes = official(**{"1": (0, 0), "2": (200, 0), "3": (200, 300)})
        net = network([("1_2.01", RVN, None, line((0, 0), (192, 0))),
                       (None, RVN, None, line((192, 0), (200, 300)))])  # no number, met 1_2.01 8 m before node 2
        moved_net, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual(len(moved), 2)
        self.assertEqual(moved_net.geometry.iloc[1].geoms[0].coords[0], (X0 + 200, Y0))

    def test_a_junction_whose_lines_name_the_node_moves_from_farther(self):
        """Like 57420036 (Richterstraße): three Radverkehrsnetz lines that all name node N meet 17 m from it. A single
        end 17 m from its node stays (beyond NAMED_NODE_TOL_M)."""
        nodes = official(**{"N": (0, 0), "A": (-300, 17), "B": (300, 17), "C": (0, 300), "D": (0, -300)})
        net = network([("A_N.01", RVN, None, line((-300, 17), (0, 17))),
                       ("N_B.01", RVN, None, line((0, 17), (300, 17))),
                       ("N_C.01", RVN, None, line((0, 17), (0, 300))),
                       ("D_N.01", HSN, None, line((0, -300), (0, -17)))])  # alone, 17 m before N
        moved_net, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual(sorted(nr for nr, _, _ in moved), ["A_N.01", "N_B.01", "N_C.01"])
        for index in range(3):
            ends = moved_net.geometry.iloc[index].geoms[0].boundary.geoms
            self.assertTrue(any(end.equals(point(0, 0)) for end in ends))
        self.assertTrue(moved_net.geometry.iloc[3].equals(net.geometry.iloc[3]))

    def test_ends_that_meet_but_name_different_nodes_stay(self):
        """Moving each end to its own node would tear the junction apart."""
        nodes = official(**{"N": (0, 0), "K": (22, 0), "A": (11, 300), "B": (11, -300)})
        net = network([("A_N.01", RVN, None, line((11, 300), (11, 5))),
                       ("K_B.01", RVN, None, line((11, 5), (11, -300)))])
        _, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual(moved, [])

    def test_an_end_whose_extension_would_fold_the_line_stays(self):
        nodes = official(**{"N": (0, 0), "A": (-300, 1)})
        net = network([("A_N.01", RVN, None, line((-300, 1), (0, 1), (30, 1), (30, 10), (5, 10)))])
        moved_net, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual(moved, [])
        self.assertTrue(moved_net.geometry.iloc[0].is_simple)

    def test_a_junction_with_a_line_naming_another_node_stays(self):
        nodes = official(**{"N": (0, 0), "M": (0, 600), "A": (-300, 17), "B": (300, 17)})
        net = network([("A_N.01", RVN, None, line((-300, 17), (0, 17))),
                       ("N_B.01", RVN, None, line((0, 17), (300, 17))),
                       ("M_B.01", RVN, None, line((0, 17), (0, 600)))])
        _, moved = an.snap_ends_to_named_nodes(net, nodes, ID)
        self.assertEqual(moved, [])


class ParallelTest(unittest.TestCase):
    def test_same_source_stays_separate_and_far_lines_too(self):
        nodes = official(**{"1": (0, 0), "2": (200, 0)})
        net = network([("1_2.01", RVN, None, line((0, 0), (200, 0))),
                       ("1_2.02", RVN, None, line((0, 0), (100, 4), (200, 0))),     # same source: real parallel edge
                       ("1_2.03", HSN, "Weg", line((0, 0), (100, 40), (200, 0)))])  # 40 m away: separate
        merged = mn.merge_parallel_edges(net)
        self.assertEqual(sorted(merged["element_nr"]), ["1_2.01", "1_2.02", "1_2.03"])

    def test_the_same_line_twice_merges_even_from_one_source(self):
        """Like 39560026_39560027: a Radschnellverbindung line lies exactly on an edge that already includes it."""
        net = network([("1_2.01", f"{HSN};{RSV}", "Weg", line((0, 0), (200, 0))),
                       ("1_2.02", RSV, None, line((0, 0), (100, 1), (200, 0))),   # 1 m: the same line
                       ("1_2.03", RSV, None, line((0, 0), (100, 4), (200, 0)))])  # 4 m: a real parallel edge
        merged = mn.merge_parallel_edges(net).set_index("element_nr")
        self.assertEqual(sorted(merged.index), ["1_2.01", "1_2.03"])
        self.assertEqual(merged.loc["1_2.01", "netz_quellen"], f"{HSN};{RSV}")

    def test_two_detailnetz_numbers_stay_apart(self):
        """Two carriageways: each source has one, the Detailnetz has both numbers."""
        net = network([("1_2.01", RVN, None, line((0, 0), (200, 0))),
                       ("1_2.02", HSN, "Weg", line((0, 0), (100, 12), (200, 0)))])
        merged = mn.merge_parallel_edges(net, frozenset(["1_2.01", "1_2.02"]))
        self.assertEqual(sorted(merged["element_nr"]), ["1_2.01", "1_2.02"])

    def test_lines_do_not_chain_beyond_the_tolerance(self):
        """0, 14 and 28 m apart: the outer two are 28 m apart, so only one pair merges."""
        net = network([("1_2.01", RVN, None, line((0, 0), (100, 0), (200, 0))),
                       ("1_2.02", HSN, "Weg", line((0, 0), (100, 14), (200, 0))),
                       ("1_2.03", RSV, None, line((0, 0), (100, 28), (200, 0)))])
        merged = mn.merge_parallel_edges(net)
        self.assertEqual(len(merged), 2)

    def test_closest_pair_merges_and_keeps_the_lowest_number(self):
        nodes = official(**{"1": (0, 0), "2": (200, 0)})
        net = network([("1_2.03", RVN, None, line((0, 0), (100, 3), (200, 0))),
                       ("1_2.02", RVN, None, line((0, 0), (100, 12), (200, 0))),
                       ("1_2.01", HSN, "Weg", line((200, 0), (0, 0)))])  # digitised the other way
        merged = mn.merge_parallel_edges(net).set_index("element_nr")
        # the Hauptstraßennetz line joins the closer Radverkehrsnetz line only; .01 stays, .03 goes
        self.assertEqual(sorted(merged.index), ["1_2.01", "1_2.02"])
        edge = merged.loc["1_2.01"]
        self.assertEqual(edge["netz_quellen"], f"{HSN};{RVN}")
        coords = list(edge.geometry.geoms[0].coords)
        self.assertEqual(coords[1], (X0 + 100, Y0 + 3))           # Radverkehrsnetz geometry ...
        self.assertEqual(coords[0], (X0 + 200, Y0))               # ... in the direction of the number's line

    def test_pieces_between_two_2025_nodes_merge(self):
        """Like 0050_0021: a numbered Radverkehrsnetz line split at two 2025 nodes and a Radschnellverbindung without
        element_nr between them become one edge; a second Radverkehrsnetz line there stays separate."""
        nodes = official(**{"1": (0, 0), "2": (600, 0)})
        nodes_2025 = gpd.GeoDataFrame({ID: ["0050", "0021"]}, geometry=[point(100, 0), point(500, 0)], crs=CRS)
        net = network([("1_2.01", RVN, None, line((0, 0), (600, 0))),
                       (None, RSV, None, line((100, 0), (500, 0))),
                       (None, RVN, None, line((100, 0), (300, 3), (500, 0)))])
        result, proposals, report = an.snap_and_number(lines_of(net), nodes, nodes_2025, [], ID,
                                                       combine=mn.combine_parallel)
        middle = result[result["element_nr"].str.startswith("0050_0021")].set_index("element_nr")
        self.assertEqual(sorted(middle.index), ["0050_0021.01", "0050_0021.03"])
        self.assertEqual(middle.loc["0050_0021.01", "netz_quellen"], f"{RSV};{RVN}")
        self.assertEqual(middle.loc["0050_0021.01", "ursprung_element_nr"], "1_2.01")
        self.assertEqual(report["merged_parallel"], 1)
        self.assertEqual(len(proposals), 0)
        an.assert_unique(result)


class OverlapTest(unittest.TestCase):
    """Modelled on Berlin, Mönchmühler Straße (Blankenfelde): the Radverkehrsnetz has one line 45640033_45650003.01
    over the whole street, the Hauptstraßennetz two edges split at 45640175. Before the overlap rule both stayed,
    lying on each other."""

    def monchmuehler(self, crossing=False):
        nodes = official(**{"45640033": (0, 0), "45640175": (0, 106), "45650003": (0, 1494)})
        rows = [
            ("45640033_45650003.01", RVN, None, line((0, 0), (1, 700), (0, 1494))),
            ("45640033_45640175.01", HSN, "Mönchmühler Straße", line((0, 0), (0, 106))),
            ("45640175_45650003.01", HSN, "Mönchmühler Straße", line((0, 106), (0, 1494))),
        ]
        if crossing:
            # A street that ends at 45640175 from the side and does not run along: it must not split anything
            nodes = official(**{"45640033": (0, 0), "45640175": (0, 106), "45650003": (0, 1494), "1": (300, 106)})
            rows = [rows[0], ("1_45640175.01", HSN, "Querstraße", line((300, 106), (0, 106)))]
        return network(rows), nodes

    def test_the_covering_line_is_split_and_each_piece_merged(self):
        net, nodes = self.monchmuehler()
        result, _, _ = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, ["45640033_45640175.01",
                                          "45640175_45650003.01"], ID, combine=mn.combine_parallel)
        self.assertEqual(sorted(result["element_nr"]), ["45640033_45640175.01", "45640175_45650003.01"])
        for row in result.itertuples():
            self.assertEqual(row.netz_quellen, "hauptstrassennetz;radverkehrsnetz")
            self.assertEqual(row.radverkehrsnetz, "Radergänzungsnetz")
            self.assertEqual(row.strassenname, "Mönchmühler Straße")

    def test_a_crossing_street_does_not_split(self):
        net, nodes = self.monchmuehler(crossing=True)
        result, _, report = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, [], ID)
        self.assertEqual(report["overlap_splits"], 0)
        self.assertIn("45640033_45650003.01", set(result["element_nr"]))

    def test_an_edge_of_the_same_source_beside_it_does_not_split(self):
        nodes = official(**{"45640033": (0, 0), "45650003": (0, 1494), "2": (5, 200), "4": (5, 260)})
        net = network([("45640033_45650003.01", RVN, None, line((0, 0), (0, 1494))),
                       ("2_4.01", RVN, None, line((5, 200), (5, 260)))])
        _, _, report = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, [], ID)
        self.assertEqual(report["overlap_splits"], 0)

    def test_a_detailnetz_line_is_not_split(self):
        net, nodes = self.monchmuehler()
        _, _, report = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, ["45640033_45650003.01"], ID)
        self.assertEqual(report["overlap_splits"], 0)

    def test_an_edge_named_by_the_app_stays_whole(self):
        net, nodes = self.monchmuehler()
        _, _, report = an.snap_and_number(lines_of(net), nodes, EMPTY_2025, [], ID,
                                          app_refs=frozenset({"45640033_45650003.01"}))
        self.assertEqual(report["overlap_splits"], 0)
        self.assertEqual(report["overlap_skipped_app"], ["45640033_45650003.01"])


class DecidedMergeTest(unittest.TestCase):
    """Modelled on Berlin near 0174/0176 (Moabit): Radverkehrsnetz P388340-5822964_43570029.01 and
    Radschnellverbindung P388340-5822964_P388449-5822825.01 end 3 m apart, at a proposal the app accepted. The rule for
    parallel lines needs the same end nodes; a person decides „zusammenlegen“ in the app."""

    def pair(self):
        net = network([
            ("P388340-5822964_43570029.01", RVN, None, line((0, 0), (0, 174))),
            ("P388340-5822964_P388449-5822825.01", RSV, None, line((0, 0), (1, 100), (3, 177))),
        ])
        net["in_detailnetz"] = "nein"
        return net

    def entry(self, ergebnis="zusammenlegen", geloescht=False):
        return {"data": {"kind": "parallel_check", "ergebnis": ergebnis, "geloescht": geloescht,
                         "kanten": ["ren:P388340-5822964_43570029.01", "ren:P388340-5822964_P388449-5822825.01"]}}

    def test_a_decided_pair_becomes_one_edge(self):
        result = mn.merge_decided_pairs(self.pair(), mn.decided_merges([self.entry()]))
        self.assertEqual(list(result["element_nr"]), ["P388340-5822964_43570029.01"])
        self.assertEqual(result.iloc[0]["netz_quellen"], "radschnellverbindungen;radverkehrsnetz")

    def test_without_an_edge_to_keep_the_one_in_the_detailnetz_wins(self):
        """Oberbaumstraße 49520012_49520051.01 (Detailnetz, Hauptstraßennetz) and 49520011_49520051.01 (Radverkehrsnetz):
        the edge keeps the number, nodes and line it was decided on."""
        net = self.pair()
        net["netz_quellen"] = [HSN, RVN]
        net["in_detailnetz"] = ["ja", "nein"]
        result = mn.merge_decided_pairs(net, mn.decided_merges([self.entry()]))
        self.assertEqual(list(result["element_nr"]), ["P388340-5822964_43570029.01"])

    def test_the_edge_chosen_to_keep_wins(self):
        entry = self.entry()
        entry["data"]["behalten"] = "ren:P388340-5822964_P388449-5822825.01"
        pairs = mn.decided_merges([entry])
        self.assertEqual(pairs, [("P388340-5822964_43570029.01", "P388340-5822964_P388449-5822825.01",
                                  "P388340-5822964_P388449-5822825.01")])
        result = mn.merge_decided_pairs(self.pair(), pairs)
        self.assertEqual(list(result["element_nr"]), ["P388340-5822964_P388449-5822825.01"])
        self.assertEqual(result.iloc[0]["geometry"].length, self.pair().iloc[1]["geometry"].length)
        self.assertEqual(result.iloc[0]["netz_quellen"], "radschnellverbindungen;radverkehrsnetz")

    def test_an_edge_decided_away_twice_does_not_take_the_kept_one_along(self):
        """Mergenthalerring: the line too many (RVN, to the wrong node) lies on the line to keep (RSV) and, at its end,
        on a short edge; both pairs say „keep the other one“."""
        net = network([
            ("1_3.01", RVN, None, line((0, 0), (0, 200))),
            ("1_2.01", RSV, None, line((0, 0), (1, 170))),
            ("3_2.01", RVN, None, line((0, 200), (1, 170))),
        ])
        net["in_detailnetz"] = "nein"
        result = mn.merge_decided_pairs(net, [("1_3.01", "1_2.01", "1_2.01"), ("3_2.01", "1_3.01", "3_2.01")])
        self.assertEqual(sorted(result["element_nr"]), ["1_2.01", "3_2.01"])

    def test_valid_taken_back_or_missing_pairs_change_nothing(self):
        for entry in (self.entry("gueltig"), self.entry(geloescht=True)):
            self.assertEqual(len(mn.merge_decided_pairs(self.pair(), mn.decided_merges([entry]))), 2)
        self.assertEqual(len(mn.merge_decided_pairs(self.pair(), [("gibt_es.01", "nicht_da.01")])), 2)

    def test_the_owner_keeps_its_geometry_and_chained_pairs_merge(self):
        net = self.pair()
        net.loc[len(net)] = {**net.iloc[0].to_dict(), "element_nr": "P388340-5822964_43570029.02",
                             "netz_quellen": HSN, "geometry": MultiLineString([line((0, 0), (-2, 174))])}
        owner_line = net.iloc[0].geometry
        result = mn.merge_decided_pairs(net, [("P388340-5822964_P388449-5822825.01", "P388340-5822964_43570029.02"),
                                              ("P388340-5822964_43570029.02", "P388340-5822964_43570029.01")])
        self.assertEqual(list(result["element_nr"]), ["P388340-5822964_43570029.01"])
        self.assertTrue(result.iloc[0].geometry.equals(owner_line))

    def test_a_pair_to_merge_keeps_its_element_nr(self):
        self.assertIn("P388340-5822964_43570029.01", an.app_references([self.entry()]))
        self.assertNotIn("P388340-5822964_43570029.01", an.app_references([self.entry("gueltig")]))



class ReattachAfterMergeTest(unittest.TestCase):
    """Hellersdorf, node 58550028 (2026-12-01): „zusammenlegen“ of 58550016_58550039.01 and 58550028_58550039.01 kept
    the line of the first, 1.8 m beside node 58550028. 58550029_58550028.01 ended there and became a dead end in the
    app. Its end is laid onto the merged edge, so it stays connected."""

    def net(self, offset=1.8):
        net = network([
            ("58550016_58550039.01", RVN, None, line((0, 0), (0, 200))),
            ("58550028_58550039.01", HSN, None, line((offset, 80), (offset, 200))),
            ("58550029_58550028.01", HSN, None, line((60, 80), (offset, 80))),
        ])
        net["in_detailnetz"] = "nein"
        return net

    def test_the_third_edge_ends_on_the_merged_edge(self):
        log = []
        result = mn.merge_decided_pairs(self.net(), [("58550016_58550039.01", "58550028_58550039.01")], log=log)
        self.assertEqual(sorted(result["element_nr"]), ["58550016_58550039.01", "58550029_58550028.01"])
        third = result[result["element_nr"] == "58550029_58550028.01"].geometry.iloc[0].geoms[-1]
        owner = result[result["element_nr"] == "58550016_58550039.01"].geometry.iloc[0]
        self.assertLess(Point(third.coords[-1]).distance(owner), 1e-6)
        self.assertEqual([(r["regel"], r["knoten"]) for r in log], [("anschluss_nach_zusammenlegen", "58550028")])
        self.assertAlmostEqual(log[0]["abstand_m"], 1.8, places=6)

    def test_two_ends_at_the_node_stay(self):
        # Moabit P388449-5822825: two edges end at the node of the merged-away edge; they still meet each other
        net = self.net()
        net.loc[len(net)] = {**net.iloc[2].to_dict(), "element_nr": "58550028_58550099.01",
                             "geometry": MultiLineString([line((1.8, 80), (1.8, 40))])}
        log = []
        result = mn.merge_decided_pairs(net, [("58550016_58550039.01", "58550028_58550039.01")], log=log)
        self.assertEqual(log, [])
        third = result[result["element_nr"] == "58550029_58550028.01"].geometry.iloc[0].geoms[-1]
        self.assertAlmostEqual(third.coords[-1][0], X0 + 1.8)

    def test_up_to_the_corridor_is_laid_on(self):
        # Tegel P385169-5825568_41590031.01: 21.7 m from the edge that took the Radschnellverbindung line
        result = mn.merge_decided_pairs(self.net(offset=20), [("58550016_58550039.01", "58550028_58550039.01")])
        third = result[result["element_nr"] == "58550029_58550028.01"].geometry.iloc[0].geoms[-1]
        self.assertAlmostEqual(third.coords[-1][0], X0)

    def test_too_far_stays(self):
        result = mn.merge_decided_pairs(self.net(offset=30), [("58550016_58550039.01", "58550028_58550039.01")])
        third = result[result["element_nr"] == "58550029_58550028.01"].geometry.iloc[0].geoms[-1]
        self.assertAlmostEqual(third.coords[-1][0], X0 + 30)

if __name__ == "__main__":
    unittest.main()
