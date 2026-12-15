#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test for kv_entries.py with a fake HTTP layer (no network).

    .venv/bin/python netzanpassungen/test_kv_entries.py
"""

import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

import kv_entries  # noqa: E402


class FakeKv:
    """Answers like the KV API: pages of `items` with `next_cursor`, filtered by tag."""

    def __init__(self, items, page_size):
        self.items = items
        self.page_size = page_size
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        tagged = [item for item in self.items if query["tag"] in item["tags"]]
        start = int(query.get("cursor", 0))
        end = start + int(query["limit"])
        return {"items": tagged[start:end], "next_cursor": str(end) if end < len(tagged) else None}


def entry(index, gebiet="berlin", kind="edge_correction"):
    return {"id": f"{gebiet}:x:{index}", "data": {"kind": kind}, "tags": [gebiet, "x"],
            "created_by": "a", "updated_by": "a", "created_at": "2026-11-19T10:00:00Z", "updated_at": "2026-11-19T10:00:00Z"}


class KvEntriesTest(unittest.TestCase):
    def test_paginates_until_no_cursor(self):
        items = [entry(i) for i in range(7)] + [entry(9, gebiet="neukoelln")]
        fake = FakeKv(items, page_size=3)
        result = kv_entries.fetch_entries("berlin", get_json=fake, page_size=3)
        self.assertEqual([e["id"] for e in result["entries"]], [f"berlin:x:{i}" for i in range(7)])
        self.assertEqual(len(fake.calls), 3)
        self.assertEqual(result["gebiet"], "berlin")
        self.assertTrue(result["exported_at"])

    def test_url_and_headers(self):
        fake = FakeKv([entry(1)], page_size=500)
        kv_entries.fetch_entries("berlin", get_json=fake)
        url, headers = fake.calls[0]
        self.assertTrue(url.startswith("https://key-value-store.fixmycity.workers.dev/v1/projects/netzanpassungen/entries?"))
        self.assertIn("tag=berlin", url)
        self.assertNotIn("cursor=", url)
        self.assertEqual(headers["X-Api-Key"], kv_entries.KV_API_KEY)
        self.assertEqual(headers["Origin"], "http://127.0.0.1:33480")

    def test_second_page_sends_cursor(self):
        fake = FakeKv([entry(i) for i in range(4)], page_size=2)
        kv_entries.fetch_entries("berlin", get_json=fake, page_size=2)
        self.assertIn("cursor=2", fake.calls[1][0])

    def test_reads_the_entries_of_every_kind_tag_of_the_area(self):
        def tagged(index, kind, tag):
            return {**entry(index, kind=kind), "id": f"berlin:{tag}:{index}", "tags": ["berlin", tag]}
        items = [tagged(1, "route_check", "routenpruefung"), tagged(2, "dead_end_check", "sackgasse"),
                 {**tagged(3, "dead_end_check", "sackgasse"), "tags": ["neukoelln", "sackgasse"]}]
        result = kv_entries.fetch_entries("berlin", get_json=FakeKv(items, 500))
        self.assertEqual([(e["id"], e["data"]["kind"]) for e in result["entries"]],
                         [("berlin:routenpruefung:1", "route_check"), ("berlin:sackgasse:2", "dead_end_check")])

    def test_empty_area(self):
        result = kv_entries.fetch_entries("leer", get_json=FakeKv([entry(1)], 500))
        self.assertEqual(result["entries"], [])

    def test_imported_input_of_the_area(self):
        def record(gebiet, erzeugt_am):
            return {"id": f"eingabedatei:{gebiet}", "tags": ["eingabedatei"],
                    "data": {"kind": "input_file", "gebiet": gebiet, "erzeugt_am": erzeugt_am}}
        fake = FakeKv([record("neukoelln", "a"), record("berlin", "b")], 500)
        self.assertEqual(kv_entries.imported_input("berlin", get_json=fake), "b")
        self.assertIsNone(kv_entries.imported_input("leer", get_json=fake))


if __name__ == "__main__":
    unittest.main()
