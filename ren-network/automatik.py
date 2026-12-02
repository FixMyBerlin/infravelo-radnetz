#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
automatik.py
--------------------------------------------------------------------
Documents what the pipeline moved by itself, so a person can see it and check it in the app Netzanpassungen.

Step 1 (merge_networks.py) moves edge ends onto nodes by two rules and straightens the line there
(auto_nodes.end_at_straight):
- `ende_auf_knoten`: an end up to 15 m (20 m at junctions) beside the node its element_nr names
  (auto_nodes.snap_ends_to_named_nodes)
- `anschluss_nach_zusammenlegen`: an edge that ended at a node of an edge merged away as decided in the app
  (merge_networks.reattach_at_merged_nodes) is laid onto the edge that took it
- `ende_genau_auf_knoten`: an end that counts as on a node (up to OFFICIAL_TOL_M beside it, or at a node proposal) is
  put exactly on it after the edges are numbered (auto_nodes.snap_piece_ends)
Each moved end becomes one feature of
ren-network/output/automatische_aenderungen.geojson: a point at the node with

- id: `<regel>:<knoten>:<element_nr>`, the same in every run while the edge keeps its number
- regel: `ende_auf_knoten` or `ende_genau_auf_knoten`
- knoten, element_nr (the edge in ren_netz_roh.gpkg), quellen (source networks of the line)
- abstand_m: how far the end moved; begradigt: the line was straightened as well
- begruendung: why, in plain German, for the app
- aenderungen: the change rows in the vocabulary of a position correction of the app (`verschoben`, `entfernt`,
  `eingefuegt`, with `von`/`nach` as [lng, lat], `beschreibung`, `von_nutzer` = `automatik`)
- vorher / nachher: the old line from its end to the join and the new line from the node to the join ([lng, lat])
- flaeche_m2: area between the old and the new line; pruefen: whether a person should check it (CHECK_MIN_M,
  CHECK_MIN_AREA_M2); the others are applied and documented without a check
- fingerprint: changes when the pipeline moves the end differently; an OK given in the app holds only while it is
  the same

netzanpassungen/write_app_input.py hands the features to the app (layer `automatik`).
"""

import json
import logging
from datetime import datetime, timezone

import geopandas as gpd
import shapely
from pyproj import Transformer

import auto_nodes

RULE_END_ON_NODE = "ende_auf_knoten"
RULE_END_EXACTLY_ON_NODE = "ende_genau_auf_knoten"
RULE_REATTACH_AFTER_MERGE = "anschluss_nach_zusammenlegen"
# REATTACH_MAX_M of merge_networks.py, for the text (merge_networks imports this module)
REATTACH_MAX_TEXT = "10"
# A change needs a person's check (property `pruefen`, queue „Automatische Änderungen“ of the app) when the end moved at
# least CHECK_MIN_M, or the area between the old and the new line (the sliver the map shows) is at least
# CHECK_MIN_AREA_M2. Smaller ones are thin slivers (e.g. Damaschkestraße 39530006: 1.35 m, 1.4 m²); they are applied
# and documented all the same. Chosen from the 251 changes of 2026-12-01 (moves: median 3.3 m; areas: median 2.7 m²):
# 99 remain to check.
CHECK_MIN_M = 5.0
CHECK_MIN_AREA_M2 = 10.0
# Moves shorter than this are rounding (an end a few cm off its node) and are not documented
MIN_RECORD_M = 0.1
# A moved end matches the edge of the final network whose end is on the node and whose line passes the join
MATCH_TOL_M = 0.05


def _metres(value):
    return f"{value:.1f}".replace(".", ",")


def reason(record):
    """Why the end moved, in plain German (shown in the app)."""
    quellen = (record.get("quellen") or "").replace(";", ", ")
    if record.get("regel") == RULE_REATTACH_AFTER_MERGE:
        return (f"Diese Kante endete an Knoten {record['knoten']}, an einer Kante, die in der App mit "
                f"{record.get('zusammengelegt_mit')} zusammengelegt wurde („Parallele Kanten“). Die Linie der "
                f"zusammengelegten Kante läuft {_metres(record['abstand_m'])} m neben dem Knoten vorbei. Damit diese "
                f"Kante angeschlossen bleibt, hat Schritt 1 ihr Ende auf die zusammengelegte Kante gelegt (Regel "
                f"„Anschluss nach Zusammenlegen“, bis {REATTACH_MAX_TEXT} m); Schritt 3 teilt sie dort.")
    if record.get("regel") == RULE_END_EXACTLY_ON_NODE:
        what = "Knotenvorschlag" if str(record["knoten"]).startswith("P") else "Knoten"
        text = (f"Das Ende dieser Linie{f' ({quellen})' if quellen else ''} lag {_metres(record['abstand_m'])} m neben "
                f"{what} {record['knoten']}. Ein Ende so nah an einem Knoten gehört zu ihm (bis "
                f"{auto_nodes.OFFICIAL_TOL_M:g} m, oder es trifft sich dort mit anderen Enden), darum hat Schritt 1 es "
                f"genau auf den Punkt gelegt (Regel „Ende genau auf Knoten“). Sonst wären die Kanten dort nicht "
                f"verbunden.")
        return text + _straightened(record)
    text = (f"Das Ende dieser Linie{f' ({quellen})' if quellen else ''} lag {_metres(record['abstand_m'])} m neben "
            f"Knoten {record['knoten']}. Die element_nr {record['element_nr']} nennt diesen Knoten, darum hat "
            f"Schritt 1 das Ende auf ihn gelegt (Regel „Ende auf Knoten“: "
            f"bis {auto_nodes.NAMED_NODE_TOL_M:g} m, wo "
            f"sich mindestens {auto_nodes.JUNCTION_MIN_LINES} Linien treffen bis {auto_nodes.JUNCTION_TOL_M:g} m). "
            f"Ohne das endete die Kante neben dem Knoten und wäre nicht mit den anderen Kanten dort verbunden.")
    if record["mitgezogen"]:
        text += " Das Ende traf sich mit einem anderen Ende, das auf den Knoten gelegt wurde, und ist mitgegangen."
    return text + _straightened(record)


def _straightened(record):
    if not record["begradigt"]:
        return ""
    removed = len(record["entfernt"])
    added = " ein Anschlusspunkt auf der alten Linie eingefügt" if record["eingefuegt"] is not None else ""
    return (f" Damit dabei kein Haken entsteht, führt die Linie gerade auf den Knoten und trifft die alte Linie erst "
            f"weiter hinten wieder ({removed} Stützpunkt{'e' if removed != 1 else ''} entfernt"
            f"{',' + added if added else ''}).")


def sliver_area(record):
    """Area (m²) between the old line (`vorher`) and the new one (`nachher`), both in metres; they share the join."""
    ring = list(record["vorher"]) + list(record["nachher"])[::-1]
    if len(ring) < 3:
        return 0.0
    return float(shapely.Polygon(ring).buffer(0).area)


def needs_check(record, area):
    return record["abstand_m"] >= CHECK_MIN_M or area >= CHECK_MIN_AREA_M2


def _change_rows(record, to_lnglat, vorgang_id, am):
    base = {"vorgang_id": vorgang_id, "von_nutzer": "automatik", "am": am}
    rows = [{**base, "art": "verschoben", "von": to_lnglat(record["von"]), "nach": to_lnglat(record["nach"]),
             "abstand_m": round(record["abstand_m"], 2),
             "beschreibung": (f"Ende {_metres(record['abstand_m'])} m auf die zusammengelegte Kante gelegt"
                              if record.get("regel") == RULE_REATTACH_AFTER_MERGE
                              else f"Ende {_metres(record['abstand_m'])} m auf Knoten {record['knoten']} gelegt")}]
    for point in record["entfernt"]:
        rows.append({**base, "art": "entfernt", "von": to_lnglat(point),
                     "beschreibung": "Stützpunkt entfernt (sonst Haken am Knoten)"})
    if record["eingefuegt"] is not None:
        rows.append({**base, "art": "eingefuegt", "nach": to_lnglat(record["eingefuegt"]),
                     "beschreibung": "Anschlusspunkt auf der alten Linie eingefügt"})
    return rows


def _final_element_nr(record, network, tree):
    """The element_nr of the edge of `network` that carries the moved end, or None (the line did not make it into
    the network, e.g. a parallel line of another source was kept)."""
    node = shapely.Point(record["nach"])
    join = shapely.Point(record["nachher"][-1])
    for index in tree.query(node, predicate="dwithin", distance=MATCH_TOL_M):
        geometry = network.geometry.iloc[int(index)]
        parts = auto_nodes._parts(geometry)
        ends = [shapely.Point(parts[0].coords[0]), shapely.Point(parts[-1].coords[-1])]
        if min(end.distance(node) for end in ends) <= MATCH_TOL_M and geometry.distance(join) <= MATCH_TOL_M:
            return network["element_nr"].iloc[int(index)]
    return None


def features(records, network):
    """GeoJSON features (WGS84) of the moved ends in `records` (log of snap_ends_to_named_nodes) that are part of
    `network` (the final step 1 network, same CRS as the records)."""
    transformer = Transformer.from_crs(network.crs, "EPSG:4326", always_xy=True)

    def to_lnglat(point):
        lng, lat = transformer.transform(point[0], point[1])
        return [round(lng, 7), round(lat, 7)]

    tree = shapely.STRtree(network.geometry.to_numpy())
    am = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result, ids, dropped = [], set(), 0
    for record in records:
        if record["abstand_m"] < MIN_RECORD_M:
            continue
        element_nr = _final_element_nr(record, network, tree)
        if element_nr is None:
            dropped += 1
            continue
        record = {**record, "element_nr": element_nr}
        rule = record.get("regel", RULE_END_ON_NODE)
        base_id = f"{rule}:{record['knoten']}:{element_nr}"
        feature_id, n = base_id, 2
        while feature_id in ids:
            feature_id, n = f"{base_id}:{n}", n + 1
        ids.add(feature_id)
        join = to_lnglat(record["nachher"][-1])
        area = sliver_area(record)
        result.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": to_lnglat(record["nach"])},
            "properties": {
                "id": feature_id,
                "regel": rule,
                "knoten": str(record["knoten"]),
                "element_nr": element_nr,
                "quellen": record.get("quellen"),
                "abstand_m": round(record["abstand_m"], 2),
                "begradigt": bool(record["begradigt"]),
                "flaeche_m2": round(area, 1),
                "pruefen": needs_check(record, area),
                "mitgezogen": bool(record["mitgezogen"]),
                "begruendung": reason(record),
                "aenderungen": _change_rows(record, to_lnglat, feature_id, am),
                "vorher": [to_lnglat(c) for c in record["vorher"]],
                "nachher": [to_lnglat(c) for c in record["nachher"]],
                "fingerprint": f"{record['knoten']}|{record['abstand_m']:.1f}|{join[0]:.6f},{join[1]:.6f}|"
                               f"{int(bool(record['begradigt']))}",
            },
        })
    if dropped:
        logging.info(f"Automatic changes: {dropped} moved ends are not in the network (a parallel line was kept)")
    return result


def write(feature_list, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feature_list}, ensure_ascii=False),
                    encoding="utf-8")
    straightened = sum(1 for f in feature_list if f["properties"]["begradigt"])
    rules = {}
    for f in feature_list:
        rules[f["properties"]["regel"]] = rules.get(f["properties"]["regel"], 0) + 1
    logging.info(f"Automatic changes: {len(feature_list)} ends moved onto their node {rules}, {straightened} of them "
                 f"straightened, {sum(1 for f in feature_list if f['properties']['pruefen'])} to check (from "
                 f"{CHECK_MIN_M:g} m or {CHECK_MIN_AREA_M2:g} m²): {path}")


def read(path):
    """The features of `path`, or [] if the file is missing (older runs)."""
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("features", [])


def as_frame(feature_list):
    """The features as a GeoDataFrame (WGS84), lists as JSON text, for QGIS or tests."""
    if not feature_list:
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")
    frame = gpd.GeoDataFrame.from_features(feature_list, crs="EPSG:4326")
    for column in ("aenderungen", "vorher", "nachher"):
        frame[column] = frame[column].map(lambda value: json.dumps(value, ensure_ascii=False))
    return frame
