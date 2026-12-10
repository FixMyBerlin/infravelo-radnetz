#!/usr/bin/env python3
"""
Edges of Datensatz B that run through a public green space (in_gruenanlage has a value) and are not
"Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)": km per fuehr and network class, and one row per
element_nr with the name of the green space and links to TILDA and OSM. Basis for the decision whether a check or
changed fuehr rules are needed; it checks nothing itself.

Reads the column of scripts/flag_gruenanlagen.py; if B does not have it yet (result from before the flag), it
computes it on the fly from gruenanlagen/output/gruenanlagen.gpkg without writing B.

Call from processing/:
    ../.venv/bin/python analysis/analyse_gruenanlagen.py [--clip …]
Output: output/analysis/gruenanlagen_kanten[_ren…].csv and .fgb (one row per element_nr and fuehr)
"""

import geopandas as gpd
import pandas as pd

from pfade import Pfade, argumente
from helpers import gruenanlagen as g
from helpers.tilda_link_generator import generate_tilda_link, to_wgs84

SONSTIGE_WEGE = "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)"
TILDA_DATENSATZ_B = "infravelo-ren-datensatz-b-fortlaufend"


def osm_link(tilda_id):
    if not isinstance(tilda_id, str) or "/" not in tilda_id:
        return None
    return f"https://www.openstreetmap.org/{tilda_id}"


def lies_b(p):
    b = gpd.read_file(p.datensatz_b)
    if g.IN_GRUENANLAGE not in b.columns:
        print("B hat die Spalte von flag_gruenanlagen.py noch nicht, berechne sie hier (B bleibt unverändert)")
        b = g.ergaenze(b, g.lies_flaechen())
    return b


def main():
    args = argumente(__doc__.strip().splitlines()[0]).parse_args()
    p = Pfade(args.clip)
    b = lies_b(p)
    b["laenge_m"] = b.geometry.length

    drin = b[b[g.IN_GRUENANLAGE].notna()]
    treffer = drin[drin["fuehr"] != SONSTIGE_WEGE]
    print(f"\nB: {len(drin)} Stücke in Grünanlagen ({drin.laenge_m.sum() / 1000:.1f} km, beide Richtungen), "
          f"davon {len(treffer)} nicht „Sonstige Wege“ ({treffer.laenge_m.sum() / 1000:.1f} km, "
          f"{treffer.element_nr.nunique()} element_nr)")

    print("\nkm je Führung (alle Stücke in Grünanlagen, beide Richtungen):")
    print((drin.groupby("fuehr").laenge_m.sum() / 1000).round(2).sort_values(ascending=False).to_string())
    print("\nkm je Führung und Netzklasse (ohne Sonstige Wege, beide Richtungen):")
    tabelle = treffer.pivot_table(index="fuehr", columns="radverkehrsnetz", values="laenge_m", aggfunc="sum",
                                  fill_value=0) / 1000
    tabelle["gesamt"] = tabelle.sum(axis=1)
    print(tabelle.round(2).sort_values("gesamt", ascending=False).to_string())

    # one row per element_nr and fuehr; length of the longer direction (both directions usually carry the same piece)
    je_richtung = treffer.dissolve(
        by=["element_nr", "fuehr", "ri"],
        aggfunc={"laenge_m": "sum", "radverkehrsnetz": "first", "strassenname": "first", "Bezirksnummer": "first",
                 g.IN_GRUENANLAGE: "first", "tilda_id": "first", "tilda_category": "first",
                 "tilda_traffic_sign": "first", "data_source": "first"},
    ).reset_index()
    kanten = je_richtung.sort_values("laenge_m", ascending=False).drop_duplicates(["element_nr", "fuehr"])
    kanten = kanten.drop(columns="ri").sort_values("laenge_m", ascending=False).reset_index(drop=True)
    kanten["laenge_m"] = kanten["laenge_m"].round(1)
    mitte = kanten.geometry.interpolate(0.5, normalized=True)
    kanten["tilda_link"] = [generate_tilda_link(pt, zoom=18, dataset=TILDA_DATENSATZ_B) for pt in mitte]
    kanten["osm_link"] = kanten["tilda_id"].map(osm_link)
    ll = [to_wgs84(pt) for pt in mitte]
    kanten["lat"] = [round(pt.y, 6) for pt in ll]
    kanten["lon"] = [round(pt.x, 6) for pt in ll]

    print(f"\nkm je Netzklasse (ohne Sonstige Wege, Kante einmal gezählt): "
          f"{(kanten.groupby('radverkehrsnetz').laenge_m.sum() / 1000).round(2).to_dict()}")
    print("\nGrünanlagen mit der meisten Länge (ohne Sonstige Wege, Kante einmal gezählt):")
    erste = kanten[g.IN_GRUENANLAGE].str.split("; ").str[0]
    print((kanten.groupby(erste).laenge_m.sum() / 1000).round(2).sort_values(ascending=False).head(20).to_string())

    csv = p.analyse("gruenanlagen_kanten.csv")
    kanten.drop(columns="geometry").to_csv(csv, index=False)
    kanten.to_file(p.analyse("gruenanlagen_kanten.fgb"), driver="FlatGeobuf")
    print(f"\n{len(kanten)} Kanten nach {csv}")
    return kanten


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    main()
