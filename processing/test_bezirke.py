# -*- coding: utf-8 -*-
"""Tests for helpers/bezirke.py and a guard that no code file keeps its own list of districts."""

import re
import subprocess
import unittest
from pathlib import Path

from helpers import bezirke

REPO = Path(__file__).resolve().parent.parent
# A list of districts in code: two district names close together (a dict, a list)
NAME = r"Charlottenburg-Wilmersdorf|Friedrichshain-Kreuzberg|Steglitz-Zehlendorf|Tempelhof-Schöneberg|Treptow-Köpenick|Marzahn-Hellersdorf"
LIST = re.compile(rf"({NAME})[\s\S]{{0,200}}({NAME})")


class TestTable(unittest.TestCase):
    def test_twelve_districts_in_two_deliveries(self):
        self.assertEqual(len(bezirke.names()), 12)
        self.assertEqual(bezirke.names()["08"], "Neukölln")
        self.assertEqual(sorted(bezirke.bezirksnummern(2)), ["04", "05", "06", "07", "08", "09"])
        self.assertEqual(bezirke.abgabe_nr(12), 3)
        self.assertEqual(bezirke.abgabe_nr("008"), 2)
        self.assertEqual(set(bezirke.abgaben()), {2, 3})


class TestNoOtherList(unittest.TestCase):
    def test_code_reads_the_districts_from_the_geopackage(self):
        files = subprocess.run(["git", "-C", str(REPO), "ls-files", "*.py", "*.ts", "*.sh"],
                               capture_output=True, text=True, check=True).stdout.split()
        found = [f for f in files if "test" not in Path(f).name and LIST.search((REPO / f).read_text())]
        self.assertEqual(found, [], "Read the districts from data/Berlin Bezirke.gpkg (helpers/bezirke.py, "
                                    "osm-cleanup/qa-tools/lib/districts.ts) instead of a list in code")


if __name__ == "__main__":
    unittest.main()
