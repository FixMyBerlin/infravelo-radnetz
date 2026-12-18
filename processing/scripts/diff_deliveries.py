#!/usr/bin/env python3
"""
diff_deliveries.py
--------------------------------------------------------------------
Geometric comparison of two deliveries of Datensatz B or C, without a database. Same method and output schema as
graph-interface/bikegraph/diff_geo.sh (sql/80_diff_geo.sql), for when no Postgres is at hand.

Both datasets are cut into pieces of at most SAMPLE_M m per direction (ri 0 along the line, ri 1 against it). Each
piece looks for the nearest piece of the other side within TOL_M m whose direction differs at most MAX_WINKEL degrees.
Paired pieces are compared in fuehr, pflicht, breite (as a number, 2 = 2.0), ofm, farbe, protek, trennstreifen and
nutz_beschr, and, where both sides have the column, in verkehrsri, zustand_nach_osm and tempolimit_nach_osm (as a number,
30 = 30.0; a column one side lacks, e.g. the two _nach_osm columns in the delivery of 2025, is skipped with a note, as
every section would differ otherwise; names cut to 10 characters by a shapefile, zustand_na and tempolimit, are
recognised); a different width counts not where both sides are „Mischverkehr mit motorisiertem Verkehr“ (as diff_geo.sh
with BREITE_MISCH=0). Neighbouring pieces with the same result are joined into sections per edge (element_nr) and
direction, also across the several features of an edge in Datensatz B. Sections
shorter than MIN_SECTION_M m are left out, of every art: a few metres at a node are matching noise, not a difference
worth a look (e.g. 5 m sections in Datensatz B at the ends of edges).

Output (GeoJSON, WGS84, 7 decimals): one feature per section that differs, properties
  id, art („Attribute anders“, „nur in <a>“, „nur in <b>“), unterschied, element_nr_<a>, element_nr_<b>, ri, laenge_m,
  and per attribute that differs <attr>_<a> and <attr>_<b> (as in tilda-static-data
  geojson/region-infravelo/infravelo-rvn-differenz-datensatz-b|c). `id` is stable: sections sorted by element_nr, ri and
  station.

    .venv/bin/python processing/scripts/diff_deliveries.py <a.geojson[.gz]> <b.geojson[.gz]> <out.geojson> \
        [--label-a lieferung2025] [--label-b lieferung2026] [--rvn] [--min-laenge 50]

--rvn keeps only features with radverkehrsnetz = Radvorrangnetz (a file without that field counts as RVN only).
"""

import argparse
import gzip
import json
import math
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
import shapely.ops
from shapely.geometry import LineString, MultiLineString, mapping

CRS = "EPSG:25833"
SAMPLE_M = 5.0
TOL_M = 2.0
MAX_WINKEL = 45.0
# Sections shorter than this (m) are not written, whatever their art
MIN_SECTION_M = 50.0
# Runs whose ends lie this close (m) join into one section
JOIN_M = 0.5
ATTRIBUTES = [("fuehr", "Führungsform"), ("pflicht", "Pflicht"), ("breite", "Breite"), ("ofm", "Oberfläche"),
              ("farbe", "Farbe"), ("protek", "Protektion"), ("trennstreifen", "Trennstreifen"),
              ("nutz_beschr", "Nutzungsbeschränkung")]
# Compared only where both deliveries have the column (Datensatz B and C; not the delivery of 2025)
OPTIONAL_ATTRIBUTES = [("verkehrsri", "Verkehrsrichtung"), ("zustand_nach_osm", "Zustand nach OSM"),
                       ("tempolimit_nach_osm", "Tempolimit nach OSM")]
# Compared as numbers: 2 = 2.0
NUMERIC_ATTRIBUTES = ("breite", "tempolimit_nach_osm")
MISCH = "Mischverkehr mit motorisiertem Verkehr"
RVN = "Radvorrangnetz"


def field_name(names, attribute):
    """The property of the file for `attribute`: the exact name (any case), else the name cut to 10 characters as a
    shapefile does; None if the file has none."""
    for candidate in (attribute, attribute[:10]):
        for name in names:
            if name.lower() == candidate:
                return name
    return None


def read(path, rvn_only):
    """The features as a frame; `frame.attrs["columns"]` lists the optional attributes the file has."""
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as handle:
        features = json.load(handle)["features"]
    rows, geometries = [], []
    # A delivery of the RVN alone (2025) has no field radverkehrsnetz: all of it is RVN
    has_field = any("radverkehrsnetz" in feature["properties"] for feature in features[:100])
    names = set().union(*(feature["properties"].keys() for feature in features[:100])) if features else set()
    optional = {attribute: field_name(names, attribute) for attribute, _ in OPTIONAL_ATTRIBUTES}
    for feature in features:
        p = feature["properties"]
        if rvn_only and has_field and p.get("radverkehrsnetz") != RVN:
            continue
        rows.append({"element_nr": p.get("element_nr"), "ri": int(p.get("ri") or 0),
                     **{name: p.get(name) for name, _ in ATTRIBUTES},
                     **{attribute: p.get(field) if field else None for attribute, field in optional.items()}})
        geometries.append(shapely.geometry.shape(feature["geometry"]))
    frame = gpd.GeoDataFrame(rows, geometry=geometries, crs="EPSG:4326").to_crs(CRS)
    frame.attrs["columns"] = [attribute for attribute, field in optional.items() if field]
    return frame


def compared_attributes(frame_a, frame_b, label_a, label_b):
    """ATTRIBUTES plus the optional ones both frames have; prints a note for each optional one that one side lacks."""
    attributes = list(ATTRIBUTES)
    for attribute, label in OPTIONAL_ATTRIBUTES:
        missing = [name for name, frame in ((label_a, frame_a), (label_b, frame_b))
                   if attribute not in frame.attrs["columns"]]
        if missing:
            print(f"   {attribute} nicht verglichen: fehlt in {' und '.join(missing)}")
        else:
            attributes.append((attribute, label))
    return attributes


def lines_of(geometry):
    if geometry is None or geometry.is_empty:
        return []
    if isinstance(geometry, MultiLineString):
        return [line for line in geometry.geoms if line.length > 0]
    return [geometry] if geometry.length > 0 else []


def pieces(frame):
    """One row per piece: feature index, part line (oriented by ri), start and end station, midpoint, heading."""
    feature, part_lines, starts, ends = [], [], [], []
    for index, (geometry, ri) in enumerate(zip(frame.geometry, frame["ri"])):
        for line in lines_of(geometry):
            if ri == 1:
                line = shapely.reverse(line)
            n = max(1, math.ceil(line.length / SAMPLE_M))
            step = line.length / n
            for i in range(n):
                feature.append(index)
                part_lines.append(line)
                starts.append(i * step)
                ends.append((i + 1) * step)
    lines = np.array(part_lines, dtype=object)
    starts, ends = np.array(starts), np.array(ends)
    a = shapely.line_interpolate_point(lines, starts)
    b = shapely.line_interpolate_point(lines, ends)
    middle = shapely.line_interpolate_point(lines, (starts + ends) / 2)
    heading = np.degrees(np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a)))
    segments = shapely.linestrings(np.stack([shapely.get_coordinates(a), shapely.get_coordinates(b)], axis=1))
    return {"feature": np.array(feature), "line": lines, "start": starts, "end": ends, "middle": middle,
            "heading": heading, "segment": segments}


def match(own, other):
    """For each piece of `own`, the index of the nearest piece of `other` (within TOL_M, direction within MAX_WINKEL),
    or -1."""
    tree = shapely.STRtree(other["segment"])
    left, right = tree.query(own["middle"], predicate="dwithin", distance=TOL_M)
    best = np.full(len(own["feature"]), -1)
    if len(left) == 0:
        return best
    diff = np.abs((own["heading"][left] - other["heading"][right] + 180) % 360 - 180)
    keep = diff <= MAX_WINKEL
    left, right = left[keep], right[keep]
    distance = shapely.distance(own["middle"][left], other["segment"][right])
    order = np.lexsort((distance, left))
    left, right = left[order], right[order]
    first = np.ones(len(left), dtype=bool)
    first[1:] = left[1:] != left[:-1]
    best[left[first]] = right[first]
    return best


def text(value):
    if value is None or (isinstance(value, float) and math.isnan(value)) or value == "":
        return None
    return str(value)


def width(value):
    """A width as a number (2 = 2.0); empty (None, NaN, "") is None."""
    value = text(value)
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return value
    return None if math.isnan(number) else number


def differences(row_a, row_b, attributes=ATTRIBUTES):
    """[(attribute, label, value a, value b)] where the rows differ."""
    found = []
    for name, label in attributes:
        va, vb = row_a[name], row_b[name]
        if name in NUMERIC_ATTRIBUTES:
            if width(va) == width(vb):
                continue
            if name == "breite" and row_a["fuehr"] == MISCH and row_b["fuehr"] == MISCH:
                continue
        elif text(va) == text(vb):
            continue
        found.append((name, label, text(va), text(vb)))
    return found


def sections(side, own, other_frame, best, label_own, label_other, kind_only, other_pieces, frame, pair_only=False,
             attributes=ATTRIBUTES):
    """Join neighbouring pieces of one feature with the same result into sections; returns feature dicts."""
    result, current = [], None
    rows_own = frame.to_dict("records")
    rows_other = other_frame.to_dict("records")
    for i in range(len(own["feature"])):
        f = own["feature"][i]
        j = best[i]
        if j < 0:
            if pair_only:
                key = None
            else:
                key = ("only",)
        else:
            diffs = differences(rows_own[f], rows_other[other_pieces["feature"][j]], attributes) if side == "a" else \
                differences(rows_other[other_pieces["feature"][j]], rows_own[f], attributes)
            key = ("diff", tuple(diffs)) if diffs else None
        other_nr = rows_other[other_pieces["feature"][j]]["element_nr"] if j >= 0 else None
        same_run = (current is not None and current["feature"] == f and current["key"] == key
                    and current["line"] is own["line"][i] and abs(current["end"] - own["start"][i]) < 1e-6)
        if same_run:
            current["end"] = own["end"][i]
            if other_nr:
                current["other_nrs"].add(other_nr)
            continue
        if current is not None and current["key"] is not None:
            result.append(current)
        current = {"feature": f, "key": key, "line": own["line"][i], "start": own["start"][i], "end": own["end"][i],
                   "other_nrs": {other_nr} if other_nr else set()}
    if current is not None and current["key"] is not None:
        result.append(current)

    # Runs of one edge and direction with the same result that touch end to start become one section, also across
    # features (Datensatz B has several features per edge, as diff_geo.sh joins pieces per edge and direction)
    for item in result:
        item["geometry"] = shapely.ops.substring(item["line"], item["start"], item["end"])
        item["length"] = item["end"] - item["start"]
    groups = {}
    for item in result:
        row = rows_own[item["feature"]]
        groups.setdefault((row["element_nr"], row["ri"], item["key"]), []).append(item)
    merged = []
    for items in groups.values():
        chains = []
        for item in items:
            coords = list(item["geometry"].coords)
            first, last = shapely.Point(coords[0]), shapely.Point(coords[-1])
            for chain in chains:
                if chain["last"].distance(first) <= JOIN_M:
                    chain["items"].append(item)
                    chain["last"] = last
                    break
                if chain["first"].distance(last) <= JOIN_M:
                    chain["items"].insert(0, item)
                    chain["first"] = first
                    break
            else:
                chains.append({"items": [item], "first": first, "last": last})
        for chain in chains:
            head = chain["items"][0]
            lines = [item["geometry"] for item in chain["items"]]
            joined = shapely.line_merge(MultiLineString(lines)) if len(lines) > 1 else lines[0]
            merged.append({**head, "geometry": joined, "length": sum(item["length"] for item in chain["items"]),
                           "other_nrs": set().union(*(item["other_nrs"] for item in chain["items"]))})

    features = []
    for item in merged:
        row = rows_own[item["feature"]]
        geometry = item["geometry"]
        props = {"ri": row["ri"], "laenge_m": round(item["length"], 1)}
        nrs_other = " | ".join(sorted(item["other_nrs"])) or None
        if item["key"][0] == "only":
            props.update({"art": f"nur in {label_own}",
                          "unterschied": f"kein Stück in {label_other} bis {TOL_M:g} m mit gleicher Richtung",
                          f"element_nr_{label_own}": row["element_nr"], f"element_nr_{label_other}": None})
        else:
            diffs = item["key"][1]
            props.update({"art": "Attribute anders",
                          "unterschied": "; ".join(f"{label}: {va or 'leer'} → {vb or 'leer'}" for _, label, va, vb in diffs),
                          f"element_nr_{label_own}": row["element_nr"], f"element_nr_{label_other}": nrs_other})
            for name, _, va, vb in diffs:
                props[f"{name}_{label_own if side == 'a' else label_other}"] = va
                props[f"{name}_{label_other if side == 'a' else label_own}"] = vb
        features.append((row["element_nr"] or "", row["ri"], item["start"], props, geometry))
    return features


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--label-a", default="lieferung2025")
    parser.add_argument("--label-b", default="lieferung2026")
    parser.add_argument("--rvn", action="store_true", help="only edges with radverkehrsnetz = Radvorrangnetz")
    parser.add_argument("--min-laenge", type=float, default=MIN_SECTION_M,
                        help=f"leave out sections shorter than this many metres (default {MIN_SECTION_M:g}, 0: all)")
    args = parser.parse_args(argv)

    frame_a, frame_b = read(args.a, args.rvn), read(args.b, args.rvn)
    attributes = compared_attributes(frame_a, frame_b, args.label_a, args.label_b)
    pieces_a, pieces_b = pieces(frame_a), pieces(frame_b)
    best_a, best_b = match(pieces_a, pieces_b), match(pieces_b, pieces_a)
    # Attribute differences from side A (each pair once); pieces only in A from A, only in B from B
    found = sections("a", pieces_a, frame_b, best_a, args.label_a, args.label_b, "a", pieces_b, frame_a,
                     attributes=attributes)
    found += [item for item in sections("b", pieces_b, frame_a, best_b, args.label_b, args.label_a, "b", pieces_a,
                                        frame_b, attributes=attributes) if item[3]["art"] != "Attribute anders"]
    all_count, all_km = len(found), sum(item[3]["laenge_m"] for item in found) / 1000
    found = [item for item in found if item[3]["laenge_m"] >= args.min_laenge]
    found.sort(key=lambda item: (item[0], item[1], item[2], item[3]["art"]))
    to_wgs = gpd.GeoSeries([item[4] for item in found], crs=CRS).to_crs("EPSG:4326")
    features = []
    for number, (item, geometry) in enumerate(zip(found, to_wgs), start=1):
        geometry = shapely.set_precision(MultiLineString([geometry]) if isinstance(geometry, LineString) else geometry,
                                         1e-7)
        features.append({"type": "Feature", "properties": {"id": number, **item[3]}, "geometry": mapping(geometry)})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
                        encoding="utf-8")
    arts = {}
    for feature in features:
        art = feature["properties"]["art"]
        arts[art] = arts.get(art, 0) + 1
    km = sum(f["properties"]["laenge_m"] for f in features) / 1000
    print(f"{args.out}: {len(features)} Abschnitte, {km:.1f} km, {arts} (ohne Mindestlänge: {all_count} Abschnitte, "
          f"{all_km:.1f} km; ab {args.min_laenge:g} m)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
