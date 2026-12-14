#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for kv_ratings.py and the check of merge_bewertungen.py with a fake HTTP layer (no network).

    .venv/bin/python knotenpunkte/test_kv_ratings.py
"""

import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402

import kv_ratings  # noqa: E402
import merge_bewertungen as mb  # noqa: E402


class FakeKv:
    """Answers like the KV API: pages of `items` with `next_cursor`, filtered by tag and updated_since (>=)."""

    def __init__(self, items):
        self.items = items
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        found = [item for item in self.items if query["tag"] in item["tags"]
                 and item["updated_at"] >= query.get("updated_since", "")]
        start = int(query.get("cursor", 0))
        end = start + int(query["limit"])
        return {"items": found[start:end], "next_cursor": str(end) if end < len(found) else None}


def entry(node_id, dataset="berlin", updated_at="2026-11-30T10:00:00.000Z", **data):
    record = {"KP_Nichtbetrachten": 0, "status": "complete", "created_by": "a", "created_at": updated_at,
              "updated_by": "a", "updated_at": updated_at, **data}
    return {"id": f"{dataset}:{node_id}", "data": record, "tags": [dataset], "version": 1, "updated_at": updated_at}


META = {"id": "_meta/berlin", "data": {"name": "berlin", "created_at": "2026-10-08"}, "tags": ["kp-project-meta"],
        "updated_at": "2026-10-08T00:00:00.000Z"}


class RatingsFromEntriesTest(unittest.TestCase):
    def test_reads_fields_and_defaults(self):
        rows = kv_ratings.ratings_from_entries([
            entry("40530022", KP_HVS=1, Furt_rot="teilweise", Kommentar="x"),
            {**entry("0012"), "data": {"status": "incomplete", "created_by": "a", "created_at": "t",
                                       "updated_by": "a", "updated_at": "t"}},
        ], "berlin")
        self.assertEqual(list(rows["node_id"]), ["40530022", "0012"])
        first, second = rows.iloc[0], rows.iloc[1]
        self.assertEqual((first["KP_HVS"], first["Furt_rot"], first["Kommentar"]), (1, "teilweise", "x"))
        # KP_Nichtbetrachten and qa default like in the app schema
        self.assertEqual((second["KP_Nichtbetrachten"], second["qa"], second["status"]), (0, "none", "incomplete"))

    def test_skips_meta_and_reports_unreadable(self):
        entries = [META, entry("1"), entry("2", status="fertig"), entry("3", KP_Nichtbetrachten=2),
                   entry("4", Mar_RVF_KP="viel"), entry("5", Kommentar=5), {**entry("6"), "id": "anderes:6"},
                   {**entry("7"), "data": None}]
        with self.assertLogs(level="WARNING") as logs:
            rows = kv_ratings.ratings_from_entries(entries, "berlin")
        self.assertEqual(list(rows["node_id"]), ["1"])
        self.assertIn("6 unreadable entries", logs.output[0])
        self.assertNotIn("_meta", logs.output[0])

    def test_bool_is_no_binary_value(self):
        self.assertIsNotNone(kv_ratings.problem({"status": "complete", "LSA_KP": True}))


class FetchTest(unittest.TestCase):
    def test_paginates_with_origin_of_the_app_and_returns_state(self):
        items = [META] + [entry(str(i), updated_at=f"2026-11-0{i}T00:00:00.000Z") for i in range(1, 6)]
        fake = FakeKv(items)
        sent = []

        def get(url, headers):
            sent.append(headers)
            return fake(url, headers)

        rows, state = kv_ratings.fetch_ratings("berlin", get_json=get, page_size=2)
        self.assertEqual(len(rows), 5)
        self.assertEqual(len(fake.calls), 3)
        self.assertTrue(fake.calls[0][0].startswith(
            "https://key-value-store.fixmycity.workers.dev/v1/projects/knotenpunkte/entries?"))
        self.assertEqual(state, {"dataset": "berlin", "entries": 5, "updated_at": "2026-11-05T00:00:00.000Z"})

    def test_get_json_sets_the_origin_of_the_knotenpunkt_app(self):
        seen = {}
        original = kv_ratings.kv_entries.http_get_json
        kv_ratings.kv_entries.http_get_json = lambda url, headers: seen.update(headers) or {}
        try:
            kv_ratings.get_json("https://x", {"Origin": "http://127.0.0.1:33480", "X-Api-Key": "k"})
        finally:
            kv_ratings.kv_entries.http_get_json = original
        self.assertEqual(seen["Origin"], "http://127.0.0.1:33479")

    def test_changes_since_counts_only_later_entries(self):
        state = {"dataset": "berlin", "entries": 2, "updated_at": "2026-11-30T10:00:00.000Z"}
        fake = FakeKv([entry("1"), entry("2", updated_at="2026-11-29T00:00:00.000Z"),
                       entry("3", updated_at="2026-12-01T08:00:00.000Z"),
                       entry("4", dataset="test-gebiet", updated_at="2026-12-01T08:00:00.000Z")])
        self.assertEqual(kv_ratings.changes_since(state, get_json=fake), ["berlin:3"])
        self.assertIn("updated_since=2026-11-30T10", fake.calls[0][0])


class MergeStatusTest(unittest.TestCase):
    def test_bewertungsstand(self):
        columns = [mb.NODE_ID, "bearbeitet_2025", "KP_HVS", "LSA_KP", "LSA_Konflikt", "ist_virtuell", *mb.RATED_COLUMNS]
        rows = [["1", "ja", 0, 0, None, 0, *[None] * 5, 0, None, None],      # rated in 2025
                ["0001", "ja", 0, 0, None, 1, *[None] * 7],                   # delivered 2025, never rated
                ["2", "nein", 0, 0, None, 0, *[None] * 7],                    # rated in the app
                ["3", "nein", 0, 0, None, 0, *[None] * 7]]                    # open
        nodes = pd.DataFrame(rows, columns=columns)
        nodes["KP_Nichtbetrachten"] = nodes["KP_Nichtbetrachten"].astype("Int64")
        ratings = pd.DataFrame([{"node_id": "2", "status": "complete", "KP_Nichtbetrachten": 1, "KP_HVS": 1,
                                 "LSA_KP": 0, "ist_virtuell": 0}]).set_index("node_id")
        merged = mb.merge(nodes, ratings)
        self.assertEqual(list(merged[mb.STATUS_COLUMN]), ["2025", "offen", "App", "offen"])
        self.assertEqual(merged.loc[2, "KP_Nichtbetrachten"], 1)

    def test_app_rating_replaces_2025_and_rates_never_rated_2025_nodes(self):
        columns = [mb.NODE_ID, "bearbeitet_2025", "KP_HVS", "LSA_KP", "LSA_Konflikt", "ist_virtuell", *mb.RATED_COLUMNS]
        nodes = pd.DataFrame([["1", "ja", 0, 0, None, 0, *["keine"] * 5, 0, "m", None],
                              ["0001", "ja", 0, 0, None, 1, *[None] * 7]], columns=columns)
        nodes["KP_Nichtbetrachten"] = nodes["KP_Nichtbetrachten"].astype("Int64")
        ratings = pd.DataFrame([{"node_id": "1", "status": "complete", "KP_Nichtbetrachten": 1},
                                {"node_id": "0001", "status": "complete", "KP_Nichtbetrachten": 0,
                                 "Furt_rot": "teilweise", "ist_virtuell": 1}]).set_index("node_id")
        merged = mb.merge(nodes, ratings)
        self.assertEqual(list(merged[mb.STATUS_COLUMN]), ["App", "App"])
        self.assertEqual(list(merged["KP_Nichtbetrachten"]), [1, 0])
        self.assertEqual(merged.loc[1, "Furt_rot"], "teilweise")

    def test_later_dataset_wins(self):
        berlin = pd.DataFrame([{"node_id": "1", "Furt_rot": "keine"},
                               {"node_id": "2", "Furt_rot": "keine"}]).set_index("node_id")
        check = pd.DataFrame([{"node_id": "2", "Furt_rot": "gänzlich"},
                              {"node_id": "3", "Furt_rot": "teilweise"}]).set_index("node_id")
        with self.assertLogs(level="WARNING") as logs:
            combined = mb.combine([("berlin", berlin), ("berlin-rvn-check", check)])
        self.assertEqual(combined["Furt_rot"].to_dict(), {"1": "keine", "2": "gänzlich", "3": "teilweise"})
        self.assertNotIn("dataset", combined.columns)
        self.assertIn("'2': 'berlin-rvn-check'", logs.output[0])

    def test_to_rate_includes_2025_nodes_without_rating(self):
        import build_knotenpunkte
        nodes = pd.DataFrame({"bearbeitet_2025": ["ja", "ja", "nein"], "KP_Nichtbetrachten": [0, None, None]})
        self.assertEqual(list(build_knotenpunkte.to_rate(nodes)), [False, True, True])


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        self.delivery, self.state, self.nodes = (folder / "abgabe.gpkg", folder / "abgabe_kv.json",
                                                 folder / "gesamt.gpkg")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, changed=None, datasets=("berlin", "berlin-rvn-check")):
        changed = changed or {}
        return mb.check(list(datasets), self.delivery, self.state, self.nodes,
                        changes=lambda state: list(changed.get(state["dataset"], [])))

    def write(self, nodes_mtime=1000, delivery_mtime=2000, datasets=("berlin", "berlin-rvn-check"), state=None):
        self.nodes.write_text("x")
        self.delivery.write_text("x")
        if state is None:
            state = {"datasets": [{"dataset": d, "entries": 1, "updated_at": "2026-11-30T10:00:00Z"} for d in datasets]}
        self.state.write_text(json.dumps(state))
        os.utime(self.nodes, (nodes_mtime, nodes_mtime))
        os.utime(self.delivery, (delivery_mtime, delivery_mtime))

    def test_without_delivery_a_merge_is_needed(self):
        self.assertEqual(self.check()[0], mb.MERGE_NEEDED)

    def test_newer_node_list_needs_a_merge(self):
        self.write(nodes_mtime=3000)
        self.assertEqual(self.check()[0], mb.MERGE_NEEDED)

    def test_other_dataset_needs_a_merge(self):
        self.write(datasets=("test-gebiet",))
        self.assertEqual(self.check()[0], mb.MERGE_NEEDED)

    def test_state_of_one_dataset_needs_a_merge_for_two(self):
        self.write(state={"dataset": "berlin", "entries": 1, "updated_at": "2026-11-30T10:00:00Z"})
        self.assertEqual(self.check()[0], mb.MERGE_NEEDED)
        self.assertEqual(self.check(datasets=("berlin",))[0], mb.CURRENT)

    def test_changed_ratings(self):
        self.write()
        code, message = self.check({"berlin": ["berlin:1"], "berlin-rvn-check": ["berlin-rvn-check:2"]})
        self.assertEqual(code, mb.KV_CHANGED)
        self.assertIn("2 Bewertungen", message)

    def test_current(self):
        self.write()
        self.assertEqual(self.check()[0], mb.CURRENT)


if __name__ == "__main__":
    unittest.main()
