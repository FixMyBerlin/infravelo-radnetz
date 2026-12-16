#!/usr/bin/env python3
"""
MAID list of the OSM ways of the Radvorrangnetz whose surface gives no Oberflächenmaterial (`ofm`).

Reads Datensatz B and C of the renewed network (`processing/output/snapping_converted_bikelanes_ren.fgb`,
`processing/output/aggregated_rvn_final_ren.gpkg`) and the TILDA export the run used (`processing/data-raw-tilda/`).
A piece of Datensatz B on an edge direction of the Radvorrangnetz needs a surface unless it is a crossing (Datensatz C
leaves crossings out of `ofm`) or "Keine Radinfrastruktur vorhanden" (no OSM way). A piece whose `ofm` is none of the five classes with a
Datenstandardnummer (NULL, "Sonstige", "NICHT-GEFUNDEN", "[TODO] Fehlt") has a gap: the rule is processing/helpers/ofm.py. Each OSM way of such a piece
becomes one task, except ways whose `surface` is a real material without an `ofm` class (`wood`, `metal`): mapping
cannot fix those, the README lists them.

    .venv/bin/python -I osm-cleanup/surface-2026-12/scripts/build_maid.py processing osm-cleanup/surface-2026-12/maid

Next to the out folder it writes `edge_directions.csv`, the edge directions with a piece without `ofm`.
"""

import argparse
import json
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "processing"))
# The rule for a missing ofm, shared with the validation
from helpers.breite import NO_INFRA, is_kreuzungsweg  # noqa: E402
from helpers.ofm import has_class, ofm_missing  # noqa: E402

LIST_ID = "rvn-surface-2026-12"
FILE_NAME = f"{LIST_ID}.json"
# The smoothness list comes in packages: rvn-smoothness-2026-12-<n>.json
SMOOTHNESS_DIR = Path(__file__).resolve().parents[2] / "smoothness-2026-12" / "maid"
TILDA_TABLES = ["bikelanes", "roads", "roadsPathClasses"]
NETWORK = "Radvorrangnetz"
# Real materials without an `ofm` class: a question for the rules, not for mappers
NO_CLASS = {"wood", "metal"}

SHORT_FUEHR = {
    "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)": "Sonstiger Weg",
    "Gemeinsamer Geh- und Radweg mit Z240": "Gemeinsamer Geh- und Radweg",
    'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)': "Gehweg, Radverkehr frei",
    "Mischverkehr mit motorisiertem Verkehr": "Mischverkehr auf der Fahrbahn",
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
    "service_road": "Erschließungsweg (`highway=service`)",
    "residential": "Wohnstraße",
}
# Sett sizes: OSM has only `surface=sett`, the size goes into `sett:length` (m). TILDA drops `surface=mosaic_sett` and
# `surface=small_sett` (https://github.com/FixMyBerlin/private-issues/issues/3961)
SETT_LENGTH = {"mosaic_sett": "0.05", "small_sett": "0.1", "sett": "0.15"}
# (option id, label, description); the id is the `surface` value except for SETT_LENGTH. MAID allows at most 10 options
SURFACES = [
    ("asphalt", "Asphalt", None),
    ("concrete", "Beton", "Gegossener Beton ohne Fugen."),
    ("concrete:plates", "Betonplatten", "Große Betonplatten mit Fugen."),
    ("paving_stones", "Pflastersteine / Platten", "Gleichmäßige, flache Steine oder Gehwegplatten (Berliner Platte)."),
    ("mosaic_sett", "Mosaikpflaster", "Kleine Natursteine, etwa 5 cm."),
    ("small_sett", "Kleinsteinpflaster", "Behauene Natursteine, etwa 10 cm."),
    ("sett", "Großsteinpflaster", "Behauene Natursteine, etwa 15 cm und größer (oft „Kopfsteinpflaster“ genannt)."),
    ("cobblestone", "Kopfsteinpflaster, rund", "Runde, unbehauene Feldsteine."),
    ("compacted", "Wassergebunden", "Verdichtete Decke aus Splitt und Sand."),
    ("ground", "Erde / Naturweg", None),
]


def short_fuehr(fuehr: str) -> str:
    return SHORT_FUEHR.get(fuehr, fuehr)


def surface_key(tilda_id: str) -> str:
    """`surface`, or `cycleway:right:surface` for `way/<id>/cycleway/right`."""
    parts = tilda_id.split("/")
    return "surface" if len(parts) == 2 else f"{parts[2]}:{parts[3]}:surface"


def task_id(tilda_id: str) -> str:
    parts = tilda_id.split("/")
    return f"way-{parts[1]}" if len(parts) == 2 else f"way-{parts[1]}-{parts[2]}-{parts[3]}"


def road_de(road, key: str) -> str:
    if key != "surface":
        return "Fahrbahn, Radweg an der Straßenlinie erfasst"
    return ROAD_DE.get(road, f"`{road}`")


def options(key: str) -> list[dict]:
    result = []
    for value, label, description in SURFACES:
        tags = {key: value}
        if value in SETT_LENGTH:
            tags = {key: "sett", key.removesuffix("surface") + "sett:length": SETT_LENGTH[value]}
        text = ", ".join(tags.values())
        option = {"id": value.replace(":", "-"), "label": f"{label} ({text})", "set": tags}
        if description:
            option["description"] = description
        result.append(option)
    return result


def describe(way, group: pd.DataFrame, key: str, surface, in_c: bool, in_smoothness: bool) -> str:
    kinds = ", ".join(sorted({short_fuehr(f) for f in group["fuehr"]}))
    if pd.isna(surface):
        problem = f"OSM hat kein `{key}`."
    else:
        problem = f"OSM hat `{key}={surface}`, das sagt nicht, welcher Belag es ist."
    lines = [
        f"Im Radvorrangnetz fehlt für diesen Weg das Oberflächenmaterial. {problem}",
        "",
        f"- Art in OSM: {road_de(way['road'], key)}",
        f"- Führung im Netz: {kinds}",
        f"- Länge im Netz: {group['Länge'].sum():.0f} m auf {group['element_nr'].nunique()} Kante(n)",
    ]
    if in_c:
        lines.append("- Auch im Abschnitt (Datensatz C) fehlt das Oberflächenmaterial.")
    if key != "surface":
        side = "rechts" if ":right:" in key else "links"
        lines.append(f"- Der Radweg ist an der Straßenlinie erfasst, {side} in Linienrichtung: `{key}`.")
    lines += [
        "",
        "Schau dir den Belag in infra3D, im Luftbild oder auf den Fotos an und wähle ihn aus. Passt keiner der Knöpfe, "
        f"trage den Wert im Tag-Editor als `{key}` ein und klicke „Erledigt“. Ist der Belag nicht zu erkennen, "
        "klicke „Ignorieren“.",
    ]
    if in_smoothness:
        lines += ["", "Den Zustand (`smoothness`) fragt die Liste „Oberfläche bewerten im Radnetz“ ab, hier nicht."]
    return "\n".join(lines)


def build(processing: Path):
    out = processing / "output"
    b = pyogrio.read_dataframe(out / "snapping_converted_bikelanes_ren.fgb", read_geometry=False)
    c = pyogrio.read_dataframe(out / "aggregated_rvn_final_ren.gpkg", read_geometry=False)
    tilda = pd.concat(
        [gpd.read_file(processing / "data-raw-tilda" / f"{t}.fgb") for t in TILDA_TABLES], ignore_index=True
    ).drop_duplicates("id")
    ways = tilda.set_index("id")
    smoothness_ids = {f["properties"]["task_id"] for path in sorted(SMOOTHNESS_DIR.glob("rvn-smoothness-2026-12*.json"))
                      for f in json.loads(path.read_text())["features"]}

    def gap(df: pd.DataFrame) -> pd.Series:
        return (df["radverkehrsnetz"] == NETWORK) & ofm_missing(df["fuehr"], df["ofm"])

    def in_scope(df: pd.DataFrame) -> pd.Series:
        return (df["radverkehrsnetz"] == NETWORK) & (df["fuehr"] != NO_INFRA)

    pieces = b[gap(b) & b["tilda_id"].notna()].copy()
    pieces["surface"] = pieces["tilda_id"].map(ways["surface"])
    c_gaps = c[gap(c)][["element_nr", "ri", "fuehr", "ofm", "Länge", "Bezirksnummer", "strassenname"]]
    c_keys = set(zip(c_gaps["element_nr"], c_gaps["ri"]))
    pieces["in_c"] = [(e, r) in c_keys for e, r in zip(pieces["element_nr"], pieces["ri"])]

    no_class = pieces[pieces["surface"].isin(NO_CLASS)]
    task_pieces = pieces[~pieces["surface"].isin(NO_CLASS)]

    tasks = []
    for tilda_id, group in task_pieces.groupby("tilda_id"):
        way = ways.loc[tilda_id]
        key = surface_key(tilda_id)
        surface = way["surface"]
        name = way.get("name") if pd.notna(way.get("name")) else None
        name = name or next((s for s in group["strassenname"].dropna() if s), None)
        in_c = bool(group["in_c"].any())
        in_smoothness = task_id(tilda_id) in smoothness_ids
        geometry = json.loads(json.dumps(way.geometry.__geo_interface__), parse_float=lambda v: round(float(v), 7))
        properties = {
            "task_id": task_id(tilda_id),
            "title": f"{name or road_de(way['road'], key)}: Oberfläche fehlt",
            "description": describe(way, group, key, surface, in_c, in_smoothness),
            "osm": ["/".join(tilda_id.split("/")[:2])],
            "links": ["https://wiki.openstreetmap.org/wiki/DE:Key:surface"],
            "options": options(key),
            "surface_osm": "" if pd.isna(surface) else str(surface),
            "road": way["road"],
            "fuehr": short_fuehr(group["fuehr"].iloc[0]),
            "in_c": in_c,
            "in_smoothness_liste": in_smoothness,
            "bezirk": str(group["Bezirksnummer"].dropna().iloc[0]) if group["Bezirksnummer"].notna().any() else "",
            "element_nr": sorted(group["element_nr"].unique().tolist()),
            "laenge_m": round(float(group["Länge"].sum()), 1),
        }
        tasks.append({"type": "Feature", "geometry": geometry, "properties": properties})
    tasks.sort(key=lambda t: (not t["properties"]["in_c"], t["properties"]["bezirk"], t["properties"]["title"],
                              t["properties"]["task_id"]))

    task_ids = {t["properties"]["task_id"] for t in tasks}
    b_keys = pieces.groupby(["element_nr", "ri"])
    edges = b_keys["Länge"].sum().round(1).rename("fehlt_m").reset_index()
    edges["osm_ways"] = [
        ";".join(sorted(set(g["tilda_id"]))) for _, g in b_keys
    ]
    edges["nur_wood_metal"] = [bool(g["surface"].isin(NO_CLASS).all()) for _, g in b_keys]
    edges = edges.merge(
        c[in_scope(c)][["element_nr", "ri", "fuehr", "ofm", "Länge", "Bezirksnummer"]], on=["element_nr", "ri"],
        how="left",
    )
    edges["fuehr"] = edges["fuehr"].map(short_fuehr)
    edges["c_ohne_ofm"] = [(e, r) in c_keys for e, r in zip(edges["element_nr"], edges["ri"])]
    edges = edges.rename(columns={"ofm": "ofm_c", "Länge": "laenge_m", "Bezirksnummer": "bezirk"})[
        ["element_nr", "ri", "bezirk", "fuehr", "laenge_m", "ofm_c", "c_ohne_ofm", "fehlt_m", "nur_wood_metal",
         "osm_ways"]
    ].sort_values(["element_nr", "ri"])

    without_class = in_scope(b) & ~has_class(b["ofm"])
    crossing = b["fuehr"].map(is_kreuzungsweg).astype(bool)
    stats = {
        "b_pieces_gap_all": int(without_class.sum()),
        "b_pieces_gap_all_km": round(float(b[without_class]["Länge"].sum()) / 1000, 2),
        "b_pieces_crossing": int((without_class & crossing).sum()),
        "b_pieces": len(pieces),
        "b_km": round(float(pieces["Länge"].sum()) / 1000, 2),
        "b_edge_directions": len(edges),
        "c_edge_directions": len(c_gaps),
        "c_edges": c_gaps["element_nr"].nunique(),
        "c_km": round(float(c_gaps["Länge"].sum()) / 1000, 2),
        "c_by_ofm": c_gaps["ofm"].value_counts().to_dict(),
        "c_by_bezirk": c_gaps["Bezirksnummer"].value_counts().to_dict(),
        "tasks": len(tasks),
        "tasks_in_c": sum(t["properties"]["in_c"] for t in tasks),
        "tasks_no_surface": sum(not t["properties"]["surface_osm"] for t in tasks),
        "tasks_by_surface": pd.Series([t["properties"]["surface_osm"] for t in tasks]).value_counts().to_dict(),
        "tasks_km": round(sum(t["properties"]["laenge_m"] for t in tasks) / 1000, 2),
        "tasks_in_smoothness": sum(t["properties"]["in_smoothness_liste"] for t in tasks),
        "tasks_by_bezirk": pd.Series([t["properties"]["bezirk"] for t in tasks]).value_counts().to_dict(),
        "tasks_by_fuehr": pd.Series([t["properties"]["fuehr"] for t in tasks]).value_counts().to_dict(),
        "no_class_ways": no_class.groupby("tilda_id").agg(
            surface=("surface", "first"), laenge_m=("Länge", "sum"), in_c=("in_c", "any"),
            name=("strassenname", "first"), bezirk=("Bezirksnummer", "first"),
        ).reset_index().to_dict("records"),
    }
    return tasks, edges, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("processing", type=Path, help="processing/ folder of infravelo-radnetz")
    parser.add_argument("out_dir", type=Path)
    args = parser.parse_args()
    tasks, edges, stats = build(args.processing)
    header = {
        "version": 1,
        "list_id": LIST_ID,
        "title": "Radvorrangnetz Berlin: fehlende Oberfläche",
        "description": (
            "Wege im Radvorrangnetz Berlin, für die OSM kein oder kein eindeutiges Oberflächenmaterial (`surface`) "
            "hat. Je Aufgabe ein OSM-Weg: Belag in infra3D, Luftbild oder auf Fotos erkennen und auswählen. "
            "Zuerst kommen Wege an Abschnitten, denen das Oberflächenmaterial ganz fehlt. Ist der Belag nicht zu "
            "erkennen, „Ignorieren“.\n\n"
            "Am Ende im Menü „⋯“ der Liste die ignorierten Aufgaben herunterladen und an das Ticket hängen. "
            "OSM-Daten: ODbL."
        ),
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    edges.to_csv(args.out_dir.parent / "edge_directions.csv", index=False)
    out = args.out_dir / FILE_NAME
    out.write_text(
        json.dumps({"type": "FeatureCollection", "maid_tasks": header, "features": tasks}, ensure_ascii=False, indent=1)
        + "\n"
    )
    json.dump(stats, sys.stdout, ensure_ascii=False, indent=1, default=str)
    print(f"\n{len(tasks)} tasks -> {out}")


if __name__ == "__main__":
    main()
