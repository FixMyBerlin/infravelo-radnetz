"""Check the detection against the ways that already carry dual_carriageway (Berlin, December 2026).

Usage (from the project root, after detect.py):
  .venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/validate.py <output dir>

1. Geometry alone: which class the detector gives the ways tagged `dual_carriageway=yes` (recall) and the ways tagged
   `dual_carriageway=no` (the only known negatives).
2. Hidden tags: the tagged ways are split into FOLDS groups. For each group, its tags are hidden (as if the way were
   a gap), the context (tagged partner, tagged way before/after) is computed again from the other tags, and the
   hidden ways are classified. This shows how the detector finds real gaps. Writes `<output dir>/validation.json`.
"""

import json
import pickle
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect import classify  # noqa: E402

FOLDS = 5


def context(rows, ways, tagged):
    """(partner tagged, tagged before, tagged after) per way id, with `tagged` the set of tagged way ids."""
    starts, ends = defaultdict(list), defaultdict(list)
    for r in rows:
        starts[ways[r["way"]]["start"]].append(r)
        ends[ways[r["way"]]["end"]].append(r)
    out = {}
    for r in rows:
        w = ways[r["way"]]
        partner = any(int(p) in tagged for p in r["partner_ways"].split())
        before = any(o["way"] != r["way"] and o["way"] in tagged and o["street"] == r["street"] for o in ends[w["start"]])
        after = any(o["way"] != r["way"] and o["way"] in tagged and o["street"] == r["street"] for o in starts[w["end"]])
        out[r["way"]] = (partner, before, after)
    return out


def main(out_dir):
    data = pickle.load(open(Path(out_dir) / "ways.pkl", "rb"))
    rows, ways = data["rows"], data["ways"]
    yes = [r for r in rows if r["dual_carriageway"] == "yes"]
    no = [r for r in rows if r["dual_carriageway"] == "no"]
    untagged = [r for r in rows if r["dual_carriageway"] == ""]
    result = {"extract": data["extract"], "one_way_roads": len(rows), "tagged_yes": len(yes), "tagged_no": len(no)}

    def classes(rs):
        c = Counter(r["class"] or "-" for r in rs)
        return {k: c[k] for k in ("A", "B", "C", "-")}

    result["geometry_and_tags"] = {"yes": classes(yes), "no": classes(no), "untagged": classes(untagged)}

    rng = random.Random(1)
    ids = [r["way"] for r in yes]
    rng.shuffle(ids)
    all_tagged = set(ids)
    hidden = Counter()
    hidden_length = Counter()
    for k in range(FOLDS):
        fold = set(ids[k::FOLDS])
        ctx = context(rows, ways, all_tagged - fold)
        for r in yes:
            if r["way"] in fold:
                row = dict(r)
                row["partner_tagged"], row["tagged_before"], row["tagged_after"] = ctx[r["way"]]
                c = classify(row) or "-"
                hidden[c] += 1
                hidden_length[c] += r["length_m"]
    result["hidden_tags"] = {k: hidden[k] for k in ("A", "B", "C", "-")}
    total = sum(hidden_length.values())
    result["hidden_tags_length_share"] = {k: round(hidden_length[k] / total, 3) for k in ("A", "B", "C", "-")}
    found = sum(hidden[k] for k in "ABC")
    result["recall_hidden"] = round(found / len(yes), 3)
    result["recall_hidden_A_or_B"] = round((hidden["A"] + hidden["B"]) / len(yes), 3)
    # precision on the known cases: of the tagged ways (yes or no) that the detector puts in a class, how many are yes
    for cls in ("A", "B", "C"):
        tp = sum(1 for r in yes if r["class"] == cls)
        fp = sum(1 for r in no if r["class"] == cls)
        result[f"precision_known_{cls}"] = round(tp / (tp + fp), 4) if tp + fp else None
    missed = [r for r in yes if not r["class"]]
    why = Counter()
    for r in missed:
        if r["share"] < 0.5:
            why["no partner" + (" (short, <= 60 m)" if r["length_m"] <= 60 else "")] += 1
        elif not r["same_street"]:
            why["partner has another name"] += 1
        else:
            why["distance"] += 1
    result["missed_yes_why"] = dict(why)
    with open(Path(out_dir) / "validation.json", "w") as f:
        json.dump(result, f, indent=1)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
