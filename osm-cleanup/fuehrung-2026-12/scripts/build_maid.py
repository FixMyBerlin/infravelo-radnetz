#!/usr/bin/env python3
"""
MAID list of the OSM ways of the Radvorrangnetz whose kind of way (`fuehr`) is not one infraVelo supports.

Reads Datensatz B and C of the last processing run (`processing/output/`, REN files) and the TILDA export the run
used (`processing/data-raw-tilda/`). A piece of Datensatz B on the Radvorrangnetz whose `fuehr` starts with
"[TODO]" names an OSM way; each such way becomes one task. The current OSM tags come from the OSM API, so the
description says what is unclear and which tag resolves it. Ways on an edge direction whose `fuehr` in Datensatz C
is a TODO come first.

    .venv/bin/python -I osm-cleanup/fuehrung-2026-12/scripts/build_maid.py processing osm-cleanup/fuehrung-2026-12/maid

Next to the out folder it writes `edge_directions.csv`, the edge directions with a TODO piece.
"""

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

LIST_ID = "rvn-fuehrung-2026-12"
FILE_NAME = f"{LIST_ID}.json"
NETWORK = "Radvorrangnetz"
MAX_IMAGES = 20
OSM_API = "https://api.openstreetmap.org/api/0.6/ways.json?ways="
USER_AGENT = "infravelo-radnetz osm-cleanup"
# Estimate: look at photos, aerial image and infra3D for the sign and the position, then enter two or three tags
MINUTES_PER_TASK = 10

BEZIRK = {
    "01": "Mitte",
    "02": "Friedrichshain-Kreuzberg",
    "03": "Pankow",
    "04": "Charlottenburg-Wilmersdorf",
    "05": "Spandau",
    "06": "Steglitz-Zehlendorf",
    "07": "Tempelhof-Schöneberg",
    "08": "Neukölln",
    "09": "Treptow-Köpenick",
    "10": "Marzahn-Hellersdorf",
    "11": "Lichtenberg",
    "12": "Reinickendorf",
}

SIGN_OPTIONS = [
    "- [copyable \"traffic_sign=DE:237\"]: Radweg mit Schild Z237 (benutzungspflichtig)",
    "- [copyable \"traffic_sign=DE:240\"]: gemeinsamer Geh- und Radweg mit Z240, dazu `foot=designated`, "
    "`bicycle=designated`, `segregated=no`",
    "- [copyable \"traffic_sign=DE:241-30\"]: getrennter Geh- und Radweg (Radweg links: `DE:241-31`), dazu "
    "`segregated=yes`",
    "- [copyable \"traffic_sign=none\"]: Radweg ohne Schild",
]
SIDEPATH = (
    "Liegt der Radweg direkt neben der Fahrbahn, dazu [copyable \"is_sidepath=yes\"], sonst "
    "[copyable \"is_sidepath=no\"]."
)


def fetch_osm_ways(ids: list[int]) -> dict[int, dict]:
    ways: dict[int, dict] = {}
    for start in range(0, len(ids), 100):
        batch = ",".join(str(i) for i in ids[start : start + 100])
        request = urllib.request.Request(OSM_API + batch, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=60) as response:
            for element in json.load(response)["elements"]:
                ways[element["id"]] = element
    return ways


def tag_list(tags: dict) -> str:
    keys = ["highway", "construction", "cycleway", "footway", "bicycle", "foot", "segregated", "traffic_sign",
            "is_sidepath", "oneway"]
    shown = [f"`{k}={tags[k]}`" for k in keys if k in tags]
    return ", ".join(shown) or "keine passenden Tags"


def diagnose(tags: dict) -> tuple[str, str, list[str]]:
    """Kind of problem, what is unclear, and how to resolve it (German, for the mappers)."""
    highway = tags.get("highway")
    sign = tags.get("traffic_sign", "")
    if highway == "construction":
        return (
            "im_bau",
            f"Der Weg ist in OSM noch im Bau (`highway=construction`, `construction={tags.get('construction')}`). "
            "Ein Weg im Bau hat keine Führung.",
            [
                "Prüfe im Luftbild, in infra3D und auf aktuellen Fotos, ob der Weg fertig ist.",
                f"Wenn ja: [copyable \"highway={tags.get('construction', 'cycleway')}\"], `construction` "
                "entfernen und das Schild ergänzen:",
                *SIGN_OPTIONS,
                SIDEPATH,
                "Ist er noch im Bau: „Ignorieren“.",
            ],
        )
    if tags.get("cycleway") == "link":
        steps = [
            "Ist es wirklich nur ein kurzes Verbindungsstück (z. B. von der Fahrbahn auf den Radweg oder über "
            "eine Ecke)? Dann nichts ändern und „Ignorieren“: Wie solche Stücke in das Netz eingehen, klären wir "
            "in der Verarbeitung.",
            "Ist es ein eigener Radweg: `cycleway=link` entfernen und das Schild ergänzen:",
            *SIGN_OPTIONS,
            SIDEPATH,
        ]
        if "239" in sign:
            steps.insert(
                1,
                "Das Schild hier ist Z239 mit „Radverkehr frei“: Das ist ein Gehweg, kein Radweg. Dann "
                "[copyable \"highway=footway\"], [copyable \"bicycle=yes\"] und `cycleway=link` entfernen.",
            )
        return (
            "verbindungsstueck",
            "Der Weg ist ein Verbindungsstück (`cycleway=link`). Für Verbindungsstücke gibt es keine Führung "
            "von infraVelo.",
            steps,
        )
    if highway == "footway" and tags.get("bicycle") == "designated":
        if tags.get("segregated") == "yes":
            return (
                "fussweg_getrennt",
                "Gehweg mit `bicycle=designated` und `segregated=yes`: Es fehlt `foot=designated`, deshalb ist "
                "nicht klar, ob es ein getrennter Geh- und Radweg ist.",
                [
                    "Steht das Schild Z241 (getrennter Geh- und Radweg)? Dann [copyable \"foot=designated\"] und "
                    "[copyable \"traffic_sign=DE:241-30\"] (Radweg links: `DE:241-31`).",
                    "Ist es ein Gehweg, auf dem Rad fahren nur erlaubt ist (Z239 mit „Radverkehr frei“): "
                    "[copyable \"bicycle=yes\"], `segregated` entfernen, "
                    "[copyable \"traffic_sign=DE:239,1022-10\"].",
                ],
            )
        return (
            "fussweg_rad_designated",
            "Gehweg mit `bicycle=designated`: Es ist nicht klar, ob es ein gemeinsamer Geh- und Radweg (Z240) "
            "oder ein Gehweg mit „Radverkehr frei“ (Z239) ist.",
            [
                "Steht das Schild Z240: [copyable \"foot=designated\"], [copyable \"segregated=no\"], "
                "[copyable \"traffic_sign=DE:240\"].",
                "Steht Z239 mit „Radverkehr frei“: [copyable \"bicycle=yes\"], "
                "[copyable \"traffic_sign=DE:239,1022-10\"].",
                "Ist Rad fahren verboten: [copyable \"bicycle=no\"].",
            ],
        )
    if highway in ("path", "footway", "cycleway") and "segregated" not in tags and (
        (tags.get("bicycle") == "designated" and tags.get("foot") == "designated") or "240" in sign or "241" in sign
    ):
        return (
            "segregated_fehlt",
            "Geh- und Radweg ohne `segregated`: Es ist nicht klar, ob Fuß- und Radverkehr getrennt sind.",
            [
                "Gemeinsamer Weg (Z240, keine Trennung): [copyable \"segregated=no\"], dazu "
                "[copyable \"traffic_sign=DE:240\"], wenn das Schild steht.",
                "Getrennter Weg (Z241, Linie oder Belag trennt): [copyable \"segregated=yes\"], dazu "
                "[copyable \"traffic_sign=DE:241-30\"], wenn das Schild steht.",
            ],
        )
    if highway == "cycleway":
        return (
            "radweg_ohne_schild",
            "Radweg (`highway=cycleway`) ohne Verkehrszeichen und ohne Angabe, ob er neben der Fahrbahn liegt. "
            "Daraus lässt sich die Art des Radwegs nicht ableiten.",
            [
                "Ergänze das Schild:",
                *SIGN_OPTIONS,
                SIDEPATH,
                "Ist es ein Radfahrstreifen auf der Fahrbahn, der als eigene Linie erfasst ist: "
                "[copyable \"cycleway=lane\"].",
                "Ist es eine Straße für Autos und Räder (z. B. Fahrradstraße), den `highway`-Typ prüfen.",
            ],
        )
    return (
        "sonstiges",
        "Aus den Tags lässt sich die Führung nicht ableiten.",
        ["Prüfe den Weg und ergänze die Tags, die die Art der Radverkehrsführung beschreiben (`traffic_sign`, "
         "`bicycle`, `foot`, `segregated`)."],
    )


def image_ids(row) -> list[str]:
    ids: list[str] = []
    for column in ("mapillary", "mapillary_forward", "mapillary_backward"):
        for value in str(row.get(column) or "").split(";"):
            value = value.strip()
            if value.isdigit() and len(value) <= 20 and value not in ids:
                ids.append(value)
    return ids[:MAX_IMAGES]


def network_length(group: pd.DataFrame) -> float:
    """Length on the network, each edge counted once (both directions of an edge carry the same way)."""
    return float(group.groupby("element_nr")["Länge"].max().sum())


def describe(tags: dict, kind: str, unclear: str, steps: list[str], group: pd.DataFrame, c_todo: bool) -> str:
    lines = [
        "Im Radvorrangnetz lässt sich für diesen Weg die Art der Radverkehrsführung nicht bestimmen. "
        f"Datensatz B schreibt „{group['fuehr'].iloc[0]}“.",
        "",
        unclear,
        "",
        f"- Tags in OSM: {tag_list(tags)}",
        f"- Länge im Netz: {network_length(group):.0f} m auf {group['element_nr'].nunique()} Kante(n)",
    ]
    if c_todo:
        lines.append("- Die ganze Kante hat deshalb in Datensatz C keine Führung.")
    if tags.get("note"):
        lines.append(f"- Hinweis in OSM (`note`): {tags['note']}")
    lines += ["", *steps]
    if kind != "verbindungsstueck":
        lines += ["", "Danach „Erledigt“. Lässt es sich aus Luftbild, infra3D und Fotos nicht klären, „Ignorieren“."]
    else:
        lines += ["", "Nach einer Änderung „Erledigt“."]
    return "\n".join(lines)


def build(processing: Path):
    b = pyogrio.read_dataframe(processing / "output" / "snapping_converted_bikelanes_ren.fgb", read_geometry=False)
    c = pyogrio.read_dataframe(processing / "output" / "aggregated_rvn_final_ren.gpkg", read_geometry=False)
    b = b[b["radverkehrsnetz"] == NETWORK]
    c = c[c["radverkehrsnetz"] == NETWORK]
    pieces = b[b["fuehr"].fillna("").str.startswith("[TODO]")].copy()
    c_todo = c[c["fuehr"].fillna("").str.startswith("[TODO]")][["element_nr", "ri"]].assign(c_todo=True)
    pieces = pieces.merge(c_todo, on=["element_nr", "ri"], how="left")
    pieces["c_todo"] = pieces["c_todo"].fillna(False).astype(bool)

    tilda = gpd.read_file(processing / "data-raw-tilda" / "bikelanes.fgb").drop_duplicates("id").set_index("id")
    osm_ids = sorted({int(t.split("/")[1]) for t in pieces["tilda_id"]})
    osm = fetch_osm_ways(osm_ids)

    tasks = []
    for tilda_id, group in pieces.groupby("tilda_id"):
        osm_id = int(tilda_id.split("/")[1])
        way = tilda.loc[tilda_id]
        tags = osm.get(osm_id, {}).get("tags", {})
        kind, unclear, steps = diagnose(tags)
        c_todo_way = bool(group["c_todo"].any())
        name = tags.get("name") or next((s for s in group["strassenname"].dropna() if s), None)
        bezirk = group["Bezirksnummer"].dropna()
        bezirk = str(bezirk.iloc[0]) if len(bezirk) else ""
        geometry = json.loads(json.dumps(way.geometry.__geo_interface__), parse_float=lambda v: round(float(v), 7))
        properties = {
            "task_id": f"way-{osm_id}",
            "title": f"{name or 'Radweg'}: Führung unklar",
            "description": describe(tags, kind, unclear, steps, group, c_todo_way),
            "osm": [f"way/{osm_id}"],
            "links": [
                "https://wiki.openstreetmap.org/wiki/DE:Bicycle",
                "https://wiki.openstreetmap.org/wiki/DE:Key:traffic_sign",
            ],
            "mapillary": image_ids(way),
            "art": kind,
            "fuehr_b": group["fuehr"].iloc[0],
            "tilda_category": way["category"],
            "kante_c_todo": c_todo_way,
            "bezirk": bezirk,
            "bezirk_name": BEZIRK.get(bezirk, ""),
            "element_nr": sorted(group["element_nr"].unique().tolist()),
            "laenge_m": round(network_length(group), 1),
        }
        if not properties["mapillary"]:
            del properties["mapillary"]
        tasks.append({"type": "Feature", "geometry": geometry, "properties": properties})
    tasks.sort(
        key=lambda t: (
            not t["properties"]["kante_c_todo"],
            t["properties"]["art"] == "verbindungsstueck",
            t["properties"]["bezirk"],
            t["properties"]["title"],
            t["properties"]["task_id"],
        )
    )

    edges = (
        pieces.groupby(["element_nr", "ri"])
        .agg(
            bezirk=("Bezirksnummer", "first"),
            strassenname=("strassenname", "first"),
            fuehr_b=("fuehr", lambda s: ";".join(sorted(set(s)))),
            todo_m=("Länge", "sum"),
            kante_c_todo=("c_todo", "first"),
            osm_ways=("tilda_id", lambda s: ";".join(sorted(set(s)))),
        )
        .reset_index()
    )
    edges["todo_m"] = edges["todo_m"].round(1)
    c_len = c.set_index(["element_nr", "ri"])["Länge"]
    edges["laenge_m"] = [round(float(c_len.get((e, r), float("nan"))), 1) for e, r in zip(edges["element_nr"], edges["ri"])]
    edges = edges[["element_nr", "ri", "bezirk", "strassenname", "laenge_m", "fuehr_b", "todo_m", "kante_c_todo",
                   "osm_ways"]]

    stats = {
        "tasks": len(tasks),
        "pieces_b": len(pieces),
        "pieces_b_km": round(float(pieces["Länge"].sum()) / 1000, 2),
        "edge_directions_b": len(edges),
        "edge_directions_c_todo": len(c_todo),
        "edge_directions_c_todo_km": round(float(c[c["fuehr"].fillna("").str.startswith("[TODO]")]["Länge"].sum()) / 1000, 2),
        "tasks_c_todo": sum(t["properties"]["kante_c_todo"] for t in tasks),
        "by_art": pd.Series([t["properties"]["art"] for t in tasks]).value_counts().to_dict(),
        "by_bezirk": pd.Series([t["properties"]["bezirk_name"] for t in tasks]).value_counts().to_dict(),
        "estimate_h": round(len(tasks) * MINUTES_PER_TASK / 60, 1),
        "with_images": sum("mapillary" in t["properties"] for t in tasks),
        "missing_in_osm": [i for i in osm_ids if i not in osm],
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
        "title": "Radvorrangnetz Berlin: Führung unklar",
        "description": (
            "Wege im Radvorrangnetz Berlin, für die sich aus den OSM-Tags keine Art der Radverkehrsführung "
            "bestimmen lässt. Je Aufgabe ein OSM-Weg: Die Beschreibung sagt, was unklar ist und welcher Tag es "
            "klärt. Tags im Tag-Editor ergänzen, dann „Erledigt“. Lässt es sich nicht klären, „Ignorieren“. "
            "Zuerst kommen Wege, wegen derer eine ganze Kante keine Führung hat.\n\n"
            "Am Ende im Menü „⋯“ der Liste die ignorierten Aufgaben herunterladen und an das Ticket hängen."
        ),
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    edges.to_csv(args.out_dir.parent / "edge_directions.csv", index=False)
    out = args.out_dir / FILE_NAME
    out.write_text(
        json.dumps({"type": "FeatureCollection", "maid_tasks": header, "features": tasks}, ensure_ascii=False, indent=1)
        + "\n"
    )
    json.dump(stats, sys.stdout, ensure_ascii=False, indent=1)
    print(f"\n{len(tasks)} tasks -> {out}")


if __name__ == "__main__":
    main()
