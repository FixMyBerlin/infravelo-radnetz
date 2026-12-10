#!/usr/bin/env python3
"""
MAID list of the OSM ways of the Radvorrangnetz whose width is missing.

Reads Datensatz B and C of the last processing run (`processing/output/`) and the TILDA export the run used
(`processing/data-raw-tilda/`). A piece of Datensatz B on an edge direction of the Radvorrangnetz needs a width
unless it is a crossing (`Kreuzungsweg`, or a TILDA way whose `road` ends in `_crossing`), mixed traffic on the
carriageway or "Keine Radinfrastruktur vorhanden" (no OSM way). Each OSM way of such a piece without `width` in
TILDA becomes one task. Ways on an edge direction with 50 m or more without width come first: Datensatz C writes
"[TODO] Breite fehlt" there.

    .venv/bin/python -I osm-cleanup/width-2026-12/scripts/build_maid.py processing osm-cleanup/width-2026-12/maid

Next to the out folder it writes `edge_directions.csv`, the edge directions with a missing width.
"""

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

LIST_ID = "rvn-width-2026-12"
FILE_NAME = f"{LIST_ID}.json"
TILDA_TABLES = ["bikelanes", "roads", "roadsPathClasses"]
MAX_IMAGES = 20
# Same threshold as MIN_SIGNIFICANT_LENGTH in processing/start_aggregation.py
GAP_M = 50.0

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


def is_crossing(fuehr: pd.Series, road: pd.Series) -> pd.Series:
    return fuehr.fillna("").str.startswith("Kreuzungsweg") | road.fillna("").str.endswith("_crossing")


def needs_width(segments: pd.DataFrame) -> pd.Series:
    """Pieces that need a width: not a crossing, not mixed traffic, with an OSM way."""
    fuehr = segments["fuehr"].fillna("")
    return (
        ~is_crossing(segments["fuehr"], segments["road"])
        & ~fuehr.str.contains("Mischverkehr")
        & (fuehr != "Keine Radinfrastruktur vorhanden")
        & segments["tilda_id"].notna()
    )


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
    edges = c[~c["fuehr"].fillna("").str.startswith("Kreuzungsweg")][
        ["element_nr", "ri", "fuehr", "breite", "Länge", "Bezirksnummer", "strassenname"]
    ]
    pieces = b[needs_width(b)].merge(edges[["element_nr", "ri"]], on=["element_nr", "ri"])
    pieces = pieces[pieces["tilda_id"].map(without_width).fillna(False).astype(bool)]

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


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("processing", type=Path, help="processing/ folder of infravelo-radnetz")
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args()
    tasks, causes, stats = build(args.processing)
    header = {
        "version": 1,
        "list_id": LIST_ID,
        "title": "Radvorrangnetz Berlin: fehlende Breiten",
        "description": (
            "Wege im Radvorrangnetz Berlin, für die OSM keine Breite hat. Je Aufgabe ein OSM-Weg: "
            "Breite messen (infra3D, Luftbild) und eintragen, dann „Erledigt“. Lässt sich keine Breite ermitteln, "
            "„Ignorieren“. Zuerst kommen Wege an Abschnitten, denen auf "
            f"{GAP_M:.0f} m oder mehr die Breite fehlt.\n\n"
            "Am Ende im Menü „⋯“ der Liste die ignorierten Aufgaben herunterladen und an das Ticket hängen."
        ),
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    causes.to_csv(args.out_dir.parent / "edge_directions.csv", index=False)
    out = args.out_dir / FILE_NAME
    out.write_text(
        json.dumps({"type": "FeatureCollection", "maid_tasks": header, "features": tasks}, ensure_ascii=False, indent=1)
        + "\n"
    )
    json.dump(stats, sys.stdout, ensure_ascii=False, indent=1)
    print(f"\n{len(tasks)} tasks -> {out}")


if __name__ == "__main__":
    main()
