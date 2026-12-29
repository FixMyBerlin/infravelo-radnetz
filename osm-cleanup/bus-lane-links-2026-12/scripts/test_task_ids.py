"""Run: .venv/bin/python osm-cleanup/bus-lane-links-2026-12/scripts/test_task_ids.py"""

import unittest

from task_ids import AmbiguousIds, assign


def place(node, side, x, bearing=90, ende="start", strasse="A-Straße", y=0):
    return {"node": node, "side": side, "x": x, "y": y, "bearing": bearing, "ende": ende, "strasse": strasse}


def known(task_id, x, **kwargs):
    return {**place(0, "", x, **kwargs), "task_id": task_id}


class TaskIds(unittest.TestCase):
    def test_unchanged(self):
        self.assertEqual(assign([place(1, "right", 0)], [known("node-1-right", 0)]), (["node-1-right"], []))

    def test_end_moved_to_another_node(self):
        self.assertEqual(assign([place(9, "right", 15)], [known("node-1-right", 0)])[0], ["node-1-right"])

    def test_way_reversed(self):
        self.assertEqual(assign([place(1, "left", 0)], [known("node-1-right", 0)])[0], ["node-1-right"])

    def test_way_reversed_with_a_task_on_both_sides(self):
        rows = [known("node-1-right", 0), known("node-1-left", 0, bearing=270, ende="end")]
        found = [place(1, "right", 0, bearing=270, ende="end"), place(1, "left", 0)]
        self.assertEqual(assign(found, rows)[0], ["node-1-left", "node-1-right"])

    def test_id_of_another_place_is_not_reused(self):
        found = [place(1, "right", 0, strasse="B-Straße")]
        self.assertEqual(assign(found, [known("node-1-right", 0)])[0], ["node-1-right-2"])

    def test_new_place_keeps_the_others(self):
        found = [place(5, "right", 500), place(1, "right", 0)]
        self.assertEqual(assign(found, [known("node-1-right", 0)])[0], ["node-5-right", "node-1-right"])

    def test_moved_too_far_is_new_and_reported(self):
        ids, notes = assign([place(9, "right", 60)], [known("node-1-right", 0)])
        self.assertEqual(ids, ["node-9-right"])
        self.assertEqual(len(notes), 1)

    def test_bearing_wraps_around_north(self):
        self.assertEqual(assign([place(9, "right", 5, bearing=350)], [known("node-1-right", 0, bearing=10)])[0], ["node-1-right"])

    def test_ambiguous_stops(self):
        with self.assertRaises(AmbiguousIds):
            assign([place(9, "right", 10)], [known("node-1-right", 0), known("node-2-right", 18)])
        with self.assertRaises(AmbiguousIds):
            assign([place(8, "right", 5), place(9, "right", 10)], [known("node-1-right", 0)])

    def test_exact_match_wins_over_a_near_one(self):
        rows = [known("node-1-right", 0), known("node-2-right", 15)]
        self.assertEqual(assign([place(1, "right", 0), place(2, "right", 15)], rows)[0], ["node-1-right", "node-2-right"])


if __name__ == "__main__":
    unittest.main()
