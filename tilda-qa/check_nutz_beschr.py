"""Edges whose usage restriction (`nutz_beschr`) in dataset C does not fit their main cycling facility.

Dataset C takes the strictest `nutz_beschr` of the pieces of an edge, without crossings
(`find_worst_nutz_beschr` in `processing/start_aggregation.py`), but `fuehr` from the longest section. So a few metres with a wrong
access tag can mark a whole Fahrradstraße as "Radverkehr nicht erlaubt". This usually points to an error
in OSM (Krumme Straße, way/1138388857: `vehicle=destination` without `bicycle=designated`).

An edge (`element_nr`, `ri`) is reported when the pieces of dataset B that carry the `fuehr` of C (the
main cycling facility) have mostly restriction A, while C gives a stricter restriction B. The OSM ways of
the pieces with restriction B are the ones to check. Pairs listed in `nutz_beschr_ausnahmen.csv` (right
in OSM) are left out and only counted.

Output: `output/nutz_beschr<suffix>.csv` (one row per OSM way and edge) and
`output/nutz_beschr<suffix>.maid.json` (task list for Maid, one task per way, Radvorrangnetz first).

  .venv/bin/python tilda-qa/check_nutz_beschr.py
  .venv/bin/python tilda-qa/check_nutz_beschr.py --processing-output ../../../processing/output   # in a worktree
"""

import argparse
import json
import logging
import re
import sys
from datetime import date
from pathlib import Path

import geopandas as gpd
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "processing"))
from helpers.datensatz_c import read_datensatz_c  # noqa: E402
from start_aggregation import (  # noqa: E402
    NUTZ_BESCHR_HIERARCHY,
    is_kreuzungsweg,
    normalize_radfahrstreifen_types,
)

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
EXCEPTIONS = Path(__file__).resolve().parent / "nutz_beschr_ausnahmen.csv"
EXCEPTION_COLUMNS = ["osm_way", "element_nr", "grund", "wer", "datum"]
RVN = "Radvorrangnetz"

COLUMNS = ["osm_way", "element_nr", "ri", "nutz_beschr_stueck", "nutz_beschr_hauptfuehrung", "fuehr", "laenge_m",
           "laenge_hauptfuehrung_m", "laenge_kante_m", "tilda_id", "strassenname", "radverkehrsnetz"]

_WAY = re.compile(r"way/(\d+)")


def level(value):
    """Position of the restriction in NUTZ_BESCHR_HIERARCHY (0 = strictest), like find_worst_nutz_beschr."""
    if pd.isna(value):
        return None
    for i, option in enumerate(NUTZ_BESCHR_HIERARCHY):
        if option in str(value):
            return i
    return None


def osm_way(tilda_id):
    """way/123 from the tilda_id of a piece (also way/123/cycleway/right), else None."""
    m = _WAY.search(str(tilda_id)) if pd.notna(tilda_id) else None
    return f"way/{m.group(1)}" if m else None


def normalized_fuehr(b):
    """`fuehr` of the pieces as the aggregation compares it (variants of Radfahrstreifen merged)."""
    logging.disable(logging.INFO)
    try:
        return normalize_radfahrstreifen_types(b[["fuehr"]])["fuehr"]
    finally:
        logging.disable(logging.NOTSET)


def find(b, c):
    """One row per OSM way and edge whose stricter restriction in C comes from pieces off the main facility.

    b, c: GeoDataFrames of dataset B and C (same metric CRS). Returns a GeoDataFrame with COLUMNS and the
    geometry of the reported pieces, and a dict of counts.
    """
    b = b.copy()
    b["_edge"] = b["element_nr"].astype(str) + " ri=" + b["ri"].astype(str)
    b["_length"] = b.geometry.length
    b["_fuehr"] = normalized_fuehr(b).values
    b["_level"] = b["nutz_beschr"].map(level)
    c = c.assign(_edge=c["element_nr"].astype(str) + " ri=" + c["ri"].astype(str))
    c = c.drop_duplicates("_edge").set_index("_edge")
    c["_level"] = c["nutz_beschr"].map(level)
    counts = {"kanten": len(c), "ohne_hauptfuehrung": 0}

    rows = []
    restricted = c[c["_level"].notna() & (c["_level"] < NUTZ_BESCHR_HIERARCHY.index("keine"))]
    pieces_by_edge = b[b["_edge"].isin(restricted.index)].groupby("_edge")
    for edge, pieces in pieces_by_edge:
        target = restricted.loc[edge]
        # Crossings only count in C when the edge has nothing else (aggregate_edge_group)
        crossing = pieces["fuehr"].map(is_kreuzungsweg).astype(bool)
        counted = pieces if crossing.all() else pieces[~crossing]
        main = counted[(counted["_fuehr"] == target["fuehr"]) & counted["_level"].notna()]
        if main.empty:
            counts["ohne_hauptfuehrung"] += 1
            continue
        # Restriction A: the one with the largest length on the main facility (the stricter one on a tie)
        by_level = main.groupby("_level")["_length"].sum()
        main_level = max(by_level.index, key=lambda lv: (by_level[lv], -lv))
        if main_level <= target["_level"]:
            continue
        main_value = main[main["_level"] == main_level].sort_values("_length").iloc[-1]["nutz_beschr"]
        source = counted[counted["_level"] == target["_level"]].assign(osm_way=lambda df: df["tilda_id"].map(osm_way))
        for way, g in source.groupby(source["osm_way"].fillna(""), sort=True):
            first = g.sort_values("_length").iloc[-1]
            rows.append({
                "osm_way": way or None, "element_nr": target["element_nr"], "ri": target["ri"],
                "nutz_beschr_stueck": first["nutz_beschr"], "nutz_beschr_hauptfuehrung": main_value,
                "fuehr": target["fuehr"], "laenge_m": round(g["_length"].sum(), 1),
                "laenge_hauptfuehrung_m": round(main["_length"].sum(), 1),
                "laenge_kante_m": round(pieces["_length"].sum(), 1),
                "tilda_id": ";".join(sorted(g["tilda_id"].dropna().astype(str).unique())),
                "strassenname": target.get("strassenname"), "radverkehrsnetz": target.get("radverkehrsnetz"),
                "geometry": g.geometry.union_all(),
            })
    if not rows:
        return gpd.GeoDataFrame(columns=COLUMNS + ["geometry"], geometry="geometry", crs=b.crs), counts
    found = gpd.GeoDataFrame(rows, geometry="geometry", crs=b.crs)
    found["_rvn"] = found["radverkehrsnetz"] != RVN
    found = found.sort_values(["_rvn", "element_nr", "ri", "osm_way"]).drop(columns="_rvn").reset_index(drop=True)
    return found, counts


def read_exceptions(path=EXCEPTIONS):
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df = df.apply(lambda col: col.str.strip())
    missing = [col for col in EXCEPTION_COLUMNS if col not in df.columns]
    if missing:
        raise SystemExit(f"{path}: columns missing: {', '.join(missing)}")
    empty = df[(df["osm_way"] == "") | (df["grund"] == "") | (df["wer"] == "") | (df["datum"] == "")]
    if len(empty):
        raise SystemExit(f"{path}: osm_way, grund, wer and datum are required (rows {list(empty.index + 2)})")
    wrong = df[~df["osm_way"].str.fullmatch(r"way/\d+")]
    if len(wrong):
        raise SystemExit(f"{path}: osm_way must look like way/123 (rows {list(wrong.index + 2)})")
    return df


def apply_exceptions(found, exceptions):
    """Drops the rows listed in the exceptions (osm_way, and element_nr if given). Returns (kept, dropped)."""
    hit = pd.Series(False, index=found.index)
    for _, e in exceptions.iterrows():
        match = found["osm_way"] == e["osm_way"]
        if e["element_nr"]:
            match &= found["element_nr"].astype(str) == e["element_nr"]
        hit |= match
    return found[~hit].reset_index(drop=True), found[hit].reset_index(drop=True)


def _m(x):
    return f"{x:.1f}".replace(".", ",").removesuffix(",0")


def maid_list(found, today=None):
    """FeatureCollection for Maid: one task per OSM way, geometry = the reported pieces in WGS84."""
    today = today or date.today().isoformat()
    found = found[found["osm_way"].notna()].to_crs(4326)
    tasks = []
    for way, g in found.groupby("osm_way"):
        g = g.sort_values(["element_nr", "ri"])
        name = g["strassenname"].dropna().iloc[0] if g["strassenname"].notna().any() else "Weg ohne Namen"
        net = RVN if (g["radverkehrsnetz"] == RVN).any() else "REN+"
        lines = [
            f"- Kante `{f['element_nr']}` ri={f['ri']} ({f['fuehr']}, {_m(f['laenge_kante_m'])} m): "
            f"{_m(f['laenge_m'])} m dieses Wegs mit „{f['nutz_beschr_stueck']}“, die Hauptführung "
            f"({_m(f['laenge_hauptfuehrung_m'])} m) hat „{f['nutz_beschr_hauptfuehrung']}“."
            for _, f in g.iterrows()
        ]
        geometry = g.geometry.union_all()
        parts = [geometry] if geometry.geom_type == "LineString" else list(getattr(geometry, "geoms", []))
        coords = [[[round(x, 7), round(y, 7)] for x, y in p.coords] for p in parts if p.geom_type == "LineString"]
        wid = way.split("/")[1]
        tasks.append({
            "type": "Feature",
            "geometry": {"type": "MultiLineString", "coordinates": coords},
            "properties": {
                "task_id": f"nb-{wid}",
                "title": f"{name}: Nutzungsbeschränkung prüfen",
                "description": (
                    f"**{name}** ({way}, {net})\n\n" + "\n".join(lines) + "\n\n"
                    "Das aggregierte Netz übernimmt die strengste Beschränkung der Stücke einer Kante. Wegen "
                    "dieses Wegs gilt die ganze Kante als beschränkt, obwohl die Hauptführung es nicht ist.\n\n"
                    "Stimmen die Zugangs-Tags für Fahrräder (`access`, `vehicle`, `bicycle`)? Häufig fehlt "
                    "`bicycle=designated` oder `bicycle=yes` neben `vehicle=destination` oder `access=no`."
                ),
                "osm": [way],
                "links": [f"https://www.openstreetmap.org/{way}"],
                "options": [
                    {"id": "korrigiert", "label": "In OSM korrigiert", "action": "none",
                     "description": "Die Tags waren falsch und sind von Hand korrigiert."},
                    {"id": "stimmt", "label": "OSM stimmt", "action": "none",
                     "description": "Die Beschränkung gilt wirklich. Bitte in `tilda-qa/nutz_beschr_ausnahmen.csv` "
                                    "eintragen, dann erscheint der Weg nicht wieder."},
                ],
                "netz": net,
            },
        })
    tasks.sort(key=lambda t: (t["properties"]["netz"] != RVN, t["properties"]["title"], t["properties"]["task_id"]))
    return {
        "type": "FeatureCollection",
        "maid_tasks": {
            "version": 1,
            "list_id": f"infravelo-nutz-beschr-{today[:7]}",
            "title": "infraVelo: Nutzungsbeschränkung passt nicht zur Hauptführung",
            "description": (
                "Kanten des aggregierten infraVelo-Netzes (Datensatz C), deren Hauptführungsform kaum oder nicht "
                "beschränkt ist, die aber wegen einzelner Wege eine strengere Nutzungsbeschränkung bekommen, etwa "
                "eine Fahrradstraße mit „Radverkehr nicht erlaubt“. Je Aufgabe ein Weg: bitte die Zugangs-Tags in "
                f"OSM prüfen. Radvorrangnetz zuerst (Liste {today})."
            ),
        },
        "features": tasks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--processing-output", type=Path, default=ROOT / "processing" / "output",
                        help="folder with datasets B and C of the REN+ (default: processing/output)")
    parser.add_argument("--exceptions", type=Path, default=EXCEPTIONS)
    args = parser.parse_args()

    b_path = args.processing_output / "snapping_converted_bikelanes_ren.fgb"
    c_path = args.processing_output / "aggregated_rvn_final_ren.gpkg"
    print(f"1. Read\n  {b_path}\n  {c_path}")
    b = gpd.read_file(b_path)
    c = read_datensatz_c(c_path)
    print(f"  {len(b)} pieces, {len(c)} edges")

    print("2. Compare nutz_beschr of C with the main facility")
    found, counts = find(b, c)
    exceptions = read_exceptions(args.exceptions)
    kept, dropped = apply_exceptions(found, exceptions)
    no_way = kept["osm_way"].isna().sum()
    edges = kept.drop_duplicates(["element_nr", "ri"])
    print(f"  {len(edges)} edges ({(edges['radverkehrsnetz'] == RVN).sum()} in the Radvorrangnetz), "
          f"{kept['osm_way'].nunique()} OSM ways "
          f"({kept.loc[kept['radverkehrsnetz'] == RVN, 'osm_way'].nunique()} in the Radvorrangnetz)")
    print(f"  left out by {args.exceptions.name}: {len(dropped)} rows, {dropped['osm_way'].nunique()} OSM ways "
          f"({len(exceptions)} entries)")
    if no_way:
        print(f"  {no_way} rows without OSM way (no tilda_id), only in the CSV")
    if counts["ohne_hauptfuehrung"]:
        print(f"  {counts['ohne_hauptfuehrung']} restricted edges without a B piece of their fuehr, not checked")

    print("3. Write")
    OUTPUT_DIR.mkdir(exist_ok=True)
    csv_path, maid_path = OUTPUT_DIR / "nutz_beschr_ren.csv", OUTPUT_DIR / "nutz_beschr_ren.maid.json"
    kept[COLUMNS].to_csv(csv_path, index=False)
    with open(maid_path, "w", encoding="utf-8") as f:
        json.dump(maid_list(kept), f, ensure_ascii=False, indent=1)
    print(f"  {csv_path}\n  {maid_path}")


if __name__ == "__main__":
    main()
