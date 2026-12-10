#!/usr/bin/env python3
"""
update_history.py
--------------------------------------------------------------------
Writes the history of REN+ edge numbers (netzstaende/kanten.csv) for a new release of the Radverkehrsnetz: compares
the REN+ the mappers and the app work with (the last release) with the REN+ built from the new release, on both
levels that carry numbers:

- Kartierung: the network of step 3 (mapper network). Old: tilda-static-data infravelo-ren-netz/ren_netz.geojson
  (the delivered mapper network), new: ren-network/output/ren_netz.gpkg.
- Eingabe: layer ren_netz of the input file of the app (step 2; entries of the app name these numbers). Old:
  netzanpassungen/output/released/netzanpassungen_berlin.json, new: netzanpassungen/output/nicht_freigegeben/netzanpassungen_berlin.json.

Every number gone is matched by geometry (kanten_historie.match_gone): umbenannt, geteilt, zusammengelegt, gekuerzt,
entfernt or unklar (by hand: set beziehung, nachfolger and methode = hand). Where both levels know a number, the
Kartierung decides. A number of the new network that no old number leads to and that lies on a line that is new in
the Radverkehrsnetz gets aenderung = neu; an edge whose Radverkehrsnetz class changed gets aenderung = umgestuft.

Run again for the same release, it first takes back what it wrote for that release (rows of hand stay). Without
kanten.csv it starts the file with every number of the old networks (im_netz_seit = the old release).

    .venv/bin/python netzstaende/update_history.py [--kv]   # --kv: also note which numbers entries of the app name

Reads the KV database of the app only (with --kv). Writes netzstaende/kanten.csv and netzstaende/pruefliste.csv
(the numbers to check by hand).
"""

import argparse
import csv
import json
import logging
import re
import sys
from pathlib import Path

import geopandas as gpd
import shapely

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "data"))
sys.path.append(str(ROOT / "netzstaende"))
from download_inputs import RADVERKEHRSNETZ_STAENDE, RADVERKEHRSNETZ_STAND, radverkehrsnetz_path  # noqa: E402
import kanten_historie as kh  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Copies of the mapper network and of the released app input of the previous release, saved before the pipeline
# switches (the mapper network in tilda-static-data links to the build output, the release gate overwrites released/).
VORHER_DIR = ROOT / "netzstaende" / "vorher"
NEU_KARTIERUNG = ROOT / "ren-network" / "output" / "ren_netz.gpkg"
NEU_EINGABE = ROOT / "netzanpassungen" / "output" / "nicht_freigegeben" / "netzanpassungen_berlin.json"
PRUEFLISTE_PATH = ROOT / "netzstaende" / "pruefliste.csv"

# A new edge of the Radverkehrsnetz is new when less than this share of it lies on the old release
NEU_SHARE = 0.5
ELEMENT_NR_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])(?:P\d+-\d+(?:-\d+)?|\d+)_(?:P\d+-\d+(?:-\d+)?|\d+)\.\d+")


def previous_stand(stand):
    index = RADVERKEHRSNETZ_STAENDE.index(stand)
    if index == 0:
        raise SystemExit(f"{stand} is the first release, there is nothing to compare it with")
    return RADVERKEHRSNETZ_STAENDE[index - 1]


def take_back(rows, stand):
    """Removes what an earlier run wrote for `stand`, except rows set by hand."""
    for number in list(rows):
        row = rows[number]
        if row.get("methode") == "hand":
            continue
        if row.get("im_netz_seit") == stand:
            del rows[number]
            continue
        if row.get("im_netz_bis") == stand:
            row.update(im_netz_bis="", beziehung="", nachfolger="", anteile="", methode="", hausdorff_m="")
        if row.get("klasse_geaendert_am") == stand:
            row.update(klasse_vorher="", klasse_geaendert_am="")
        if row.get("aenderung_seit") == stand:
            row.update(aenderung="", aenderung_seit="")


def add_origin(rows, number, origin):
    row = rows[number]
    origins = set(filter(None, (row.get("herkunft") or "").split("; ")))
    row["herkunft"] = "; ".join(sorted(origins | {origin}))


def kv_numbers():
    """element_nr named by non-deleted entries of the app Netzanpassungen (read only)."""
    sys.path.append(str(ROOT / "netzanpassungen"))
    import kv_entries
    numbers = set()
    for entry in kv_entries.fetch_entries("berlin")["entries"]:
        data = entry.get("data") or {}
        if not data.get("geloescht"):
            numbers |= set(ELEMENT_NR_IN_TEXT.findall(json.dumps(data, ensure_ascii=False)))
    return numbers


def new_in_rvn(network, old_rvn, buffer_m=kh.BUFFER_M):
    """element_nr of edges of the Radverkehrsnetz in `network` that lie less than NEU_SHARE on the old release."""
    rvn = network[network["netz_quellen"].fillna("").str.contains("radverkehrsnetz")
                  & (network["quelle"].fillna("radnetz") == "radnetz")]
    old_area = shapely.union_all(old_rvn.to_crs(kh.CRS).geometry.buffer(buffer_m, cap_style="flat").values)
    shapely.prepare(old_area)
    result = set()
    for number, line in zip(rvn["element_nr"], rvn.geometry):
        if line.length and line.intersection(old_area).length / line.length < NEU_SHARE:
            result.add(number)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--stand", default=RADVERKEHRSNETZ_STAND, help="the new release (default RADVERKEHRSNETZ_STAND)")
    parser.add_argument("--alt-kartierung", type=Path, help="default netzstaende/vorher/ren_netz_<previous release>.gpkg")
    parser.add_argument("--alt-eingabe", type=Path,
                        help="default netzstaende/vorher/netzanpassungen_berlin_<previous release>.json")
    parser.add_argument("--neu-kartierung", type=Path, default=NEU_KARTIERUNG)
    parser.add_argument("--neu-eingabe", type=Path, default=NEU_EINGABE)
    parser.add_argument("--kanten", type=Path, default=kh.KANTEN_PATH)
    parser.add_argument("--pruefliste", type=Path, default=PRUEFLISTE_PATH)
    parser.add_argument("--kv", action="store_true", help="note which numbers entries of the app name (reads the KV)")
    args = parser.parse_args()

    stand, old_stand = args.stand, previous_stand(args.stand)
    alt_kartierung = args.alt_kartierung or VORHER_DIR / f"ren_netz_{old_stand}.gpkg"
    alt_eingabe = args.alt_eingabe or VORHER_DIR / f"netzanpassungen_berlin_{old_stand}.json"
    for path in (alt_kartierung, alt_eingabe):
        if not path.exists():
            raise SystemExit(f"Missing: {path}\nSave the networks of the previous release first (netzstaende/README.md).")
    levels = {
        "kartierung": (gpd.read_file(alt_kartierung).to_crs(kh.CRS), gpd.read_file(args.neu_kartierung).to_crs(kh.CRS)),
        "eingabe": (kh.read_app_input_network(alt_eingabe), kh.read_app_input_network(args.neu_eingabe)),
    }
    for level, (old, new) in levels.items():
        if set(old["element_nr"]) == set(new["element_nr"]):
            raise SystemExit(f"{level}: the old and the new network have the same numbers; "
                             f"is the old one really the previous release?")
    rows = kh.read_history(args.kanten)
    take_back(rows, stand)
    for level, (old, _) in levels.items():
        for number in old["element_nr"]:
            if number not in rows:
                rows[number] = {"element_nr": number, "im_netz_seit": old_stand}
            add_origin(rows, number, level)

    matched, appeared_all = {}, set()
    for level in ("eingabe", "kartierung"):  # the Kartierung decides where both know a number
        old, new = levels[level]
        gone = set(old["element_nr"]) - set(new["element_nr"])
        appeared = set(new["element_nr"]) - set(old["element_nr"])
        appeared_all |= appeared
        result = kh.match_gone(old, new, gone, appeared)
        matched.update(result)
        counts = {}
        for entry in result.values():
            counts[entry["beziehung"]] = counts.get(entry["beziehung"], 0) + 1
        logging.info(f"{level}: {len(gone)} numbers gone {counts}, {len(appeared)} new")

    for number, entry in matched.items():
        rows[number].update(
            im_netz_bis=stand, beziehung=entry["beziehung"], nachfolger="; ".join(entry["nachfolger"]),
            anteile="; ".join(f"{a:.2f}" for a in entry["anteile"]), methode="geometrie",
            hausdorff_m="" if entry["hausdorff_m"] is None else f"{entry['hausdorff_m']:.1f}")
    for level, (_, new) in levels.items():
        for number in new["element_nr"]:
            if number not in rows:
                rows[number] = {"element_nr": number, "im_netz_seit": stand}
            add_origin(rows, number, level)

    # Changes of the Radverkehrsnetz on the mapper network: class changed, edge new
    old, new = levels["kartierung"]
    old_class = dict(zip(old["element_nr"], old["radverkehrsnetz"]))
    predecessor = {}
    for number, entry in matched.items():
        for successor in entry["nachfolger"]:
            predecessor.setdefault(successor, number)
    for number, new_value in zip(new["element_nr"], new["radverkehrsnetz"]):
        before = old_class.get(number, old_class.get(predecessor.get(number)))
        if before is not None and before != new_value:
            rows[number].update(klasse_vorher=before, klasse_geaendert_am=stand, aenderung=kh.UMGESTUFT,
                                aenderung_seit=stand)
    fresh = {number for number in set(new["element_nr"]) & appeared_all if number not in predecessor}
    for number in new_in_rvn(new[new["element_nr"].isin(fresh)], gpd.read_file(radverkehrsnetz_path(old_stand))):
        rows[number].update(aenderung=kh.NEU, aenderung_seit=stand)

    if args.kv:
        for number in kv_numbers():
            if number in rows:
                add_origin(rows, number, "kv")

    kh.write_history(rows, args.kanten)
    check = [rows[n] for n in sorted(rows) if rows[n].get("im_netz_bis") == stand
             and rows[n].get("beziehung") in (kh.UNKLAR, kh.GEKUERZT, kh.ZUSAMMENGELEGT)]
    with open(args.pruefliste, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=kh.COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(check)
    summary = {}
    for row in rows.values():
        if row.get("aenderung_seit") == stand:
            summary[row["aenderung"]] = summary.get(row["aenderung"], 0) + 1
    logging.info(f"Written: {args.kanten} ({len(rows)} numbers), changes of the Radverkehrsnetz {summary}; "
                 f"{len(check)} to check by hand in {args.pruefliste}")


if __name__ == "__main__":
    main()
