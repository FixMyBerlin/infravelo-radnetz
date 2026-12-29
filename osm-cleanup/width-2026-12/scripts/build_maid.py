#!/usr/bin/env python3
"""
MAID list of the OSM ways of the Radvorrangnetz whose width is missing.

Reads Datensatz B and C of the last processing run (`processing/output/`) and the TILDA export the run used
(`processing/data-raw-tilda/`). Which piece of Datensatz B on an edge direction of the Radvorrangnetz needs a width
is the rule of `processing/helpers/breite.py`, the same as for Datensatz C and the validation: not a crossing
(`Kreuzungsweg`, which includes footway crossings), not mixed traffic on the carriageway, not "Keine
Radinfrastruktur vorhanden" (no OSM way). Each OSM way of such a piece without `width` in
TILDA becomes one task. Ways on an edge direction with 50 m or more without width come first: Datensatz C writes
"[TODO] Breite fehlt" there.

Ways in `skipped_ways.csv` (next to the maid folder) get no task.

The tasks are split into packages of neighbouring Bezirke, each about 12 hours of work at MINUTES_PER_TASK, one
MAID list per package. A task never changes its list, because MAID stores the progress by `list_id` and `task_id`:
`task_packages.csv` holds the package of every task that was ever in a list, also of tasks that left it. Only a task
that is not in this file gets the package of its Bezirk.

    .venv/bin/python -I osm-cleanup/width-2026-12/scripts/build_maid.py processing osm-cleanup/width-2026-12/maid

Next to the out folder it writes `edge_directions.csv`, the edge directions with a missing width, and
`task_packages.csv` with the new tasks added.
"""

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

# Rule for a missing width, shared with the aggregation (Datensatz C) and the validation
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "processing"))
from helpers import bezirke  # noqa: E402
from helpers.breite import MIN_SIGNIFICANT_LENGTH, is_kreuzungsweg, piece_needs_width  # noqa: E402

LIST_ID = "rvn-width-2026-12"
# Measure in infra3D or the aerial image, enter width and source, check the next way
MINUTES_PER_TASK = 6
# Packages of neighbouring Bezirke (Bezirksnummer), about 12 hours each
PACKAGES = [
    ("west", "West", ["05", "04", "06", "07"]),
    ("mitte-suedost", "Mitte und Südost", ["01", "02", "08", "09"]),
    ("nord-ost", "Nord und Ost", ["12", "03", "11", "10"]),
]
# Bezirksnummer -> name, from data/Berlin Bezirke.gpkg (processing/helpers/bezirke.py)
BEZIRK_NAMES = bezirke.names()
TILDA_TABLES = ["bikelanes", "roads", "roadsPathClasses"]
MAX_IMAGES = 20
# Ways we decided not to map, with the reason
SKIPPED_WAYS = Path(__file__).resolve().parents[1] / "skipped_ways.csv"
# Package number of every task that was ever in a list (never remove a row)
TASK_PACKAGES = Path(__file__).resolve().parents[1] / "task_packages.csv"
# 50 m rule of Datensatz C (processing/helpers/breite.py)
GAP_M = MIN_SIGNIFICANT_LENGTH

SHORT_FUEHR = {
    "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)": "Sonstiger Weg",
    "Gemeinsamer Geh- und Radweg mit Z240": "Gemeinsamer Geh- und Radweg",
    'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)': "Gehweg, Radverkehr frei",
    'Fußgängerzone "Radverkehr frei" (Z242 mit Z1022-10)': "Fußgängerzone, Radverkehr frei",
    "Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)": "Bussonderfahrstreifen",
    "Fahrradstraße /-zone (Z 244)": "Fahrradstraße",
    "[TODO] Klärung notwendig": "Führung unklar",
    "[TODO] Führung fehlt": "Führung unklar",
}
ROAD_DE = {
    "footway": "Gehweg/Fußweg",
    "footway_sidewalk": "Gehweg neben der Fahrbahn",
    "footway_steps": "Treppe",
    "path": "Weg (`highway=path`)",
    "cycleway": "Radweg (`highway=cycleway`)",
    "pedestrian": "Fußgängerzone",
    "bridleway": "Reitweg",
    "track": "Wirtschaftsweg",
}


def short_fuehr(fuehr: str) -> str:
    return SHORT_FUEHR.get(fuehr, fuehr)


def road_de(road: str, key: str) -> str:
    if key != "width":
        return "Fahrbahn, Radweg an der Straßenlinie erfasst"
    return ROAD_DE.get(road, f"`{road}`")


def pieces_needing_width(segments: pd.DataFrame) -> pd.Series:
    """Pieces that need a width (processing/helpers/breite.py) and have an OSM way."""
    return piece_needs_width(segments["fuehr"], segments["tilda_category"]) & segments["tilda_id"].notna()


def skipped_tilda_ids() -> set[str]:
    """TILDA ids of the ways in skipped_ways.csv."""
    skipped = pd.read_csv(SKIPPED_WAYS, dtype=str, keep_default_na=False)
    return {
        f"way/{way}/cycleway/{side}" if side else f"way/{way}" for way, side in zip(skipped["way"], skipped["side"])
    }


def way_key(tilda_id: str) -> str:
    """Tag key of the width: `width`, or `cycleway:right:width` for `way/<id>/cycleway/right`."""
    parts = tilda_id.split("/")
    return "width" if len(parts) == 2 else f"{parts[2]}:{parts[3]}:width"


def task_id(tilda_id: str) -> str:
    parts = tilda_id.split("/")
    return f"way-{parts[1]}" if len(parts) == 2 else f"way-{parts[1]}-{parts[2]}-{parts[3]}"


def image_ids(row) -> list[str]:
    ids: list[str] = []
    for column in ("mapillary", "mapillary_forward", "mapillary_backward"):
        for value in str(row.get(column) or "").split(";"):
            value = value.strip()
            if value.isdigit() and len(value) <= 20 and value not in ids:
                ids.append(value)
    return ids[:MAX_IMAGES]


def describe(way, group: pd.DataFrame, gap: bool, key: str) -> str:
    kinds = ", ".join(sorted({short_fuehr(f) for f in group["fuehr"]}))
    lines = [
        f"Im Radvorrangnetz fehlt für diesen Weg die Breite. OSM hat kein `{key}`.",
        "",
        f"- Art in OSM: {road_de(way['road'], key)}",
        f"- Führung im Netz: {kinds}",
        f"- Länge im Netz: {group['Länge'].sum():.0f} m auf {group['element_nr'].nunique()} Kante(n)",
    ]
    if gap:
        lines.append(f"- Auf der Kante fehlt die Breite auf {GAP_M:.0f} m oder mehr.")
    if key != "width":
        side = "rechts" if ":right:" in key else "links"
        lines.append(f"- Der Radweg ist an der Straßenlinie erfasst, {side} in Linienrichtung: `{key}`.")
    lines += [
        "",
        f"Miss die nutzbare Breite (infra3D, Luftbild oder vor Ort) und trage sie im Tag-Editor als `{key}` in "
        'Metern ein, dazu die Quelle, z. B. [copyable "source:width=infra3D"]. '
        "Danach „Erledigt“. Lässt sich die Breite aus infra3D, Luftbild und Fotos nicht ermitteln, "
        "klicke „Ignorieren“.",
    ]
    return "\n".join(lines)


def build(processing: Path):
    b = gpd.read_file(f"/vsigzip/{processing / 'output' / 'snapping_converted_bikelanes.geojson.gz'}")
    c = pyogrio.read_dataframe(processing / "output" / "aggregated_rvn_final.gpkg", read_geometry=False)
    tilda = pd.concat(
        [
            gpd.read_file(processing / "data-raw-tilda" / f"{table}.fgb").assign(table=table)
            for table in TILDA_TABLES
        ],
        ignore_index=True,
    ).drop_duplicates("id")
    ways = tilda.set_index("id")
    without_width = ways["width"].isna() & ways["width_effective"].isna()

    b = pd.DataFrame(b.drop(columns="geometry"))
    b["road"] = b["tilda_id"].map(ways["road"])
    edges = c[~c["fuehr"].map(is_kreuzungsweg).astype(bool)][
        ["element_nr", "ri", "fuehr", "breite", "Länge", "Bezirksnummer", "strassenname"]
    ]
    pieces = b[pieces_needing_width(b)].merge(edges[["element_nr", "ri"]], on=["element_nr", "ri"])
    pieces = pieces[pieces["tilda_id"].map(without_width).fillna(False).astype(bool)]
    pieces = pieces[~pieces["tilda_id"].isin(skipped_tilda_ids())]

    missing = pieces.groupby(["element_nr", "ri"])["Länge"].sum().rename("fehlt_m").reset_index()
    missing["luecke_50m"] = missing["fehlt_m"] >= GAP_M
    pieces = pieces.merge(missing, on=["element_nr", "ri"])

    tasks = []
    for tilda_id, group in pieces.groupby("tilda_id"):
        way = ways.loc[tilda_id]
        key = way_key(tilda_id)
        way_edges = edges.merge(group[["element_nr", "ri"]].drop_duplicates(), on=["element_nr", "ri"])
        name = way.get("name") if pd.notna(way.get("name")) else None
        name = name or next((s for s in way_edges["strassenname"].dropna() if s), None)
        bezirk = way_edges["Bezirksnummer"].dropna()
        gap = bool(group["luecke_50m"].any())
        geometry = json.loads(json.dumps(way.geometry.__geo_interface__), parse_float=lambda v: round(float(v), 7))
        properties = {
            "task_id": task_id(tilda_id),
            "title": f"{name or road_de(way['road'], key)}: Breite fehlt",
            "description": describe(way, group, gap, key),
            "osm": ["/".join(tilda_id.split("/")[:2])],
            "links": ["https://wiki.openstreetmap.org/wiki/DE:Key:width"],
            "mapillary": image_ids(way),
            "road": way["road"],
            "fuehr": short_fuehr(group["fuehr"].iloc[0]),
            "luecke_50m": gap,
            "bezirk": str(bezirk.iloc[0]) if len(bezirk) else "",
            "element_nr": sorted(way_edges["element_nr"].unique().tolist()),
            "laenge_m": round(float(group["Länge"].sum()), 1),
        }
        if not properties["mapillary"]:
            del properties["mapillary"]
        tasks.append({"type": "Feature", "geometry": geometry, "properties": properties})
    tasks.sort(
        key=lambda t: (
            not t["properties"]["luecke_50m"],
            t["properties"]["bezirk"],
            t["properties"]["title"],
            t["properties"]["task_id"],
        )
    )

    task_ids = {t["properties"]["task_id"] for t in tasks}
    causes = missing.merge(edges, on=["element_nr", "ri"])
    causes["fuehr"] = causes["fuehr"].map(short_fuehr)
    causes["osm_ways"] = [
        ";".join(sorted({w for w in pieces[(pieces["element_nr"] == e) & (pieces["ri"] == r)]["tilda_id"]
                         if task_id(w) in task_ids}))
        for e, r in zip(causes["element_nr"], causes["ri"])
    ]
    causes = causes.rename(columns={"breite": "breite_c", "Länge": "laenge_m"})[
        ["element_nr", "ri", "fuehr", "laenge_m", "breite_c", "fehlt_m", "luecke_50m", "osm_ways"]
    ].sort_values(["element_nr", "ri"])

    stats = {
        "tasks": len(tasks),
        "tasks_gap_50m": sum(t["properties"]["luecke_50m"] for t in tasks),
        "missing_km": round(float(pieces["Länge"].sum()) / 1000, 1),
        "edge_directions": len(causes),
        "edge_directions_gap_50m": int(causes["luecke_50m"].sum()),
        "by_fuehr": pd.Series([t["properties"]["fuehr"] for t in tasks]).value_counts().to_dict(),
        "by_road": pd.Series([t["properties"]["road"] for t in tasks]).value_counts().to_dict(),
        "with_images": sum("mapillary" in t["properties"] for t in tasks),
    }
    return tasks, causes, stats


def read_task_packages(path: Path = TASK_PACKAGES) -> dict[str, int]:
    """Package number by task_id, of every task that was ever in a list."""
    return pd.read_csv(path, dtype={"task_id": str, "package": int}).set_index("task_id")["package"].to_dict()


def assign_packages(tasks, known: dict[str, int]) -> dict[str, int]:
    """Package number by task_id: a known task keeps its package, a new one gets the package of its Bezirk.

    The result also holds the known tasks that are not in `tasks`, so they return to the same list.
    """
    by_bezirk = {b: number for number, (_, _, codes) in enumerate(PACKAGES, start=1) for b in codes}
    assigned = dict(known)
    unknown = set()
    for task in tasks:
        task_id_, bezirk = task["properties"]["task_id"], task["properties"]["bezirk"]
        if task_id_ in assigned:
            continue
        if bezirk in by_bezirk:
            assigned[task_id_] = by_bezirk[bezirk]
        else:
            unknown.add(bezirk)
    if unknown:
        sys.exit(f"Tasks without a package, Bezirk {sorted(unknown)}")
    return assigned


def packages(tasks, assigned: dict[str, int]):
    """Split the tasks into the PACKAGES, in task order."""
    for number, (slug, title, bezirke) in enumerate(PACKAGES, start=1):
        package = [t for t in tasks if assigned[t["properties"]["task_id"]] == number]
        hours = len(package) * MINUTES_PER_TASK / 60
        names = ", ".join(BEZIRK_NAMES[b] for b in bezirke)
        header = {
            "version": 1,
            "list_id": f"{LIST_ID}-{number}",
            "title": f"Radvorrangnetz Berlin: fehlende Breiten, Paket {number} {title}",
            "description": (
                f"Wege im Radvorrangnetz Berlin ({names}), für die OSM keine Breite hat. "
                f"{len(package)} Aufgaben, etwa {hours:.0f} Stunden. Je Aufgabe ein OSM-Weg: "
                "Breite messen (infra3D, Luftbild) und eintragen, dann „Erledigt“. Lässt sich keine Breite "
                "ermitteln, „Ignorieren“. Zuerst kommen Wege an Abschnitten, denen auf "
                f"{GAP_M:.0f} m oder mehr die Breite fehlt.\n\n"
                "Am Ende im Menü „⋯“ der Liste die ignorierten Aufgaben herunterladen und an das Ticket hängen."
            ),
        }
        yield f"{LIST_ID}-{number}-{slug}.json", header, package, hours


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("processing", type=Path, help="processing/ folder of infravelo-radnetz")
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args()
    known = read_task_packages()
    tasks, causes, stats = build(args.processing)
    assigned = assign_packages(tasks, known)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    causes.to_csv(args.out_dir.parent / "edge_directions.csv", index=False)
    pd.DataFrame(sorted(assigned.items()), columns=["task_id", "package"]).to_csv(
        args.out_dir.parent / "task_packages.csv", index=False
    )
    stats["packages"] = {}
    for file_name, header, package, hours in packages(tasks, assigned):
        out = args.out_dir / file_name
        out.write_text(
            json.dumps({"type": "FeatureCollection", "maid_tasks": header, "features": package},
                       ensure_ascii=False, indent=1)
            + "\n"
        )
        stats["packages"][file_name] = {
            "tasks": len(package),
            "tasks_gap_50m": sum(t["properties"]["luecke_50m"] for t in package),
            "hours": round(hours, 1),
        }
    json.dump(stats, sys.stdout, ensure_ascii=False, indent=1)
    print(f"\n{len(tasks)} tasks in {len(PACKAGES)} packages -> {args.out_dir}")


if __name__ == "__main__":
    main()
