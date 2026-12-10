#!/usr/bin/env python3
"""Tests for compare_app_input.py (the release gate), without bun and without the KV database."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parent))
import compare_app_input as gate  # noqa: E402
import kv_entries  # noqa: E402


def report(**queues):
    return {"queues": {queue: queues.get(queue, []) for queue in gate.QUEUES}}


def dead_end(node, edge="ren:a_b.01", other="ren:c_d.01"):
    return {"id": node, "edge": edge, "other": other, "distance_m": 1.8, "lngLat": [13.5, 52.5]}


def correction(ref, points):
    return {ref: (f"id-{ref}", {"kind": "edge_correction", "kante": {"ref": ref},
                               "original_coordinates": [[0, 0]] * points})}


class CompareTest(unittest.TestCase):
    def test_a_new_dead_end_is_an_error(self):
        result = gate.compare(report(sackgassen=[dead_end("k:1"), dead_end("k:2")]), report(sackgassen=[dead_end("k:1")]),
                              {}, {}, {})
        self.assertEqual([item["id"] for item in result["fehler"]], ["k:2"])
        self.assertEqual([item["id"] for item in result["queues"]["sackgassen"]["neu"]], ["k:2"])

    def test_an_accepted_dead_end_is_no_error(self):
        result = gate.compare(report(sackgassen=[dead_end("k:2")]), report(), {}, {}, {},
                              accepted=["sackgassen:k:2"])
        self.assertEqual((result["fehler"], [item["id"] for item in result["akzeptiert"]]), ([], ["k:2"]))

    def test_gone_items_are_listed_not_errors(self):
        result = gate.compare(report(), report(sackgassen=[dead_end("k:1")], netz=[{"id": "P1"}]), {}, {}, {})
        self.assertEqual(result["fehler"], [])
        self.assertEqual(len(result["queues"]["netz"]["weg"]), 1)

    def test_a_correction_problem_is_always_an_error(self):
        problem = {"id": "c1", "ref": "a_b.01", "element_nr": "a_b.01", "reason": "hat 3 statt 4 Stützpunkte"}
        for old in (report(korrekturen=[problem]), None):
            result = gate.compare(report(korrekturen=[problem]), old, {"a_b.01": 3}, None, {})
            self.assertEqual([item["id"] for item in result["fehler"]], ["c1"])

    def test_first_release_lists_dead_ends_without_error(self):
        result = gate.compare(report(sackgassen=[dead_end("k:1")]), None, {}, None, {})
        self.assertEqual(result["fehler"], [])
        self.assertEqual(result["queues"]["sackgassen"]["vorher"], None)

    def test_edges_and_point_counts_of_corrected_edges(self):
        result = gate.compare(report(), report(), {"a_b.01": 4, "n_e.01": 2}, {"a_b.01": 3, "o_ld.01": 2},
                              {**correction("a_b.01", 3), **correction("weg_x.01", 2)})
        self.assertEqual((result["kanten_neu"], result["kanten_weg"]), (["n_e.01"], ["o_ld.01"]))
        self.assertEqual(result["korrektur_stuetzpunkte"],
                         [{"ref": "a_b.01", "korrektur": 3, "vorher": 3, "jetzt": 4}])
        # A corrected edge missing in the new file is an error
        self.assertEqual([item["id"] for item in result["fehler"]], ["id-weg_x.01"])
        self.assertTrue(result["fehler"][0]["text"].startswith("[korrekturen:id-weg_x.01]"))

    def test_a_correction_on_an_edge_merged_away_is_no_error(self):
        # Parallele Kanten, zusammenlegen: the person merged weg_x.01 away, its correction is obsolete
        entries = [{"id": "berlin:parallel:pk-1", "data": {"kind": "parallel_check", "ergebnis": "zusammenlegen",
                                                          "kanten": ["ren:a_b.01", "ren:weg_x.01"]}}]
        result = gate.compare(report(), report(), {"a_b.01": 3}, {"a_b.01": 3, "weg_x.01": 2},
                              {**correction("a_b.01", 3), **correction("weg_x.01", 2)},
                              merged_away=kv_entries.merged_away_refs(entries))
        self.assertEqual(result["fehler"], [])
        self.assertEqual(result["zusammengelegt"], [{"ref": "weg_x.01", "id": "id-weg_x.01"}])
        text = gate.report_markdown(result, {"path": "neu.json", "sha256": "0" * 64}, None)
        self.assertIn("Korrekturen auf zusammengelegten Kanten", text)

    def test_a_retired_correction_is_skipped(self):
        data = {"kind": "edge_correction", "kante": {"ref": "weg_x.01"}, "original_coordinates": [[0, 0]] * 2}
        entries = [{"id": "berlin:korrektur:weg_5fx.01", "data": {**data, "verworfen": True}},
                   {"id": "berlin:korrektur:a_5fb.01", "data": {**data, "kante": {"ref": "a_b.01"}}}]
        self.assertEqual(list(gate.active_corrections(entries)), ["a_b.01"])

    def test_a_queue_only_the_old_release_has_is_ignored(self):
        # queues.json of the last release still has `bruecken` (removed 2026-12-10); the new report has no such key
        old = report(sackgassen=[dead_end("k:1")])
        old["queues"]["bruecken"] = [{"id": "k:9"}]
        result = gate.compare(report(sackgassen=[dead_end("k:1")]), old, {}, {}, {})
        self.assertEqual(result["fehler"], [])
        self.assertNotIn("bruecken", result["queues"])
        self.assertNotIn("Brücken und Tunnel", gate.report_markdown(result, {"path": "neu.json", "sha256": "0" * 64}, None))

    def test_report_names_every_queue(self):
        result = gate.compare(report(sackgassen=[dead_end("k:2")]), report(), {}, {}, {})
        text = gate.report_markdown(result, {"path": "neu.json", "sha256": "0" * 64}, None)
        for label in gate.QUEUES.values():
            self.assertIn(label, text)
        self.assertIn("Sackgasse k:2", text)


class EntriesAndConflictsTest(unittest.TestCase):
    def test_empty_short_or_unreadable_entries(self):
        self.assertEqual([k for k, _ in gate.entry_problems(0, 884, [])], ["eintraege:0"])
        self.assertEqual([k for k, _ in gate.entry_problems(700, 884, [])], ["eintraege:700"])
        self.assertEqual(gate.entry_problems(880, 884, []), [])
        self.assertEqual(gate.entry_problems(5, None, []), [])
        self.assertEqual([k for k, _ in gate.entry_problems(884, 884, ["berlin:x:1"])], ["eintraege:berlin:x:1"])

    def test_entry_errors_block_unless_accepted(self):
        extra = gate.entry_problems(0, 884, [])
        self.assertEqual(len(gate.compare(report(), report(), {}, {}, {}, extra=extra)["fehler"]), 1)
        self.assertEqual(gate.compare(report(), report(), {}, {}, {}, ["eintraege:0"], extra)["fehler"], [])

    def test_new_conflicts_of_hand_work_block(self):
        old = [{"art": "virtual_node", "eintrag_id": "", "ref": "0414", "grund": "3.0 m neben dem Knoten"}]
        new = [{"art": "virtual_node", "eintrag_id": "", "ref": "0414", "grund": "3.1 m neben dem Knoten"},
               {"art": "knoten", "eintrag_id": "", "ref": "27570001", "grund": "6.5 m"},
               {"art": "vorschlag", "eintrag_id": "", "ref": "P1", "grund": "noch nicht übernommen"}]
        problems = gate.conflict_problems(new, old)
        self.assertEqual([k for k, _ in problems], ["konflikte:knoten||27570001"])
        self.assertEqual(gate.conflict_problems(new, None), [])

    def test_conflicts_of_the_removed_bridge_check_do_not_block(self):
        new = [{"art": "bridge_check", "eintrag_id": "berlin:bauwerk:bw-1", "ref": "k:1", "grund": "Kante fehlt"}]
        self.assertEqual(gate.conflict_problems(new, []), [])

    def test_error_text_names_the_key(self):
        result = gate.compare(report(sackgassen=[dead_end("k:2")]), report(), {}, {}, {})
        self.assertTrue(result["fehler"][0]["text"].startswith("[sackgassen:k:2] "))


def committed_repo(tmp):
    """A git repo in `tmp` with code/a.py committed; its checkouts list for the gate."""
    run = lambda *args: subprocess.run(["git", *args], cwd=tmp, check=True, capture_output=True)
    run("init", "-q")
    run("config", "user.email", "t@example.org")
    run("config", "user.name", "t")
    Path(tmp, "code").mkdir()
    Path(tmp, "code", "a.py").write_text("x = 1\n")
    run("add", ".")
    run("commit", "-q", "-m", "a")
    return [("infravelo-radnetz", Path(tmp), ["code"])]


class ReleaseBlockersTest(unittest.TestCase):
    def test_dirty_code_or_an_old_file_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkouts = committed_repo(tmp)
            self.assertEqual(gate.release_blockers("2999-01-01T00:00:00+00:00", checkouts), [])
            self.assertIn("älter", gate.release_blockers("2000-01-01T00:00:00+00:00", checkouts)[0])
            Path(tmp, "code", "a.py").write_text("x = 2\n")
            Path(tmp, "other.txt").write_text("not code")
            blockers = gate.release_blockers("2999-01-01T00:00:00+00:00", checkouts)
            self.assertEqual(len(blockers), 1)
            self.assertIn("code/a.py", blockers[0])
            self.assertNotIn("other.txt", blockers[0])

    def test_precheck_needs_the_app_script_and_clean_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkouts = committed_repo(tmp)
            missing = gate.precheck_problems(checkouts, apps_dir=Path(tmp, "no-app"))
            self.assertEqual(len(missing), 1)
            self.assertIn("queue-report.ts fehlt", missing[0])
            script = Path(tmp) / gate.QUEUE_SCRIPT
            script.parent.mkdir(parents=True)
            script.write_text("")
            with mock.patch.object(gate.shutil, "which", return_value="/usr/bin/bun"):
                self.assertEqual(gate.precheck_problems(checkouts, apps_dir=Path(tmp)), [])
                Path(tmp, "code", "a.py").write_text("x = 2\n")
                problems = gate.precheck_problems(checkouts, apps_dir=Path(tmp))
            self.assertEqual(problems, ["infravelo-radnetz: nicht committet: code/a.py"])
            with mock.patch.object(gate.shutil, "which", return_value=None):
                self.assertIn("bun", gate.precheck_problems(checkouts, apps_dir=Path(tmp))[0])


if __name__ == "__main__":
    unittest.main()
