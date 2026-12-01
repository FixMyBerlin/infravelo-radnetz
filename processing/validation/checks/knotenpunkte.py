# -*- coding: utf-8 -*-
"""
Prüfungen der Knotenpunkte (K).

Übernommen aus validate_knotenpunkte.py: Pflichtfelder bei zu betrachtenden Knotenpunkten.
Kein Feld NULL bei bewerteten Knoten (VALIDIERUNG_OFFEN.md, „Knotenpunkte ohne NULL“); noch nicht bewertete Knoten
(bewertungsstand = offen, knotenpunkte/merge_bewertungen.py) zählt K-OFFEN als Warnung.
"""

import pandas as pd

from ..datasets import KP_ID
from ..framework import WARNUNG, Ergebnis, pruefung, verstoesse, zusammenfuegen

STAND = "bewertungsstand"
OFFEN = "offen"
# Felder, die leer sein dürfen, weil leer „gibt es nicht“ heißt; sie gehen nicht in die NULL-Prüfung ein
NULL_AUSGENOMMEN = ("Kommentar", "LSA_Konflikt", "Bezirksnummer_hinweis", "knotenpunkt_id_2025", "Mapillary-ID")
# Markierungen, die bei KP_Nichtbetrachten = 1 nicht erfasst werden
MARKIERUNGEN = ("Mar_RVF_KP", "Furt_rot", "Fl_Linksab", "vorgez_Fl", "RFS_Mitte")

# Pflichtfelder, wenn KP_Nichtbetrachten = 0
PFLICHTFELDER_BEI_BETRACHTUNG = [KP_ID, "Bezirksnummer", "KP_HVS", "LSA_KP", "Mar_RVF_KP",
                                 "Furt_rot", "Fl_Linksab", "vorgez_Fl", "RFS_Mitte"]


@pruefung("PFLICHTFELDER", "Pflichtfelder bei zu betrachtenden Knotenpunkten", datensaetze="K",
          regel="Bei KP_Nichtbetrachten = 0 sind alle Pflichtfelder gefüllt "
                f"({', '.join(PFLICHTFELDER_BEI_BETRACHTUNG)}). Detail = Feld.")
def pflichtfelder(ctx, ds):
    gdf = ctx.datensatz(ds)
    gdf = gdf[gdf["KP_Nichtbetrachten"] == 0]
    teile = []
    for feld in PFLICHTFELDER_BEI_BETRACHTUNG:
        if feld not in gdf:
            teile.append(pd.DataFrame({"objekt": [f"Spalte {feld}"], "detail": ["fehlt"]}))
            continue
        teile.append(verstoesse(gdf, gdf[feld].isna(), feld))
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))


@pruefung("NULL", "Kein Feld NULL bei bewerteten Knoten", datensaetze="K",
          regel=f"Bei {STAND} ≠ {OFFEN} ist kein Attribut NULL oder leer. Ausgenommen: "
                f"{', '.join(NULL_AUSGENOMMEN)}; bei KP_Nichtbetrachten = 1 die Markierungen "
                f"({', '.join(MARKIERUNGEN)}). Ohne Spalte {STAND} gelten alle Knoten als bewertet. Detail = Feld.")
def keine_null_werte(ctx, ds):
    gdf = ctx.datensatz(ds)
    if STAND in gdf:
        gdf = gdf[gdf[STAND] != OFFEN]
    nicht_betrachtet = gdf["KP_Nichtbetrachten"] == 1 if "KP_Nichtbetrachten" in gdf else False
    teile = []
    for feld in gdf.columns:
        if feld in ("_key", gdf.geometry.name, *NULL_AUSGENOMMEN):
            continue
        werte = gdf[feld]
        maske = werte.isna()
        if werte.dtype == object:
            maske |= werte.astype(str).str.strip().eq("")
        if feld in MARKIERUNGEN:
            maske &= ~nicht_betrachtet
        teile.append(verstoesse(gdf, maske, feld))
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))


@pruefung("OFFEN", "Noch nicht bewertete Knoten", datensaetze="K", schwere=WARNUNG,
          regel=f"Knoten mit {STAND} = {OFFEN} sind noch nicht bewertet (Knotenpunkt-App); ihre Bewertungsfelder "
                "sind leer. Fehlt die Spalte, meldet die Prüfung das. Detail = Bezirksnummer.")
def offene_knoten(ctx, ds):
    gdf = ctx.datensatz(ds)
    if STAND not in gdf:
        return Ergebnis(geprueft=len(gdf), verstoesse=pd.DataFrame({"objekt": [f"Spalte {STAND}"], "detail": ["fehlt"]}))
    offen = gdf[STAND] == OFFEN
    return Ergebnis(geprueft=len(gdf), verstoesse=verstoesse(gdf, offen, gdf["Bezirksnummer"].astype(str)))
