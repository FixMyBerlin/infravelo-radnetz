#!/usr/bin/env python3
"""Tests for compare_app_input.py (the release gate), without bun and without the KV database."""

import json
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
    def test_new_open_and_gone_items_are_told_apart(self):
        result = gate.compare(report(sackgassen=[dead_end("k:1"), dead_end("k:2")]),
                              report(sackgassen=[dead_end("k:1"), dead_end("k:3")]), {}, {}, {})
        queue = result["queues"]["sackgassen"]
        self.assertEqual([[item["id"] for item in queue[key]] for key in ("neu", "schon_offen", "weg")],
                         [["k:2"], ["k:1"], ["k:3"]])

    def test_without_a_release_every_item_is_new(self):
        queue = gate.compare(report(sackgassen=[dead_end("k:1")]), None, {}, None, {})["queues"]["sackgassen"]
        self.assertEqual((len(queue["neu"]), queue["schon_offen"], queue["vorher"]), (1, [], None))

    def test_edges_and_point_counts_of_corrected_edges(self):
        result = gate.compare(report(), report(), {"a_b.01": 4, "n_e.01": 2}, {"a_b.01": 3, "o_ld.01": 2},
                              {**correction("a_b.01", 3), **correction("weg_x.01", 2)})
        self.assertEqual((result["kanten_neu"], result["kanten_weg"]), (["n_e.01"], ["o_ld.01"]))
        self.assertEqual(result["korrektur_stuetzpunkte"],
                         [{"ref": "a_b.01", "korrektur": 3, "vorher": 3, "jetzt": 4}])

    def test_a_correction_on_an_edge_merged_away_is_listed(self):
        # Parallele Kanten, zusammenlegen: the person merged weg_x.01 away, its correction is obsolete
        entries = [{"id": "berlin:parallel:pk-1", "data": {"kind": "parallel_check", "ergebnis": "zusammenlegen",
                                                          "kanten": ["ren:a_b.01", "ren:weg_x.01"]}}]
        result = gate.compare(report(), report(), {"a_b.01": 3}, {"a_b.01": 3, "weg_x.01": 2},
                              {**correction("a_b.01", 3), **correction("weg_x.01", 2)},
                              merged_away=kv_entries.merged_away_refs(entries))
        self.assertEqual(result["zusammengelegt"], [{"ref": "weg_x.01", "id": "id-weg_x.01"}])
        text = gate.report_markdown(result, {"path": "neu.json", "sha256": "0" * 64}, None)
        self.assertIn("Korrekturen auf zusammengelegten Kanten", text)

    def test_a_retired_correction_is_skipped(self):
        data = {"kind": "edge_correction", "kante": {"ref": "weg_x.01"}, "original_coordinates": [[0, 0]] * 2}
        entries = [{"id": "berlin:korrektur:weg_5fx.01", "data": {**data, "verworfen": True}},
                   {"id": "berlin:korrektur:a_5fb.01", "data": {**data, "kante": {"ref": "a_b.01"}}}]
        self.assertEqual(list(gate.active_corrections(entries)), ["a_b.01"])

    def test_report_names_every_queue(self):
        result = gate.compare(report(sackgassen=[dead_end("k:2")]), report(), {}, {}, {})
        text = gate.report_markdown(result, {"path": "neu.json", "sha256": "0" * 64}, None)
        for label in gate.QUEUES.values():
            self.assertIn(label, text)
        self.assertIn("Sackgasse k:2", text)


class OpenPointsTest(unittest.TestCase):
    def points(self, new, old, **kwargs):
        return "\n".join(gate.open_points(gate.compare(new, old, {}, {}, {}), **kwargs))

    def test_nothing_open(self):
        self.assertEqual(gate.open_points(gate.compare(report(), report(), {}, {}, {})), [])

    def test_the_text_says_what_the_app_shows(self):
        both = report(sackgassen=[dead_end("k:1")])
        already = self.points(both, both)
        self.assertIn("In der App schon offen", already)
        self.assertNotIn("Neu durch diesen Build", already)
        new = self.points(both, report())
        self.assertIn("erst nach Freigabe und Import zu sehen", new)
        self.assertIn("Sackgasse k:1", new)

    def test_long_lists_are_cut(self):
        text = self.points(report(sackgassen=[dead_end(f"k:{i}") for i in range(gate.MAX_LISTED + 5)]), report())
        self.assertIn("und 5 weitere", text)

    def test_conflicts_are_points(self):
        self.assertIn("knoten 1: 6 m", self.points(report(), report(), conflicts=["knoten 1: 6 m"]))


def lost_node(number):
    return {"id": f"v:{number}", "message": f"{number}: Trägerkante fehlt"}


class DoubtsTest(unittest.TestCase):
    def doubts(self, new, old, **kwargs):
        return "\n".join(gate.release_doubts(gate.compare(new, old, {}, {}, {}), **kwargs))

    def test_open_items_are_no_doubt(self):
        many = [dead_end(f"k:{i}") for i in range(50)]
        lost = [lost_node(i) for i in range(gate.MAX_LOST_ENTRIES)]
        self.assertEqual(self.doubts(report(sackgassen=many, luecken=many, pruefliste=lost), report()), "")

    def test_many_lost_entries_stop_the_release(self):
        lost = [lost_node(i) for i in range(gate.MAX_LOST_ENTRIES)]
        broken = {"id": "a", "ref": "a_b.01", "reason": "Ende 31 m weiter weg"}
        text = self.doubts(report(pruefliste=lost, korrekturen=[broken]), report())
        self.assertIn(f"{gate.MAX_LOST_ENTRIES + 1} Einträge", text)
        self.assertIn("a_b.01", text)
        # The same ones were lost before, or nothing is released yet to compare with
        self.assertEqual(self.doubts(report(pruefliste=lost * 2), report(pruefliste=lost * 2)), "")
        self.assertEqual(self.doubts(report(pruefliste=[lost_node(i) for i in range(20)]), None), "")

    def test_the_commit_of_another_person_stops_the_release(self):
        self.assertEqual(self.doubts(report(), report(), foreign_commit="Commit fehlt"), "Commit fehlt")

    def test_the_stop_says_what_to_do(self):
        text = gate.stopped_text(["12 Einträge"], "mitte", Path("a b.json"))
        for part in ("NICHT FREIGEGEBEN", "12 Einträge", "Ursache",
                     "--freigeben --gebiet mitte --export 'a b.json' --trotz-offener-punkte"):
            self.assertIn(part, text)


class OutcomeTest(unittest.TestCase):
    def text(self, new, **kwargs):
        return gate.outcome_text("berlin", "2026-12-22", "released/x.json", gate.compare(new, report(), {}, {}, {}), **kwargs)

    def test_the_log_names_the_decision_and_the_next_steps(self):
        text = self.text(report(sackgassen=[dead_end("k:1")]), nodes_changed=True,
                         conflicts=["edge_correction a_b.01: 31 m", "section_assignment weg@0-23: keine Teilkante"])
        for part in ("ERGEBNIS: FREIGEGEBEN", "IN DER APP SICHTBAR: NEIN", "obwohl im Netz noch etwas offen ist",
                     "released/x.json", "Sackgassen 1", "weg@0-23", "knotenpunkte_bewerten_stand.json", "Frag nicht"):
            self.assertIn(part, text)
        self.assertNotIn("a_b.01", text)  # the app shows it in its own queue
        self.assertNotIn("release_notice.py", text)

    def test_nothing_open(self):
        text = self.text(report(), notice=False, copied=False)
        self.assertLess(text.index("shared_release.py --gebiet berlin"), text.index("Mensch, in der App"))
        self.assertIn("nichts offen", text)
        self.assertNotIn("Tab „Aufgaben“", text)
        self.assertIn("release_notice.py", text)


class EntriesAndConflictsTest(unittest.TestCase):
    def test_empty_short_or_unreadable_entries(self):
        self.assertIn("Keine Einträge", gate.entry_problems(0, 884, [])[0])
        self.assertIn("Nur 700 Einträge", gate.entry_problems(700, 884, [])[0])
        self.assertEqual(gate.entry_problems(880, 884, []), [])
        self.assertEqual(gate.entry_problems(5, None, []), [])
        self.assertIn("berlin:x:1", gate.entry_problems(884, 884, ["berlin:x:1"])[0])

    def test_new_conflicts_of_hand_work(self):
        old = [{"art": "virtual_node", "eintrag_id": "", "ref": "0414", "grund": "3.0 m neben dem Knoten"}]
        new = [{"art": "virtual_node", "eintrag_id": "", "ref": "0414", "grund": "3.1 m neben dem Knoten"},
               {"art": "knoten", "eintrag_id": "", "ref": "27570001", "grund": "6.5 m"},
               {"art": "vorschlag", "eintrag_id": "", "ref": "P1", "grund": "noch nicht übernommen"}]
        self.assertEqual(gate.new_conflicts(new, old), ["knoten 27570001: 6.5 m"])
        self.assertEqual(gate.new_conflicts(new, None), [])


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

    def test_files_older_than_the_release_or_incomplete_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkouts = committed_repo(tmp)
            released = {"erzeugt_am": "2998-01-01T00:00:00+00:00", "freigegeben_von": "B"}
            self.assertEqual(gate.release_blockers("2999-01-01T00:00:00+00:00", checkouts, released), [])
            released["erzeugt_am"] = "2999-06-01T00:00:00+00:00"
            self.assertIn("älter als die freigegebene",
                          gate.release_blockers("2999-01-01T00:00:00+00:00", checkouts, released)[0])
            nodes = Path(tmp, "nodes.geojson")
            self.assertIn("fehlt", gate.release_blockers("2999-01-01T00:00:00+00:00", checkouts, outputs=[nodes])[0])
            nodes.write_text("{}")
            self.assertIn("älter als die Eingabedatei",
                          gate.release_blockers("2999-01-01T00:00:00+00:00", checkouts, outputs=[nodes])[0])

    def test_a_checkout_without_the_released_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            committed_repo(tmp)
            self.assertEqual(gate.missing_commit(None, tmp), (None, False))
            self.assertEqual(gate.missing_commit({"infravelo_radnetz": gate.git_head(tmp)}, tmp), (None, False))
            released = {"infravelo_radnetz": "1234567", "freigegeben_von": "B"}
            text, foreign = gate.missing_commit(released, tmp, user="A")
            self.assertTrue(foreign)
            self.assertIn("git pull", text)
            text, foreign = gate.missing_commit(released, tmp, user="B")
            self.assertFalse(foreign)
            self.assertIn("hält nichts auf", text)

    def test_the_release_writes_the_state_of_the_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes, state = Path(tmp, "knotenpunkte_bewerten.geojson"), Path(tmp, "stand.json")
            nodes.write_text(json.dumps({"features": [{}, {}], "metadata": {"stand": "ab", "generated_at": "t"}}))
            self.assertTrue(gate.write_nodes_state(nodes, state))
            self.assertEqual(json.loads(state.read_text()), {"stand": "ab", "generated_at": "t", "knoten": 2,
                                                             "datei": "knotenpunkte_bewerten.geojson"})
            self.assertFalse(gate.write_nodes_state(nodes, state))

    def run_release(self, tmp, publish, fetch=lambda *_: None):
        """release() for berlin with a stubbed shared state; returns what publish got and whether the state file exists"""
        self.notices = []
        new, conflicts = Path(tmp, "netzanpassungen_berlin.json"), Path(tmp, "korrekturen_konflikte.csv")
        nodes, state = Path(tmp, "knotenpunkte_bewerten.geojson"), Path(tmp, "stand.json")
        new.write_text(json.dumps({"erzeugt_am": "t"}))
        conflicts.write_text("art\n")
        nodes.write_text(json.dumps({"features": [], "metadata": {"stand": "ab", "generated_at": "t"}}))
        with mock.patch.multiple(gate, CONFLICTS_PATH=conflicts, NODES_PATH=nodes, NODES_STATE_PATH=state, ROOT=Path(tmp),
                                 APPS_DIR=Path(tmp)), \
                mock.patch.object(gate, "write_nodes_state", lambda: state.write_text("{}") and False), \
                mock.patch.multiple(gate.shared_release, publish=publish, fetch=fetch), \
                mock.patch.object(gate.release_notice, "publish", lambda *args: self.notices.append(args) or True):
            try:
                self.released = gate.release(new, "berlin", report(), ["offen"], {}, {"alt": 1}, "etag", None)
            finally:
                self.state_written = state.exists()

    def test_release_publishes_all_files_then_the_state_of_the_nodes(self):
        calls = []

        def failing_fetch(*_):
            raise SystemExit("S3")
        with tempfile.TemporaryDirectory() as tmp:
            self.run_release(tmp, lambda *args: calls.append(args), failing_fetch)  # a failed local copy is no error
        gebiet, files, details, previous, etag, _ = calls[0]
        self.assertEqual(set(files), {"netzanpassungen_berlin.json", "korrekturen_konflikte.csv",
                                      "knotenpunkte_bewerten.geojson"})
        self.assertEqual((gebiet, details["trotz_offener_punkte"], previous, etag),
                         ("berlin", ["offen"], {"alt": 1}, "etag"))
        self.assertTrue(self.state_written)
        self.assertEqual(self.released[1:], (False, True, False))
        self.assertEqual(self.notices, [("berlin", "t", details["freigegeben_am"])])

    def test_a_lost_race_leaves_the_state_of_the_nodes(self):
        def lost(*_):
            raise gate.s3_store.ChangedMeanwhile("k")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(gate.s3_store.ChangedMeanwhile):
                self.run_release(tmp, lost)
        self.assertFalse(self.state_written)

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
