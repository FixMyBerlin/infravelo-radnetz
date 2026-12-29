"""
Tests of the packages of build_maid.py, run from the repository root:

    .venv/bin/python osm-cleanup/width-2026-12/scripts/test_build_maid.py
"""

import json
import unittest

import build_maid


def task(task_id, bezirk):
    return {"type": "Feature", "properties": {"task_id": task_id, "bezirk": bezirk, "luecke_50m": False}}


class PackagesTest(unittest.TestCase):
    def ids_by_list(self, tasks, known):
        assigned = build_maid.assign_packages(tasks, known)
        return {
            header["list_id"]: [t["properties"]["task_id"] for t in package]
            for _, header, package, _ in build_maid.packages(tasks, assigned)
        }

    def test_known_task_keeps_its_package_when_the_bezirk_changes(self):
        lists = self.ids_by_list([task("way-1", "01"), task("way-2", "01")], {"way-1": 1})
        self.assertEqual(lists["rvn-width-2026-12-1"], ["way-1"])
        self.assertEqual(lists["rvn-width-2026-12-2"], ["way-2"])

    def test_known_task_keeps_its_package_with_an_unknown_bezirk(self):
        self.assertEqual(self.ids_by_list([task("way-1", "")], {"way-1": 3})["rvn-width-2026-12-3"], ["way-1"])

    def test_task_that_left_the_list_returns_to_its_package(self):
        assigned = build_maid.assign_packages([], {"way-1": 1})
        self.assertEqual(build_maid.assign_packages([task("way-1", "10")], assigned), {"way-1": 1})

    def test_new_task_without_a_package_stops(self):
        with self.assertRaises(SystemExit):
            build_maid.assign_packages([task("way-1", "99")], {})

    def test_every_task_of_the_lists_is_in_task_packages(self):
        known = build_maid.read_task_packages()
        for number, (slug, _, _) in enumerate(build_maid.PACKAGES, start=1):
            path = build_maid.TASK_PACKAGES.parent / "maid" / f"{build_maid.LIST_ID}-{number}-{slug}.json"
            for feature in json.loads(path.read_text())["features"]:
                self.assertEqual(known.get(feature["properties"]["task_id"]), number)


if __name__ == "__main__":
    unittest.main()
