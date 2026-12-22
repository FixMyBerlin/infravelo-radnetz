# -*- coding: utf-8 -*-
"""
Prüfungen der virtuellen Knotenpunkte (VK).

Geprüft wird die Ausgabe von Schritt 3 (netzanpassungen/output/virtuelle_knoten.gpkg: die 53 von
2025 und alle Knoten der App Netzanpassungen) gegen die Regeln und gegen die Zuordnung der
Kennungen von 2025 (data/virtuelle_knotenpunkte_alt_neu.csv). Die Regeln selbst stehen in
data/virtuelle_knotenpunkte.py (rule_violations) und data/VIRTUELLE-KNOTENPUNKTE.md.
"""

import geopandas as gpd
import pandas as pd

from ..datasets import REPO_DIR, vk
from ..framework import WARNUNG, Ergebnis, pruefung

REN_PATH = REPO_DIR / "ren-network" / "output" / "ren_netz.gpkg"
REN_LAYER = "ren_netz"
AUF_KANTE_TOLERANZ_M = 3.0  # wie NODE_SEARCH_TOLERANCE in helpers/knoten_ids.py


def _knoten_2025(ctx):
    """Kennung von 2025 -> Nummer der 53 Knoten."""
    return vk.old_to_new(ctx.eingabe("VK_alt_neu", vk.OLD_TO_NEW_PATH))


@pruefung("REGELN", "Knoten folgen den Regeln", datensaetze="VK",
          regel="Nummer 4-stellig und eindeutig (auch gelöschte), status aktiv/geloescht, Gelöschte mit "
                "Datum und Grund, id_rvn_2025 und App-Eintrag eindeutig, Geometrie vorhanden. Detail = Regel.")
def regeln(ctx, ds):
    gdf = ctx.datensatz(ds)
    zeilen = [(eintrag, regel) for regel, eintraege in vk.rule_violations(gdf) for eintrag in eintraege]
    return Ergebnis(geprueft=len(gdf), verstoesse=pd.DataFrame(zeilen, columns=["objekt", "detail"]))


@pruefung("2025-VORHANDEN", "Knoten von 2025 in der Ausgabe", datensaetze="VK",
          regel=f"Jeder der {vk.REGISTRY_SIZE} Knoten von 2025 (data/virtuelle_knotenpunkte_alt_neu.csv) steht in der "
                "Ausgabe von Schritt 3, auch ein gelöschter. Objekt = Nummer, Detail = id_rvn_2025.")
def vorhanden_2025(ctx, ds):
    gdf = ctx.datensatz(ds)
    # Die Knoten von 2025 liegen in allen Bezirken; je Abgabe fehlten die der anderen. Geprüft wird das in den
    # Läufen über das ganze REN+ und das Radvorrangnetz.
    knoten = {} if ctx.teilnetz.startswith("abgabe") else _knoten_2025(ctx)
    vorhanden = set(gdf[vk.ID_COLUMN])
    fehlt = [(nummer, alt) for alt, nummer in knoten.items() if nummer not in vorhanden]
    return Ergebnis(geprueft=len(knoten), verstoesse=pd.DataFrame(fehlt, columns=["objekt", "detail"]))


@pruefung("ALT-NEU", "Kennung von 2025 passt zur Nummer", datensaetze="VK",
          regel="Trägt ein Knoten eine id_rvn_2025, hat er die Nummer aus data/virtuelle_knotenpunkte_alt_neu.csv. "
                "Objekt = id_rvn_2025, Detail = Nummer in der Ausgabe und erwartete Nummer.")
def alt_neu(ctx, ds):
    gdf = ctx.datensatz(ds)
    knoten = _knoten_2025(ctx)
    mit_kennung = gdf[gdf["id_rvn_2025"].notna()]
    falsch = [(alt, f"{nummer}, erwartet {knoten.get(alt)}")
              for alt, nummer in zip(mit_kennung["id_rvn_2025"], mit_kennung[vk.ID_COLUMN]) if knoten.get(alt) != nummer]
    return Ergebnis(geprueft=len(mit_kennung), verstoesse=pd.DataFrame(falsch, columns=["objekt", "detail"]))


@pruefung("AUF-REN", "Aktive Knoten liegen auf dem REN+", datensaetze="VK", schwere=WARNUNG,
          regel=f"Jeder aktive Knoten liegt höchstens {AUF_KANTE_TOLERANZ_M:g} m von einer Kante des REN+ "
                "(ren-network/output/ren_netz.gpkg) entfernt. Warnung, z. B. nach einem neuen Detailnetz. "
                "Gegen das Detailnetz wird nicht geprüft: Viele Knoten von 2025 liegen auf der Geometrie des "
                "Radvorrangnetzes, die bis zu 300 m davon abweicht. Detail = quelle.")
def auf_ren(ctx, ds):
    gdf = ctx.datensatz(ds)
    aktiv = gdf[gdf["status"] == vk.STATUS_ACTIVE]
    netz = gpd.read_file(ctx.eingabe("REN+", REN_PATH), layer=REN_LAYER, columns=["element_nr"]).to_crs(vk.CRS)
    puffer = aktiv[["_key", "geometry"]].set_geometry(aktiv.buffer(AUF_KANTE_TOLERANZ_M))
    nah = gpd.sjoin(puffer, netz[["geometry"]], predicate="intersects")
    weg = aktiv[~aktiv["_key"].isin(nah["_key"])]
    df = gpd.GeoDataFrame({"objekt": weg["_key"].values, "detail": weg["quelle"].fillna("").values},
                          geometry=weg.geometry.values, crs=gdf.crs)
    return Ergebnis(geprueft=len(aktiv), verstoesse=df)
