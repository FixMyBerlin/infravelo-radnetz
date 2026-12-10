#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_regression_spots.py
--------------------------------------------------------------------
Checks the output of step 1 (ren-network/output/ren_netz_roh.gpkg) at the places where step 1 broke hand work of the
app before. The places and what must hold there are in ren-network/regression_spots.json (a fixture: it does not read
the KV database). A change of step 1 that breaks one of them fails here, and 1_build_ren_netz.sh stops.

- korrekturen: the line on which a person corrected an edge (original_coordinates of the correction, as stored then)
  must fit the edge of step 1: the same points within 5 cm, or different only at the ends (the rule of step 3 and the
  app, apply_app_result.differs_only_at_ends). Else the correction would not apply and, e.g., a dead end connected by
  hand would be open again. Places: Zehlendorf node 0396 / P382051-5813293, 43540012_43540019.02 and
  29430006_28430050.01 („hat 3 statt 4 Stützpunkte“), Zeppelinpark, the dead ends connected by hand.
- ohne_haken: these edges have no hook at an end and no spike (audit_kinks.find_kinks). Place: Berlin-Buch, Alt-Buch.
- angeschlossen: the end of `kante` at `knoten` lies on edge `an` (or the edge `oder_vorhanden` is still there, then
  there was no merge). Place: Hellersdorf 58550028 after „Zusammenlegen“.
- knicke_schritt1_max: at most this many kinks of step 1 that no source has (audit_kinks); null = not checked.

When a person changes one of these corrections on purpose (e.g. resets it), refresh its line from the KV database:

    .venv/bin/python ren-network/check_regression_spots.py                 # check, exit 1 on a failure
    .venv/bin/python ren-network/check_regression_spots.py --aktualisieren # take the lines of the listed
                                                                           # corrections from the KV database
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import geopandas as gpd
import shapely

sys.path.append(str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parent.parent / "netzanpassungen"))
import audit_kinks  # noqa: E402
import auto_nodes  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SPOTS_PATH = Path(__file__).resolve().parent / "regression_spots.json"
ROH_PATH = Path(__file__).resolve().parent / "output" / "ren_netz_roh.gpkg"
ON_EDGE_M = 0.05


def correction_fits(original_lnglat, line):
    """Why the corrected line no longer fits `line` (metres, EPSG:25833), or None (rule of step 3)."""
    import apply_app_result as imp
    original = imp.to_utm(original_lnglat)
    exported = imp.as_exported(line)
    distance = imp.deviation_m(exported, original)
    if distance <= imp.CONFLICT_TOLERANCE_M or imp.differs_only_at_ends(original, exported):
        return None
    if distance == float("inf"):
        return f"{len(exported.coords)} statt {len(original.coords)} Stützpunkte, und nicht nur an den Enden"
    return f"weicht {distance * 100:.0f} cm ab, und nicht nur an den Enden"


def _lines(network):
    """element_nr → its line (a MultiLineString of one part is that part)."""
    result = {}
    for element_nr, geometry in zip(network["element_nr"], network.geometry):
        parts = auto_nodes._parts(geometry)
        result[element_nr] = parts[0] if len(parts) == 1 else shapely.MultiLineString(parts)
    return result


def check(network, spots):
    """The failures (German sentences) of `network` (step 1 output, EPSG:25833) at the places in `spots`."""
    lines = _lines(network)
    failures = []
    for item in spots.get("korrekturen", []):
        line = lines.get(item["ref"])
        if line is None:
            failures.append(f"{item['ort']}: Kante {item['ref']} fehlt (die Korrektur fände ihre Kante nicht)")
            continue
        if line.geom_type != "LineString":
            failures.append(f"{item['ort']}: Kante {item['ref']} hat mehrere Linien")
            continue
        reason = correction_fits(item["original_coordinates"], line)
        if reason:
            failures.append(f"{item['ort']}: Korrektur von {item['ref']} passt nicht mehr: {reason}")

    for item in spots.get("ohne_haken", []):
        rows = network[network["element_nr"].isin(item["element_nr"])]
        for missing in sorted(set(item["element_nr"]) - set(rows["element_nr"])):
            failures.append(f"{item['ort']}: Kante {missing} fehlt")
        kinks = audit_kinks.find_kinks(rows) if len(rows) else []
        for _, kink in (kinks.iterrows() if len(kinks) else []):
            failures.append(f"{item['ort']}: {kink['element_nr']} hat einen Knick ({kink['art']}, "
                            f"{kink['winkel_grad']}°, {kink['abstand_zum_ende_m']} m vom Ende)")

    for item in spots.get("angeschlossen", []):
        if item.get("oder_vorhanden") in lines:
            continue
        edge, target = lines.get(item["kante"]), lines.get(item["an"])
        if edge is None or target is None:
            failures.append(f"{item['ort']}: Kante {item['kante'] if edge is None else item['an']} fehlt")
            continue
        von, _ = item["kante"].rsplit(".", 1)[0].split("_", 1)
        coords = list(auto_nodes._parts(edge)[0].coords) if von == item["knoten"] else \
            list(auto_nodes._parts(edge)[-1].coords)
        end = shapely.Point(coords[0] if von == item["knoten"] else coords[-1])
        distance = end.distance(target)
        if distance > ON_EDGE_M:
            failures.append(f"{item['ort']}: das Ende von {item['kante']} an {item['knoten']} liegt "
                            f"{distance:.2f} m neben {item['an']} (nicht angeschlossen)")

    limit = spots.get("knicke_schritt1_max")
    if limit is not None:
        kinks = audit_kinks.find_kinks(network)
        if len(kinks):
            tree, angles = audit_kinks.source_corners()
            kinks = kinks[~audit_kinks.in_sources(kinks, tree, angles)]
        if len(kinks) > limit:
            failures.append(f"Knicke aus Schritt 1, die keine Quelle hat: {len(kinks)} (erlaubt {limit}): "
                            f"{sorted(set(kinks['element_nr']))[:20]}")
    return failures


def refresh(spots, entries):
    """Takes original_coordinates of the listed corrections from `entries` (KV read). Returns the refs changed."""
    by_ref = {}
    for entry in entries:
        data = entry.get("data") or {}
        if data.get("kind") == "edge_correction" and not data.get("geloescht") and not data.get("verworfen"):
            by_ref[data["kante"]["ref"]] = entry
    changed = []
    for item in spots.get("korrekturen", []):
        entry = by_ref.get(item["ref"])
        if entry and entry["data"]["original_coordinates"] != item["original_coordinates"]:
            item.update(original_coordinates=entry["data"]["original_coordinates"], stand=entry.get("updated_at"),
                        eintrag_id=entry["id"])
            changed.append(item["ref"])
    return changed


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--netz", type=Path, default=ROH_PATH, help="output of step 1 (default ren_netz_roh.gpkg)")
    parser.add_argument("--aktualisieren", action="store_true",
                        help="take the lines of the listed corrections from the KV database, then check")
    args = parser.parse_args(argv)
    spots = json.loads(SPOTS_PATH.read_text(encoding="utf-8"))
    if args.aktualisieren:
        import kv_entries
        changed = refresh(spots, kv_entries.fetch_entries("berlin")["entries"])
        SPOTS_PATH.write_text(json.dumps(spots, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        logging.info(f"Lines taken from the KV database: {changed or 'none changed'}")
    network = gpd.read_file(args.netz)
    if network.crs is None or network.crs.to_epsg() != audit_kinks.CRS:
        network = network.to_crs(audit_kinks.CRS)
    failures = check(network, spots)
    total = (len(spots.get("korrekturen", [])) + len(spots.get("ohne_haken", [])) + len(spots.get("angeschlossen", []))
             + (spots.get("knicke_schritt1_max") is not None))
    if failures:
        for failure in failures:
            logging.error(failure)
        logging.error(f"Regressionsfälle von Schritt 1: {len(failures)} Fehler ({SPOTS_PATH.name})")
        return 1
    logging.info(f"Regressionsfälle von Schritt 1: alle {total} in Ordnung")
    return 0


if __name__ == "__main__":
    sys.exit(main())
