#!/usr/bin/env python3
"""
Adds the field `abgabe` to the mapper datasets already written, without computing them again: areas, accounts and
lfd_nr stay as they are (they are frozen).

- output/zuteilung_netz.geojson, output/zuteilung_gebiete.geojson: the delivery of the area (`bezirk`,
  assignment_output.abgabe); an edge gets the value of its area.
- ren-network/output/ren_netz_kartierung(_korrigiert).geojson: the delivery of the edge's `bezirksnummer`
  (netzanpassungen/apply_app_result.py, abgabe_der_kante).

Both come from data/Berlin Bezirke.gpkg (processing/helpers/bezirke.py). New runs of update_assignment.py and
apply_app_result.py write the field themselves; this script is for the files written before the field existed.

    .venv/bin/python mapping-zuteilung/add_abgabe.py
"""

import json
from pathlib import Path

from assignment_output import OUTPUT_DIR, abgabe, abgabe_der_netzkante, bezirke

KARTIERUNG_DIR = Path(__file__).resolve().parent.parent / "ren-network" / "output"


def abgabe_der_kante(bezirksnummer):
    """As netzanpassungen/apply_app_result.py (not imported: that module loads the whole network tooling)."""
    return None if bezirksnummer is None else bezirke.abgaben()[bezirke.abgabe_nr(bezirksnummer)]


def add(path, after, value_of=lambda properties: abgabe(properties["bezirk"])):
    data = json.loads(path.read_text())
    for feature in data["features"]:
        properties = feature["properties"]
        value = value_of(properties)
        items = list(properties.items())
        position = next(i for i, (key, _) in enumerate(items) if key == after) + 1
        items = [(k, v) for k, v in items if k != "abgabe"]
        items.insert(position, ("abgabe", value))
        feature["properties"] = dict(items)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    counts = {}
    for feature in data["features"]:
        counts[feature["properties"]["abgabe"]] = counts.get(feature["properties"]["abgabe"], 0) + 1
    print(f"{path.name}: {counts}")


if __name__ == "__main__":
    add(OUTPUT_DIR / "zuteilung_netz.geojson", "bezirk",
        lambda properties: abgabe_der_netzkante(properties["bezirk"], properties["radverkehrsnetz"]))
    add(OUTPUT_DIR / "zuteilung_gebiete.geojson", "bezirk")
    for name in ("ren_netz_kartierung.geojson", "ren_netz_kartierung_korrigiert.geojson"):
        add(KARTIERUNG_DIR / name, "bezirksnummer_hinweis",
            lambda properties: abgabe_der_kante(properties["bezirksnummer"]))
