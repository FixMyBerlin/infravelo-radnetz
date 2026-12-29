"""Add the ignored tasks of a Maid list to false_positives.csv (Berlin, December 2026).

Usage (from the project root):
  .venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/add_false_positives.py <ignored.json>...

In the lists, "Nein" (no median) and "Das Tag stimmt" are the status "Ignorieren". Maid exports the ignored tasks of a
list from the list's "⋯" menu ("Herunterladen" saves a JSON file, "Ignorierte kopieren" copies the same JSON):
`{"list_id", "title", "ignored": [{"task_id", "title", "osm": ["way/…"]}]}`. This script appends every way of those
tasks to `false_positives.csv` with today's date and the task title. Ways already in the file are left as they are.
"""

import csv
import json
import sys
from datetime import date
from pathlib import Path

FALSE_POSITIVES = Path(__file__).resolve().parents[1] / "false_positives.csv"


def main(paths):
    with open(FALSE_POSITIVES, encoding="utf-8") as f:
        known = {int(r["way"]) for r in csv.DictReader(f)}
    added = []
    for path in paths:
        export = json.loads(Path(path).read_text(encoding="utf-8"))
        for task in export["ignored"]:
            for ref in task["osm"]:
                kind, _, number = ref.partition("/")
                if kind != "way" or int(number) in known:
                    continue
                known.add(int(number))
                added.append([number, date.today().isoformat(), f"{task['title']} ({export['list_id']}: ignoriert)"])
    with open(FALSE_POSITIVES, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(added)
    print(f"{len(added)} ways added to {FALSE_POSITIVES.name}")


if __name__ == "__main__":
    main(sys.argv[1:])
