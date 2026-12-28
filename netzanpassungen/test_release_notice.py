#!/usr/bin/env python3
"""Tests for release_notice.py with a local bare repo as the remote."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import release_notice  # noqa: E402

DAY1, DAY2, DAY3 = (f"2026-12-2{day}T17:44:48+00:00" for day in (1, 2, 3))


def git(path, *args):
    return subprocess.run(["git", *args], cwd=path, check=True, capture_output=True, text=True).stdout.strip()


class ReleaseNoticeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.remote, self.repo = Path(self.tmp.name, "remote.git"), Path(self.tmp.name, "repo")
        git(self.tmp.name, "init", "-q", "--bare", str(self.remote))
        git(self.tmp.name, "init", "-q", str(self.repo))
        git(self.repo, "config", "user.email", "t@example.org")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        (self.repo / "a.txt").write_text("a")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "not pushed")

    def state(self, gebiet):
        return json.loads(git(self.remote, "show", f"{release_notice.BRANCH}:netzanpassungen_{gebiet}.json"))

    def test_each_release_updates_only_its_area(self):
        for gebiet, built in (("berlin", DAY1), ("mitte", DAY2), ("berlin", DAY3)):
            self.assertTrue(release_notice.publish(gebiet, built, "x", path=self.repo))
        self.assertEqual(self.state("berlin"), {"gebiet": "berlin", "erzeugt_am": DAY3, "freigegeben_am": "x"})
        self.assertEqual(self.state("mitte")["erzeugt_am"], DAY2)
        self.assertEqual(git(self.remote, "rev-list", "--count", release_notice.BRANCH), "3")

    def test_an_older_release_never_replaces_a_newer_one(self):
        release_notice.publish("berlin", DAY3, "x", path=self.repo)
        self.assertTrue(release_notice.publish("berlin", DAY1, "y", path=self.repo))
        self.assertEqual(self.state("berlin")["erzeugt_am"], DAY3)

    def test_only_the_notice_is_pushed_and_the_checkout_stays(self):
        (self.repo / "a.txt").write_text("changed")
        head = git(self.repo, "rev-parse", "HEAD")
        release_notice.publish("berlin", DAY1, "x", path=self.repo)
        self.assertEqual(git(self.remote, "ls-tree", "--name-only", release_notice.BRANCH), "netzanpassungen_berlin.json")
        self.assertEqual(git(self.remote, "for-each-ref", "--format=%(refname:short)"), release_notice.BRANCH)
        self.assertEqual((git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--short")), (head, "M a.txt"))

    def test_a_failed_push_is_only_a_warning(self):
        git(self.repo, "remote", "set-url", "origin", str(Path(self.tmp.name, "missing")))
        with self.assertLogs(level="WARNING"):
            self.assertFalse(release_notice.publish("berlin", DAY1, "x", path=self.repo))


if __name__ == "__main__":
    unittest.main()
