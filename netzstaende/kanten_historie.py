"""
kanten_historie.py
--------------------------------------------------------------------
The history of REN+ edge numbers (netzstaende/kanten.csv) and the geometric comparison it is built from. Used by
netzstaende/update_history.py (writes the file), step 3 (netzanpassungen/apply_app_result.py, translates entries of the app), the release gate
(netzanpassungen/compare_app_input.py) and the assignment (mapping-zuteilung/update_assignment.py).

Data in the KV databases is never rewritten: whoever reads an element_nr that is gone looks up its successor here.
See netzstaende/README.md for the columns.
"""

import csv
import json
import logging
import re
from pathlib import Path

import geopandas as gpd
import shapely

ROOT = Path(__file__).resolve().parent.parent
KANTEN_PATH = ROOT / "netzstaende" / "kanten.csv"
CRS = 25833

COLUMNS = ["element_nr", "im_netz_seit", "im_netz_bis", "beziehung", "nachfolger", "anteile", "methode",
           "hausdorff_m", "klasse_vorher", "klasse_geaendert_am", "aenderung", "aenderung_seit", "herkunft"]

# Comparison of two networks: a line counts as lying on another where it is within BUFFER_M of it
BUFFER_M = 3.0
# Same line (renamed): each covers the other to at least this share
SAME_SHARE = 0.9
# A new line is a piece of an old one when at least this share of its length lies on it
PIECE_SHARE = 0.5
# An old line covered less than this share by new lines is removed
REMOVED_SHARE = 0.2

UMBENANNT, GETEILT, ZUSAMMENGELEGT, GEKUERZT, ENTFERNT, UNKLAR = (
    "umbenannt", "geteilt", "zusammengelegt", "gekuerzt", "entfernt", "unklar")
NEU, UMGESTUFT = "neu", "umgestuft"


def read_history(path=KANTEN_PATH):
    """Rows of kanten.csv as dicts keyed by element_nr (empty dict without file)."""
    if not Path(path).exists():
        return {}
    with open(path, newline="", encoding="utf-8") as handle:
        return {row["element_nr"]: row for row in csv.DictReader(handle)}


def write_history(rows, path=KANTEN_PATH):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for key in sorted(rows):
            writer.writerow({column: rows[key].get(column, "") for column in COLUMNS})


def successors(history, element_nr):
    """Successors of a number that is gone, following chains (renamed twice). Returns (relation of the first step,
    [element_nr]); ("", []) for an active or unknown number."""
    row = history.get(element_nr)
    if not row or not row.get("im_netz_bis"):
        return "", []
    relation = row.get("beziehung") or ""
    result, seen, todo = [], {element_nr}, [n for n in (row.get("nachfolger") or "").split("; ") if n]
    while todo:
        number = todo.pop(0)
        if number in seen:
            continue
        seen.add(number)
        next_row = history.get(number)
        if next_row and next_row.get("im_netz_bis") and next_row.get("beziehung") == UMBENANNT:
            todo.extend(n for n in next_row["nachfolger"].split("; ") if n)
        else:
            result.append(number)
    return relation, result


def renamed_to(history, element_nr):
    """The one successor of a number that was renamed (same line, new number), else None."""
    relation, numbers = successors(history, element_nr)
    return numbers[0] if relation == UMBENANNT and len(numbers) == 1 else None


def read_app_input_network(path):
    """Layer ren_netz of an input file of the app Netzanpassungen (netzanpassungen_berlin.json) in EPSG:25833."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    frame = gpd.GeoDataFrame.from_features(data["ren_netz"]["features"], crs=4326)
    return frame.to_crs(CRS)


def _as_lines(frame):
    frame = frame[frame.geometry.notna() & ~frame.geometry.is_empty].copy()
    if frame.crs is not None and frame.crs.to_epsg() != CRS:
        frame = frame.to_crs(CRS)
    frame["geometry"] = shapely.line_merge(frame.geometry.values)
    return frame.reset_index(drop=True)


def overlaps(old, new, buffer_m=BUFFER_M):
    """Pairs (old index, new index, share of the old line on the new one, share of the new line on the old one) of
    two line frames in the same CRS, for all pairs that touch within buffer_m."""
    old_buffer = old.geometry.buffer(buffer_m, cap_style="flat")
    new_buffer = new.geometry.buffer(buffer_m, cap_style="flat")
    new_index, old_index = old_buffer.sindex.query(new.geometry.values, predicate="intersects")
    result = []
    for o, n in zip(old_index, new_index):
        old_line, new_line = old.geometry.iloc[o], new.geometry.iloc[n]
        old_share = old_line.intersection(new_buffer.iloc[n]).length / old_line.length if old_line.length else 0
        new_share = new_line.intersection(old_buffer.iloc[o]).length / new_line.length if new_line.length else 0
        if old_share > 0.01 or new_share > 0.01:
            result.append((int(o), int(n), old_share, new_share))
    return result


def match_gone(old, new, gone, appeared, buffer_m=BUFFER_M):
    """Relation of each element_nr in `gone` (only in `old`) to the lines of `new`: {element_nr: dict(beziehung,
    nachfolger [element_nr], anteile [share of the old line per successor], hausdorff_m)}. Successors are taken from
    `appeared` (numbers only in `new`) first; a line of `new` that kept its number counts for removals only."""
    old = _as_lines(old[old["element_nr"].isin(gone)])
    new = _as_lines(new)
    by_old = {}
    for o, n, old_share, new_share in overlaps(old, new, buffer_m):
        by_old.setdefault(o, []).append((n, old_share, new_share))
    result = {}
    for o in range(len(old)):
        number = old["element_nr"].iloc[o]
        items = by_old.get(o, [])
        fresh = [(n, a, b) for n, a, b in items if new["element_nr"].iloc[n] in appeared]
        covered = old.geometry.iloc[o].intersection(
            shapely.union_all([new.geometry.iloc[n].buffer(buffer_m, cap_style="flat") for n, _, _ in items])
        ).length / old.geometry.iloc[o].length if items else 0.0
        entry = {"beziehung": UNKLAR, "nachfolger": [], "anteile": [], "hausdorff_m": None}
        same = [(n, a, b) for n, a, b in fresh if a >= SAME_SHARE and b >= SAME_SHARE]
        pieces = sorted([(n, a, b) for n, a, b in fresh if b >= PIECE_SHARE], key=lambda item: -item[1])
        # the old line lies on one longer line (new or one that kept its number): it was joined to others
        joined = sorted([(n, a, b) for n, a, b in items if a >= SAME_SHARE], key=lambda item: (-item[1], -item[2]))
        if covered < REMOVED_SHARE:
            entry["beziehung"] = ENTFERNT
        elif len(same) == 1:
            entry.update(beziehung=UMBENANNT, nachfolger=[same[0][0]], anteile=[same[0][1]])
        elif len(pieces) >= 2 and sum(a for _, a, _ in pieces) >= SAME_SHARE:
            entry.update(beziehung=GETEILT, nachfolger=[n for n, _, _ in pieces], anteile=[a for _, a, _ in pieces])
        elif joined:
            entry.update(beziehung=ZUSAMMENGELEGT, nachfolger=[joined[0][0]], anteile=[joined[0][1]])
        elif pieces and pieces[0][1] >= REMOVED_SHARE:
            entry.update(beziehung=GEKUERZT, nachfolger=[n for n, _, _ in pieces], anteile=[a for _, a, _ in pieces])
        if entry["nachfolger"]:
            lines = [new.geometry.iloc[n] for n in entry["nachfolger"]]
            entry["hausdorff_m"] = round(old.geometry.iloc[o].hausdorff_distance(shapely.union_all(lines)), 1)
            entry["nachfolger"] = [new["element_nr"].iloc[n] for n in entry["nachfolger"]]
        entry["anteile"] = [round(a, 2) for a in entry["anteile"]]
        result[number] = entry
    return result


ELEMENT_NR_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])(?:P\d+-\d+(?:-\d+)?|\d+)_(?:P\d+-\d+(?:-\d+)?|\d+)\.\d+(?![0-9])")


def translate_entries(entries, history, present):
    """Entries of the app with every element_nr that is gone (not in `present`) and was renamed (same line) replaced
    by its successor, in memory only: the KV database keeps what the app wrote. Numbers split, merged or removed stay,
    so the reader reports them as it did before. Returns (entries, [(entry id, old, new)])."""
    present = set(present)
    translated, changes = [], []
    for entry in entries:
        data = entry.get("data")
        if not data:
            translated.append(entry)
            continue
        text = json.dumps(data, ensure_ascii=False)
        found = []

        def replace(match):
            number = match.group(0)
            successor = renamed_to(history, number) if number not in present else None
            if successor and successor in present:
                found.append((entry.get("id"), number, successor))
                return successor
            return number

        new_text = ELEMENT_NR_IN_TEXT.sub(replace, text)
        if found:
            entry = {**entry, "data": json.loads(new_text)}
            changes.extend(sorted(set(found)))
        translated.append(entry)
    return translated, changes
