# -*- coding: utf-8 -*-
"""
Attributprüfungen für B (Radverkehrsanlagen) und C (aggregiertes Netz).

Übernommen aus validate_datensatz_b.py und validate_datensatz_c.py:
fehlende Attribute, NULL-Werte, TODO-Werte, NULL bei „Keine Radinfrastruktur
vorhanden“, UNKNOWN in element_nr, Netzattribute (radverkehrsnetz, hauptverkehrsstrasse), Datenstandardnummern.
"""

import sys
from pathlib import Path

import pandas as pd

from ..framework import Ergebnis, pruefung, verstoesse, zusammenfuegen

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from helpers import datenstandard  # noqa: E402
from helpers import netzattribut, radverkehrsnetz as rvn_klasse  # noqa: E402
# Rule for a missing width, shared with the aggregation (Datensatz C) and the MAID width list
from helpers import breite as breite_regel  # noqa: E402
# Rule for a missing Oberflächenmaterial, shared with the MAID surface list
from helpers import ofm as ofm_regel  # noqa: E402
# Rule for a missing traffic sign on foot and cycle paths, shared with the traffic sign checklist
from helpers import verkehrszeichen as vz_regel  # noqa: E402

PROCESSING = Path(__file__).resolve().parents[2]

# Pflichtattribute je Datensatz (auf Vorhandensein, NULL und TODO geprüft)
PFLICHTATTRIBUTE = {
    "B": ["fuehr", "verkehrsri", "protek", "trennstreifen", "nutz_beschr", "farbe", "breite",
          "pflicht", "strassenname", "Bezirksnummer", "Länge", "beginnt_bei_vp", "endet_bei_vp"],
    "C": ["afid", "element_nr", "beginnt_bei_vp", "endet_bei_vp", "Länge", "ri", "verkehrsri",
          "Bezirksnummer", "strassenname", "fuehr", "pflicht", "breite", "ofm", "farbe", "protek",
          "trennstreifen", "nutz_beschr"],
}

KEINE_RADINFRA = "Keine Radinfrastruktur vorhanden"
MISCHVERKEHR = "Mischverkehr mit motorisiertem Verkehr"

# Kommt von der Kante, nie aus OSM: Kanten des Senatsnetzes ohne Namen (z. B. Wege in Grünanlagen) und in der App
# gezeichnete Kanten haben keinen. Ein leerer strassenname ist deshalb kein NULL-Fehler.
OHNE_NULL_PRUEFUNG = {"strassenname"}

# Bei „Keine Radinfrastruktur vorhanden“ müssen diese Attribute leer sein
LEER_BEI_KEINE_RADINFRA = ["verkehrsri", "protek", "trennstreifen", "nutz_beschr", "farbe", "breite", "pflicht"]


def _mit_radinfra(gdf):
    """Kanten mit Radinfrastruktur; bei „Keine Radinfrastruktur vorhanden“ sind NULL-Werte erwartet."""
    return gdf[gdf["fuehr"] != KEINE_RADINFRA] if "fuehr" in gdf else gdf


@pruefung("ATTRIBUTE", "Pflichtattribute vorhanden", datensaetze=["B", "C"],
          regel="Alle Pflichtattribute existieren als Spalte.")
def attribute_vorhanden(ctx, ds):
    gdf = ctx.datensatz(ds)
    fehlend = [a for a in PFLICHTATTRIBUTE[ds] if a not in gdf.columns]
    df = pd.DataFrame({"objekt": [f"Spalte {a}" for a in fehlend], "detail": "fehlt"})
    return Ergebnis(geprueft=len(PFLICHTATTRIBUTE[ds]), verstoesse=df)


@pruefung("NULL", "Keine NULL-Werte in Pflichtattributen", datensaetze=["B", "C"],
          regel="Pflichtattribute sind gefüllt. Ausnahmen: Kanten ohne Radinfrastruktur; "
                "breite nach helpers/breite.py: in B nur bei Stücken, die eine Breite brauchen (nicht Kreuzungsweg, "
                "nicht Mischverkehr, nicht Radfahrstreifen in Mittellage), in C nie (Lücken stehen dort als „[TODO] Breite fehlt“ und meldet TODO); "
                "ofm in C nie (meldet OFM); strassenname nie (kommt von der Kante; Kanten ohne Namen im Senatsnetz und gezeichnete Kanten haben "
                "keinen). Detail = Attribut.")
def null_werte(ctx, ds):
    gdf = _mit_radinfra(ctx.datensatz(ds))
    teile = []
    for attr in PFLICHTATTRIBUTE[ds]:
        if attr not in gdf or attr in OHNE_NULL_PRUEFUNG:
            continue  # fehlende Spalte meldet ATTRIBUTE
        if attr == "ofm" and ds == "C":
            continue  # OFM reports a missing ofm in C, NULL included
        if attr == "breite":
            if ds == "C":
                continue  # an empty breite in C is intended; its gaps are "[TODO] Breite fehlt" (C-TODO)
            maske = breite_regel.width_missing(gdf["fuehr"], gdf[attr], gdf["tilda_category"]) if "fuehr" in gdf else gdf[attr].isna()
        else:
            maske = gdf[attr].isna()
        teile.append(verstoesse(gdf, maske, attr))
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))


@pruefung("OFM", "Oberflächenmaterial erfasst", datensaetze=["B", "C"],
          regel="Nach helpers/ofm.py: ofm ist eine der fünf Klassen mit Datenstandardnummer (NULL, „Sonstige“, "
                "„NICHT-GEFUNDEN“ und „[TODO] Fehlt“ fehlen), außer bei Kreuzungswegen und ohne Radinfrastruktur. "
                "In B zählt ein Stück nur, wenn die Stücke ohne ofm seiner Kantenrichtung zusammen mindestens 50 m "
                "lang sind. Detail = Wert.")
def ofm_erfasst(ctx, ds):
    gdf = ctx.datensatz(ds)
    if "ofm" not in gdf or "fuehr" not in gdf:
        return Ergebnis(geprueft=len(gdf), verstoesse=verstoesse(gdf, gdf.index != gdf.index))  # ATTRIBUTE meldet
    maske = ofm_regel.b_gap_pieces(gdf) if ds == "B" else ofm_regel.ofm_missing(gdf["fuehr"], gdf["ofm"])
    return Ergebnis(geprueft=len(gdf), verstoesse=verstoesse(gdf, maske, gdf["ofm"].fillna("NULL")))


@pruefung("VERKEHRSZEICHEN", "Verkehrszeichen an Geh- und Radwegen erfasst", datensaetze=["B"],
          regel="Nach helpers/verkehrszeichen.py: Gemeinsame und getrennte Geh- und Radwege (TILDA-Kategorie "
                "footAndCyclewayShared*/footAndCyclewaySegregated*, ohne Kreuzungswege) haben in OSM ein Schild: "
                "traffic_sign, traffic_sign:forward oder traffic_sign:backward (auch „none“). Wege im Bau zählen nicht. "
                "Schild je Richtung und lifecycle kommen aus dem TILDA-Export data-raw-tilda/bikelanes.fgb. "
                "Detail = TILDA-Kategorie.")
def verkehrszeichen_erfasst(ctx, ds):
    gdf = ctx.datensatz(ds)
    extra = vz_regel.tilda_extra(ctx.eingabe("TILDA bikelanes", PROCESSING / vz_regel.TILDA_EXPORT))
    maske = vz_regel.b_missing(gdf, extra)
    return Ergebnis(geprueft=int(vz_regel.needs_sign(gdf["tilda_category"], gdf["fuehr"]).sum()),
                    verstoesse=verstoesse(gdf, maske, gdf["tilda_category"]))


@pruefung("TODO", "Keine TODO-Werte", datensaetze=["B", "C"],
          regel="Kein Pflichtattribut enthält „TODO“ (Groß-/Kleinschreibung egal), "
                "außer bei Kanten ohne Radinfrastruktur. Detail = Attribut.")
def todo_werte(ctx, ds):
    gdf = _mit_radinfra(ctx.datensatz(ds))
    teile = []
    for attr in PFLICHTATTRIBUTE[ds]:
        if attr not in gdf or pd.api.types.is_numeric_dtype(gdf[attr]):
            continue
        maske = gdf[attr].astype(str).str.contains("TODO", case=False, na=False) & gdf[attr].notna()
        teile.append(verstoesse(gdf, maske, attr))
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))


@pruefung("KEINE-RADINFRA-LEER", "„Keine Radinfrastruktur“ ohne Ausstattungswerte", datensaetze=["B", "C"],
          regel=f"Bei fuehr = „{KEINE_RADINFRA}“ sind {', '.join(LEER_BEI_KEINE_RADINFRA)} NULL. "
                "Detail = Attribut mit Wert.")
def keine_radinfra_leer(ctx, ds):
    gdf = ctx.datensatz(ds)
    gdf = gdf[gdf["fuehr"] == KEINE_RADINFRA]
    teile = [verstoesse(gdf, gdf[attr].notna(), attr) for attr in LEER_BEI_KEINE_RADINFRA if attr in gdf]
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))


@pruefung("ELEMENT-NR", "element_nr ohne UNKNOWN", datensaetze=["B", "C"],
          regel="element_nr enthält nicht „UNKNOWN“, jede Kante ist einer Netzkante zugeordnet.")
def element_nr_unknown(ctx, ds):
    gdf = ctx.datensatz(ds)
    maske = gdf["element_nr"].astype(str).str.contains("UNKNOWN", case=False, na=False)
    return Ergebnis(geprueft=len(gdf), verstoesse=verstoesse(gdf, maske, "element_nr"))


# Je Netzattribut (helpers/netzattribut.py) eine Prüfung B-/C-<ATTRIBUT>, z. B. B-RADVERKEHRSNETZ
NETZATTRIBUT_HINWEIS = {rvn_klasse.ATTRIBUT: " (darüber wird das Radvorrangnetz gefiltert)"}


def _netzattribut_pruefung(attribut):
    @pruefung(attribut.name.upper(), f"{attribut.name} vorhanden und gültig", datensaetze=["B", "C"],
              regel=f"Jede Kante trägt {attribut.name} mit einem der Werte {', '.join(attribut.werte)}, "
                    f"auch ohne Radinfrastruktur{NETZATTRIBUT_HINWEIS.get(attribut.name, '')}. Detail = Wert.")
    def netzattribut_vorhanden(ctx, ds):
        gdf = ctx.datensatz(ds)
        if attribut.name not in gdf:
            df = pd.DataFrame({"objekt": [f"Spalte {attribut.name}"], "detail": "fehlt"})
            return Ergebnis(geprueft=1, verstoesse=df)
        werte = gdf[attribut.name]
        return Ergebnis(geprueft=len(gdf), verstoesse=verstoesse(gdf, attribut.ungueltig(werte), werte.fillna("NULL")))


for _attribut in netzattribut.alle():
    _netzattribut_pruefung(_attribut)


@pruefung("DATENSTANDARD", "Datenstandardnummern passen zur Zuordnung", datensaetze=["B", "C"],
          regel=f"{datenstandard.FUEHR_NR_SPALTE} und {datenstandard.OFM_NR_SPALTE} (Text) sind vorhanden und entsprechen "
                "der Zuordnung in helpers/datenstandard.py aus fuehr (bei Radweg verkehrsri) und ofm; NULL, wenn die "
                "Zuordnung keine Nummer ergibt. Detail = Attribut: erwartet, gefunden.")
def datenstandard_nummern(ctx, ds):
    gdf = ctx.datensatz(ds)
    fehlend = [c for c in (datenstandard.FUEHR_NR_SPALTE, datenstandard.OFM_NR_SPALTE) if c not in gdf]
    if fehlend:
        df = pd.DataFrame({"objekt": [f"Spalte {c}" for c in fehlend], "detail": "fehlt"})
        return Ergebnis(geprueft=len(gdf), verstoesse=df)
    fuehr_erwartet, ofm_erwartet = datenstandard.erwartet(gdf)
    teile = []
    for spalte, soll in ((datenstandard.FUEHR_NR_SPALTE, fuehr_erwartet), (datenstandard.OFM_NR_SPALTE, ofm_erwartet)):
        ist = gdf[spalte].astype(object)
        maske = ist.fillna("").ne(soll.astype(object).fillna(""))
        detail = spalte + ": erwartet " + soll.fillna("NULL").astype(str) + ", gefunden " + ist.fillna("NULL").astype(str)
        teile.append(verstoesse(gdf, maske, detail))
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))


# Bei Mischverkehr gibt es keine eigene Radverkehrsanlage: keine Benutzungspflicht,
# keine Protektion, kein Trennstreifen
WERTE_BEI_MISCHVERKEHR = {"protek": "Ohne", "trennstreifen": "entfällt"}


def _ist_wahr(series):
    """pflicht kommt je nach Datei als bool oder als Text „True“/„False“."""
    return series.astype(str).str.strip().str.lower().isin(["true", "1", "ja"])


@pruefung("MISCHVERKEHR", "Mischverkehr ohne Pflicht, Protektion und Trennstreifen", datensaetze=["B", "C"],
          regel=f"Bei fuehr = „{MISCHVERKEHR}“ ist pflicht nie true, protek = „Ohne“ und "
                "trennstreifen = „entfällt“. NULL meldet die Prüfung NULL. Detail = Attribut.")
def mischverkehr(ctx, ds):
    gdf = ctx.datensatz(ds)
    gdf = gdf[gdf["fuehr"] == MISCHVERKEHR]
    teile = []
    if "pflicht" in gdf:
        teile.append(verstoesse(gdf, _ist_wahr(gdf["pflicht"]), "pflicht"))
    for attr, wert in WERTE_BEI_MISCHVERKEHR.items():
        if attr in gdf:
            teile.append(verstoesse(gdf, gdf[attr].notna() & (gdf[attr] != wert), attr))
    return Ergebnis(geprueft=len(gdf), verstoesse=zusammenfuegen(teile))
