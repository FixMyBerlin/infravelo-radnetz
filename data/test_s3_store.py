#!/usr/bin/env python3
"""Tests for s3_store.py, download_inputs.py and netzanpassungen/shared_release.py with a bucket in memory.

    .venv/bin/python data/test_s3_store.py
"""

import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.append(str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parent.parent / "netzanpassungen"))
import download_inputs  # noqa: E402
import s3_store  # noqa: E402
import shared_release  # noqa: E402


class S3Error(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    """The calls of the boto3 client the store uses, on a versioned bucket."""

    def __init__(self):
        self.objects = {}  # key → list of contents; the version id is the position
        self.puts = []

    def etag(self, key):
        return hashlib.md5(self.objects[key][-1]).hexdigest() if key in self.objects else None

    def get_object(self, Bucket, Key, VersionId=None):
        if Key not in self.objects:
            raise S3Error("NoSuchKey")
        version = -1 if VersionId is None else int(VersionId)
        return {"Body": io.BytesIO(self.objects[Key][version]), "ETag": self.etag(Key)}

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None, ContentType=None):
        if (IfMatch and IfMatch != self.etag(Key)) or (IfNoneMatch and Key in self.objects):
            raise S3Error("PreconditionFailed")
        self.objects.setdefault(Key, []).append(Body)
        self.puts.append(Key)
        return {"VersionId": str(len(self.objects[Key]) - 1)}


class S3Test(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.s3 = FakeS3()
        self.store = s3_store.Store(self.s3, "bucket")

    def file(self, name, text):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class StoreTest(S3Test):
    def test_fetch_gets_the_named_version_not_the_latest(self):
        path = self.file("a.txt", "one")
        first = self.store.upload(path, "statisch/a.txt")
        path.write_text("two")
        self.store.upload(path, "statisch/a.txt")
        self.store.fetch({path: first})
        self.assertEqual(path.read_text(), "one")

    def test_a_wrong_checksum_leaves_every_file_as_it_was(self):
        a, b = self.file("a", "new a"), self.file("b", "new b")
        info_a, info_b = self.store.upload(a, "a"), {**self.store.upload(b, "b"), "sha256": "0"}
        a.write_text("old a")
        with self.assertRaises(SystemExit):
            self.store.fetch({a: info_a, b: info_b})
        self.assertEqual(a.read_text(), "old a")

    def test_json_is_only_replaced_when_unchanged(self):
        self.store.write_json("m", {"n": 1}, None)
        _, etag = self.store.read_json("m")
        self.store.write_json("m", {"n": 2}, etag)
        for stale in (etag, None):
            with self.assertRaises(s3_store.ChangedMeanwhile):
                self.store.write_json("m", {"n": 3}, stale)
        self.assertEqual(self.store.read_json("m")[0], {"n": 2})
        self.assertEqual(self.store.read_json("none"), (None, None))

    def test_missing_settings_are_named(self):
        path = self.file(".env", "AWS_ACCESS_KEY_ID=secret-id\n# S3_BUCKET=x\n")
        with self.assertRaises(SystemExit) as raised:
            s3_store.read_env(path)
        self.assertIn("AWS_SECRET_ACCESS_KEY, S3_BUCKET", str(raised.exception))
        self.assertNotIn("secret-id", str(raised.exception))


class InputsTest(S3Test):
    def setUp(self):
        super().setUp()
        for name, value in (("ROOT", self.folder), ("MANIFEST_PATH", self.folder / "inputs.json"),
                            ("INPUT_FILES", ("data/a.txt", "data/b.txt")), ("MAPILLARY_FILES", ("data/b.txt",))):
            patcher = mock.patch.object(download_inputs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_upload_then_download_on_another_machine(self):
        path = self.file("data/a.txt", "one")
        download_inputs.upload(["data/a.txt"], self.store)
        download_inputs.upload(["data/a.txt"], self.store)
        self.assertEqual(self.s3.puts, ["statisch/data/a.txt"])  # unchanged: not uploaded again
        old_commit = (self.folder / "inputs.json").read_text()
        path.write_text("two")
        download_inputs.upload(["data/a.txt"], self.store)
        path.unlink()
        download_inputs.download(store=self.store)
        self.assertEqual(path.read_text(), "two")
        (self.folder / "inputs.json").write_text(old_commit)
        download_inputs.download(store=self.store)
        self.assertEqual(path.read_text(), "one")

    def test_unknown_or_unlisted_files_stop(self):
        with self.assertRaises(SystemExit):
            download_inputs.upload(["data/other.txt"], self.store)
        with self.assertRaises(SystemExit):
            download_inputs.download(store=self.store)


class SharedReleaseTest(S3Test):
    DETAILS = {"freigegeben_am": "2026-12-15", "freigegeben_von": "A"}

    def publish(self, files, previous, etag, folder):
        shared_release.publish("berlin", files, self.DETAILS, previous, etag, self.store)
        shared_release.fetch("berlin", self.store, self.folder / folder)

    def test_a_release_reaches_the_other_person(self):
        files = {"net.json": self.file("build/net.json", "1"), "nodes.json": self.file("build/nodes.json", "n")}
        self.assertEqual(shared_release.fetch("berlin", self.store, self.folder / "b"), (None, None))
        self.publish(files, None, None, "a")
        manifest, etag = shared_release.fetch("berlin", self.store, self.folder / "b")
        self.assertEqual((self.folder / "b" / "net.json").read_text(), "1")
        # The next release uploads only what changed, the manifest last
        files["net.json"].write_text("2")
        self.s3.puts.clear()
        self.publish(files, manifest, etag, "b")
        self.assertEqual(self.s3.puts, ["generiert/berlin/net.json", "generiert/berlin/manifest.json"])
        shared_release.fetch("berlin", self.store, self.folder / "a")
        self.assertEqual((self.folder / "a" / "net.json").read_text(), "2")

    def test_the_second_of_two_releases_at_once_stops_and_changes_nothing(self):
        files = {"net.json": self.file("build/net.json", "1")}
        self.publish(files, None, None, "a")
        manifest, etag = shared_release.fetch("berlin", self.store, self.folder / "b")
        files["net.json"].write_text("2")
        self.publish(files, manifest, etag, "a")
        files["net.json"].write_text("3")
        self.s3.puts.clear()
        with self.assertRaises(s3_store.ChangedMeanwhile):
            self.publish(files, manifest, etag, "b")
        self.assertEqual(self.s3.puts, [])

    def test_a_lost_answer_is_not_taken_for_another_release(self):
        files = {"net.json": self.file("build/net.json", "1")}
        put = self.s3.put_object

        def put_twice(**kwargs):
            put(**kwargs)
            return put(**kwargs)
        with mock.patch.object(self.s3, "put_object", put_twice):
            self.publish(files, None, None, "a")
        self.assertTrue((self.folder / "a" / "net.json").exists())

    def test_a_failed_upload_leaves_the_manifest(self):
        files = {"net.json": self.file("build/net.json", "1"), "nodes.json": self.file("build/nodes.json", "n")}
        self.publish(files, None, None, "a")
        manifest, etag = shared_release.fetch("berlin", self.store, self.folder / "a")
        for path in files.values():
            path.write_text("new")
        put = self.s3.put_object

        def fail_on_nodes(**kwargs):
            if kwargs["Key"].endswith("nodes.json"):
                raise S3Error("RequestTimeout")
            return put(**kwargs)
        with mock.patch.object(self.s3, "put_object", fail_on_nodes), self.assertRaises(SystemExit):
            self.publish(files, manifest, etag, "a")
        self.assertEqual(self.store.read_json(shared_release.manifest_key("berlin")), (manifest, etag))

    def test_readers_keep_the_old_state_until_the_manifest_is_replaced(self):
        files = {"net.json": self.file("build/net.json", "1")}
        self.publish(files, None, None, "a")
        self.store.upload(self.file("build/net.json", "half done"), "generiert/berlin/net.json")
        shared_release.fetch("berlin", self.store, self.folder / "b")
        self.assertEqual((self.folder / "b" / "net.json").read_text(), "1")
        self.assertEqual(json.loads((self.folder / "b" / "manifest.json").read_text())["gebiet"], "berlin")


if __name__ == "__main__":
    unittest.main()
