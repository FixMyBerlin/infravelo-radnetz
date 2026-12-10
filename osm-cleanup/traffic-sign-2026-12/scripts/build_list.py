#!/usr/bin/env python3
"""
List of the shared and segregated foot and cycle paths of the Radvorrangnetz whose OSM way has no `traffic_sign`.

Reads Datensatz B of the last processing run (`processing/output/snapping_converted_bikelanes.fgb`) and the TILDA
export the run used (`processing/data-raw-tilda/bikelanes.fgb`), asks the OSM API for the current tags of the ways,
looks at the ways that continue each way at both ends (gap check) and at the cycling signs Mapillary found nearby
(vizsim/mapillary_trafficsigns, images of the signs from the Mapillary Graph API).

    .venv/bin/python -I osm-cleanup/traffic-sign-2026-12/scripts/build_list.py \
        processing osm-cleanup/qa-tools/maxspeed/data/vizsim/mapillary_traffic-signs_DE-BE_latest.parquet \
        osm-cleanup/traffic-sign-2026-12

Writes `ways.csv` (all candidates, with why a way dropped out) and `issue-list.md` (the checklist for the issue)
into the out folder. The Graph API needs `MAPILLARY_TOKEN` in `osm-cleanup/qa-tools/.env`; its answers are cached
in `<out>/data/mapillary-features/`. Without a token the list has no sign images.
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, Point

CRS = "EPSG:25833"
FAMILIES = ["footAndCyclewayShared", "footAndCyclewaySegregated"]
FAMILY_LABEL = {
    "footAndCyclewayShared": "gemeinsamer Geh- und Radweg",
    "footAndCyclewaySegregated": "getrennter Geh- und Radweg",
}
# A neighbour touches the way when one of its ends is at most this far from an end of the way
TOUCH_M = 1.5
# A neighbour continues the way when its direction turns at most this much
MAX_TURN_DEG = 45
# Only a way up to this length between two neighbours with the same sign gets a proposal
MAX_GAP_M = 150
# A Mapillary sign belongs to the way when it is at most this far from its line, seen in the last 24 months
SIGN_DISTANCE_M = 25
SIGN_MONTHS = 24

# Mapillary object values of the signs that decide on a path for bicycles and pedestrians
SIGN_LABELS = {
    "regulatory--bicycles-only--g1": "Z 237",
    "regulatory--bicycles-only--g2": "Z 237",
    "regulatory--end-of-bicycles-only--g1": "Ende Z 237",
    "regulatory--end-of-bicycles-only--g2": "Ende Z 237",
    "regulatory--shared-path-pedestrians-and-bicycles--g1": "Z 240",
    "regulatory--shared-path-bicycles-and-pedestrians--g1": "Z 240",
    "regulatory--end-of-shared-path-pedestrians-and-bicycles--g1": "Ende Z 240",
    "regulatory--end-of-shared-path-bicycles-and-pedestrians--g1": "Ende Z 240",
    "regulatory--dual-path-bicycles-and-pedestrians--g1": "Z 241",
    "regulatory--dual-path-pedestrians-and-bicycles--g1": "Z 241",
    "regulatory--end-of-dual-path-pedestrians-and-bicycles--g1": "Ende Z 241",
    "regulatory--pedestrians-only--g1": "Z 239",
    "regulatory--pedestrians-only--g2": "Z 239",
    "complementary--except-bicycles--g1": "1022-10 Radfahrer frei",
    "regulatory--road-closed-to-vehicles--g3": "Z 250",
    "regulatory--no-bicycles--g1": "Z 254",
}
# Signs the Mapillary web app shows in the links (the cycling filter of TILDA plus Z 239 and Z 250)
MAPILLARY_FILTER = [
    "regulatory--bicycles-only--g1",
    "regulatory--shared-path-pedestrians-and-bicycles--g1",
    "regulatory--shared-path-bicycles-and-pedestrians--g1",
    "regulatory--dual-path-bicycles-and-pedestrians--g1",
    "regulatory--dual-path-pedestrians-and-bicycles--g1",
    "regulatory--pedestrians-only--g1",
    "complementary--except-bicycles--g1",
    "regulatory--road-closed-to-vehicles--g3",
]

MAID_URL = "https://osm-editor-kit.github.io/maid/maid-bicycle/"


def mapillary_map_url(lon: float, lat: float) -> str:
    """Mapillary web app at a point, with only the cycling signs on the map."""
    query = [("lat", f"{lat:.6f}"), ("lng", f"{lon:.6f}"), ("z", "18"), ("focus", "map"), ("showNerf", "false")]
    query += [("trafficSign[]", value) for value in MAPILLARY_FILTER]
    return "https://www.mapillary.com/app/?" + urllib.parse.urlencode(query)


def maid_url(osm_way_id: int, lon: float, lat: float, photos_from: date) -> str:
    """Maid with the way selected, TILDA's bicycle lens and the Mapillary sign dots on (the view of the maxspeed list)."""
    query = [
        ("map", f"19/{lat:.6f}/{lon:.6f}"),
        ("lens", "bike-infrastructure"),
        ("photo_overlay", "mapillary-signs"),
        ("photo_type", "flat,panoramic"),
        ("photo_dates", f"{photos_from.isoformat()}_"),
        ("bg", "Berlin-2026"),
        ("overlays", "none"),
        ("id", f"w{osm_way_id}"),
    ]
    return MAID_URL + "?" + urllib.parse.urlencode(query, safe="/,_")


# --- Ways and tags ---


def family_of(category) -> str | None:
    if not isinstance(category, str):
        return None
    return next((family for family in FAMILIES if category.startswith(family)), None)


def base_way(tilda_id: str) -> str:
    """`way/1/cycleway/right` gives `way/1`."""
    return "/".join(tilda_id.split("/")[:2])


def tag_key(tilda_id: str) -> str:
    """Key to set: `traffic_sign`, or `cycleway:right:traffic_sign` for a cycleway mapped on the road line."""
    parts = tilda_id.split("/")
    return ":".join(parts[2:] + ["traffic_sign"])


def text(value) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    value = str(value).strip()
    return value or None


def fetch_osm_tags(way_ids: list[int]) -> dict[int, dict]:
    tags = {}
    for start in range(0, len(way_ids), 100):
        chunk = ",".join(str(way_id) for way_id in way_ids[start : start + 100])
        request = urllib.request.Request(
            f"https://api.openstreetmap.org/api/0.6/ways.json?ways={chunk}",
            headers={"User-Agent": "infravelo-radnetz-qa"},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            for element in json.load(response)["elements"]:
                tags[element["id"]] = element.get("tags", {})
    return tags


# --- Gap check (coordinates in metres) ---


def ends(line: LineString):
    coords = list(line.coords)
    return coords[0], coords[-1]


def outward_bearing(line: LineString, end: str) -> float:
    """Direction in degrees in which the line leaves at one end, measured over the last 5 m."""
    length = line.length
    if end == "start":
        tip, inner = line.interpolate(0), line.interpolate(min(5, length))
    else:
        tip, inner = line.interpolate(length), line.interpolate(max(length - 5, 0))
    return math.degrees(math.atan2(tip.y - inner.y, tip.x - inner.x))


def turn(a: float, b: float) -> float:
    diff = abs(a - b) % 360
    return 360 - diff if diff > 180 else diff


def continuation(tilda_id: str, line: LineString, end: str, raw: gpd.GeoDataFrame):
    """The TILDA way that continues `line` at one end: it touches with one of its ends and turns at most 45°."""
    tip = Point(ends(line)[0 if end == "start" else 1])
    out = outward_bearing(line, end)
    best = None
    for _, neighbour in raw.iloc[raw.sindex.query(tip.buffer(TOUCH_M))].iterrows():
        if base_way(neighbour.id) == base_way(tilda_id):
            continue
        geometry = neighbour.geometry
        if geometry.geom_type != "LineString":
            continue
        for n_end, coords in zip(("start", "end"), ends(geometry)):
            if tip.distance(Point(coords)) > TOUCH_M:
                continue
            onward = (outward_bearing(geometry, n_end) + 180) % 360
            turn_deg = turn(out, onward)
            if turn_deg <= MAX_TURN_DEG and (best is None or turn_deg < best[1]):
                best = (neighbour, turn_deg)
    return best[0] if best else None


def neighbour_text(neighbour, family: str) -> str:
    if neighbour is None:
        return "kein anschließender Weg"
    kind = "gleiche Wegart" if family_of(neighbour.category) == family else f"andere Wegart `{neighbour.category}`"
    if text(neighbour.traffic_sign):
        value = f"`traffic_sign={text(neighbour.traffic_sign)}`"
    elif text(neighbour.traffic_sign_forward) or text(neighbour.traffic_sign_backward):
        value = "Schild je Richtung"
    else:
        value = "ohne `traffic_sign`"
    return f"[{neighbour.id}](https://www.openstreetmap.org/{base_way(neighbour.id)}) ({kind}, {value})"


def gap_check(family: str, length_m: float, before, after):
    """Proposal when the way is short and both neighbours of the same kind carry the same `traffic_sign`."""

    def usable(neighbour):
        if neighbour is None or family_of(neighbour.category) != family:
            return None
        if text(neighbour.traffic_sign_forward) or text(neighbour.traffic_sign_backward):
            return None
        return text(neighbour.traffic_sign)

    a, b = usable(before), usable(after)
    sides = f"davor {neighbour_text(before, family)}, dahinter {neighbour_text(after, family)}"
    if a and a == b and length_m <= MAX_GAP_M:
        return a, f"Lückenschluss: davor und dahinter `{a}` ({before.id}, {after.id})"
    if a and a == b:
        return None, f"davor und dahinter `{a}`, aber {round(length_m)} m lang: {sides}"
    return None, sides


# --- Mapillary ---


def read_token(repo: Path) -> str | None:
    env = repo / "osm-cleanup" / "qa-tools" / ".env"
    if not env.exists():
        return None
    for line in env.read_text().splitlines():
        if line.startswith("MAPILLARY_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"') or None
    return None


def feature_images(feature_id: str, token: str | None, cache: Path) -> list[dict]:
    """Images that show one sign, newest first (Graph API, cached)."""
    path = cache / f"{feature_id}.json"
    if path.exists():
        data = json.loads(path.read_text())
    elif token:
        query = urllib.parse.urlencode({"fields": "id,images{id,captured_at}", "access_token": token})
        data = None
        for attempt in range(4):
            try:
                with urllib.request.urlopen(f"https://graph.mapillary.com/{feature_id}?{query}", timeout=60) as r:
                    data = json.load(r)
                break
            except Exception as error:  # noqa: BLE001
                if getattr(error, "code", None) == 400:
                    break
                time.sleep(2 * (attempt + 1))
        cache.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        time.sleep(0.12)
    else:
        return []
    images = ((data or {}).get("images") or {}).get("data") or []
    return sorted(images, key=lambda image: image["captured_at"], reverse=True)


def month_year(milliseconds: int) -> str:
    months = "Jan. Feb. März Apr. Mai Juni Juli Aug. Sep. Okt. Nov. Dez.".split()
    moment = datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc)
    return f"{months[moment.month - 1]} {moment.year}"


# --- Main ---


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("processing", type=Path)
    parser.add_argument("vizsim", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[3]

    export = json.loads((args.processing / "data-raw-tilda" / "tilda_export.json").read_text())
    as_of = date.fromisoformat(export["bikelanes"].rsplit("_", 1)[1][:10])

    b = gpd.read_file(args.processing / "output" / "snapping_converted_bikelanes.fgb")
    family = b.tilda_category.map(family_of)
    empty_sign = b.tilda_traffic_sign.isna() | (b.tilda_traffic_sign.astype(str).str.strip() == "")
    crossing = b.fuehr.fillna("").str.startswith("Kreuzungsweg")
    pieces = b[family.notna() & empty_sign & ~crossing].copy()
    pieces["family"] = pieces.tilda_category.map(family_of)
    by_way = (
        pieces.groupby("tilda_id")
        .agg(
            family=("family", "first"),
            element_nr=("element_nr", lambda values: ";".join(sorted(set(values)))),
            gruenanlage=("in_gruenanlage", lambda values: "; ".join(sorted({v for v in values if text(v)}))),
        )
        .reset_index()
    )
    edges = pieces.groupby("family").element_nr.nunique().to_dict()
    print(f"{len(by_way)} ways, edges per family: {edges}", file=sys.stderr)

    raw = gpd.read_file(args.processing / "data-raw-tilda" / "bikelanes.fgb", layer="infravelo").to_crs(CRS)
    raw_by_id = raw.set_index("id")
    osm = fetch_osm_tags(sorted({int(base_way(i).split("/")[1]) for i in by_way.tilda_id}))

    signs = gpd.read_parquet(args.vizsim)
    since = (as_of - timedelta(days=round(SIGN_MONTHS * 30.44))).isoformat()
    signs = signs[signs.value.isin(SIGN_LABELS) & (signs.last_seen_at >= since)].to_crs(CRS)
    token = read_token(repo)
    cache = args.out / "data" / "mapillary-features"

    rows = []
    for way in by_way.itertuples():
        tilda = raw_by_id.loc[way.tilda_id]
        osm_id = int(base_way(way.tilda_id).split("/")[1])
        tags = osm.get(osm_id, {})
        key = tag_key(way.tilda_id)
        line = tilda.geometry if tilda.geometry.geom_type == "LineString" else list(tilda.geometry.geoms)[0]
        mid = gpd.GeoSeries([line.interpolate(0.5, normalized=True)], crs=CRS).to_crs("EPSG:4326")[0]
        row = {
            "tilda_id": way.tilda_id,
            "osm_way": osm_id,
            "tag": key,
            "family": way.family,
            "category": tilda.category,
            "name": text(tilda["name"]) or text(tilda.get("road_name")) or "",
            "length_m": round(line.length),
            "element_nr": way.element_nr,
            "gruenanlage": way.gruenanlage,
            "lon": round(mid.x, 6),
            "lat": round(mid.y, 6),
            "dropped": "",
            "proposal": "",
            "reason": "",
            "signs": "",
            "sign_images": "",
        }
        directional = [f"{k}={v}" for k, v in tags.items() if k.startswith(f"{key}:")]
        tilda_directional = text(tilda.traffic_sign_forward) or text(tilda.traffic_sign_backward)
        if tilda_directional or directional:
            row["dropped"] = "hat Schild je Richtung: " + (
                "; ".join(directional) if directional else "TILDA traffic_sign_forward/backward"
            )
        elif tags.get(key):
            row["dropped"] = f"inzwischen in OSM: {key}={tags[key]}"
        elif tags.get("highway") == "construction":
            row["dropped"] = "in OSM highway=construction (gesperrt, im Bau)"
        if not row["dropped"]:
            before = continuation(way.tilda_id, line, "start", raw)
            after = continuation(way.tilda_id, line, "end", raw)
            value, reason = gap_check(way.family, line.length, before, after)
            row["proposal"] = value or ""
            row["reason"] = reason
            near = signs[signs.distance(line) <= SIGN_DISTANCE_M]
            labels, images = {}, []
            for sign in near.sort_values("last_seen_at", ascending=False).itertuples():
                label = SIGN_LABELS[sign.value]
                labels[label] = labels.get(label, 0) + 1
                found = feature_images(str(sign.id), token, cache)
                if found and len(images) < 3:
                    images.append(f"{label}|{found[0]['id']}|{month_year(found[0]['captured_at'])}")
            row["signs"] = "; ".join(f"{label} ×{count}" for label, count in labels.items())
            row["sign_images"] = ";".join(images)
        rows.append(row)

    table = pd.DataFrame(rows)
    table["has_images"] = table.sign_images != ""
    table = table.sort_values(
        ["dropped", "proposal", "has_images", "length_m"], ascending=[True, False, False, False]
    ).drop(columns="has_images")
    args.out.mkdir(parents=True, exist_ok=True)
    table.to_csv(args.out / "ways.csv", index=False)
    (args.out / "issue-list.md").write_text(issue_list(table, as_of))
    kept = table[table.dropped == ""]
    print(
        f"{len(kept)} ways in the list ({(kept.proposal != '').sum()} with proposal, "
        f"{(kept.sign_images != '').sum()} with sign images), {len(table) - len(kept)} dropped",
        file=sys.stderr,
    )
    return 0


def entry(row, photos_from: date) -> str:
    name = f"**{row['name']}**" if row["name"] else "**ohne Name**"
    green = f", Grünanlage {row['gruenanlage']}" if row["gruenanlage"] else ""
    head = (
        f"- [ ] {name} [way/{row['osm_way']}]({maid_url(row['osm_way'], row['lon'], row['lat'], photos_from)})"
        f" – {FAMILY_LABEL[row['family']]}, {row['length_m']} m{green}"
    )
    lines = [head]
    if row["tag"] != "traffic_sign":
        lines.append(f"  - Weg an der Straße: `{row['tag']}` an der Straße setzen")
    if row["proposal"]:
        lines.append(f"  - **Vorschlag `{row['tag']}={row['proposal']}`**. {row['reason']}")
    else:
        lines.append(f"  - Schild recherchieren. Nachbarwege: {row['reason']}")
    mapillary = f"[Mapillary mit Radschildern]({mapillary_map_url(row['lon'], row['lat'])})"
    if row["sign_images"]:
        images = ", ".join(
            f"[{label} ({when})](https://www.mapillary.com/app/?pKey={image_id}&focus=photo)"
            for label, image_id, when in (item.split("|") for item in row["sign_images"].split(";"))
        )
        lines.append(f"  - Schilder in 25 m: {row['signs']}. Bilder: {images}. {mapillary}")
    else:
        lines.append(f"  - Keine Radschilder auf Mapillary in 25 m. {mapillary}")
    return "\n".join(lines)


def issue_list(table: pd.DataFrame, as_of: date) -> str:
    kept = table[table.dropped == ""]
    photos_from = as_of - timedelta(days=round(SIGN_MONTHS * 30.44))
    parts = [f"<!-- generated by build_list.py, TILDA export {as_of.isoformat()} -->"]
    groups = [
        ("Mit Vorschlag (Lückenschluss)", kept[kept.proposal != ""]),
        ("Schild recherchieren, Schilder auf Mapillary", kept[(kept.proposal == "") & (kept.sign_images != "")]),
        ("Schild recherchieren, ohne Schilder auf Mapillary", kept[(kept.proposal == "") & (kept.sign_images == "")]),
    ]
    for title, group in groups:
        if len(group):
            parts.append(f"## {title} ({len(group)})\n\n" + "\n".join(entry(row, photos_from) for _, row in group.iterrows()))
    dropped = table[table.dropped != ""]
    if len(dropped):
        parts.append(
            f"## Nicht in der Liste ({len(dropped)})\n\n"
            + "\n".join(
                f"- [way/{row['osm_way']}](https://www.openstreetmap.org/way/{row['osm_way']}) "
                f"{row['name'] or 'ohne Name'}: {row['dropped']}"
                for _, row in dropped.iterrows()
            )
        )
    return "\n\n".join(parts) + "\n"


if __name__ == "__main__":
    sys.exit(main())
