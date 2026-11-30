# -*- coding: utf-8 -*-
"""
Prüfungen über Kanten und ihre Richtungen.

Übernommen aus validate_datensatz_b.py: doppelte tilda_id bei entgegengesetzten
Einrichtungsverkehr-Kanten; beide Richtungen je element_nr.
"""

import geopandas as gpd
import pandas as pd

from ..framework import Ergebnis, pruefung


@pruefung("TILDA-RICHTUNG", "Eigene TILDA-Quelle je Fahrtrichtung", datensaetze="B",
          regel="Bei verkehrsri = Einrichtungsverkehr haben ri=0 und ri=1 derselben element_nr "
                "keine gemeinsame tilda_id. Objekt = element_nr, Detail = doppelte tilda_id.")
def tilda_id_je_richtung(ctx, ds):
    gdf = ctx.datensatz(ds)
    e = gdf[(gdf["verkehrsri"] == "Einrichtungsverkehr") & gdf["tilda_id"].notna()].copy()
    e["_ri"] = pd.to_numeric(e["ri"], errors="coerce")
    cols = ["element_nr", "tilda_id"]
    doppelt = e[e["_ri"] == 0][cols].drop_duplicates().merge(e[e["_ri"] == 1][cols].drop_duplicates())
    rows = e.merge(doppelt, on=cols).drop_duplicates(cols)
    df = gpd.GeoDataFrame({"objekt": rows["element_nr"].astype(str).values,
                           "detail": rows["tilda_id"].astype(str).values},
                          geometry=rows.geometry.values, crs=gdf.crs)
    return Ergebnis(geprueft=e["element_nr"].nunique(), verstoesse=df)


@pruefung("BEIDE-RICHTUNGEN", "Jede element_nr in beiden Richtungen", datensaetze=["B", "C"],
          regel="Zu jeder element_nr gibt es ri=0 und ri=1 (in C genau eine Kante je Richtung, in B "
                "können es mehrere Teilsegmente sein), auch bei Einbahnstraßen (Anforderung des Kunden; die fehlende Richtung steht dann als „Keine "
                "Radinfrastruktur vorhanden“ im Datensatz). Detail = fehlende Richtung oder doppelte Richtung.")
def beide_richtungen(ctx, ds):
    gdf = ctx.datensatz(ds)
    ri = pd.to_numeric(gdf["ri"], errors="coerce")
    nr = gdf["element_nr"].astype(str)
    anzahl = pd.crosstab(nr[ri.isin([0, 1])], ri[ri.isin([0, 1])].astype(int)).reindex(columns=[0, 1], fill_value=0)
    teile = []
    for r in (0, 1):
        fehlt = anzahl.index[anzahl[r] == 0]
        doppelt = anzahl.index[anzahl[r] > 1] if ds == "C" else anzahl.index[:0]
        teile.append(pd.DataFrame({"objekt": fehlt.astype(str), "detail": f"ri={r} fehlt"}))
        teile.append(pd.DataFrame({"objekt": doppelt.astype(str), "detail": f"ri={r} doppelt"}))
    ungueltig = gdf[~ri.isin([0, 1])]
    if len(ungueltig):
        teile.append(pd.DataFrame({"objekt": ungueltig["element_nr"].astype(str).values,
                                   "detail": "ri ungültig: " + ungueltig["ri"].astype(str).values}))
    df = pd.concat(teile, ignore_index=True)
    # Geometrie der betroffenen Kante, falls vorhanden, damit der Verstoß in QGIS sichtbar ist
    erste = gdf.assign(_nr=nr.values).drop_duplicates("_nr").set_index("_nr").geometry
    df = gpd.GeoDataFrame(df, geometry=erste.reindex(df["objekt"]).values, crs=gdf.crs)
    return Ergebnis(geprueft=nr.nunique(), verstoesse=df)
