#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_rvn_teilnetz.py
--------------------------------------------------------------------
Das Radvorrangnetz (RVN) wird nicht mehr separat prozessiert, sondern ist ein Teilnetz des REN+-Ergebnisses.
Dieses Skript schreibt die RVN-Dateien unter den bisherigen RVN-Namen (wie sie `execute_processing.sh --netz rvn`
schrieb, ohne den Zusatz _ren) aus den REN+-Dateien. Spalten, Reihenfolge, Werte und Layer-Aufbau bleiben wie in der
REN+-Datei; afid, sfid und lfd_nr werden nicht neu nummeriert.

REGEL
- Kanten (Datensatz B und C): radverkehrsnetz == 'Radvorrangnetz' (helpers/radverkehrsnetz.py).
- Knoten: dieselbe Regel. Das Knotenattribut radverkehrsnetz ist die höchste Klasse der anliegenden Kanten, ein Knoten
  gehört also genau dann zum RVN, wenn eine anliegende Kante Radvorrangnetz ist.
- Datensatz A (TILDA-Wege): die Wege, auf die B-RVN über tilda_id und tilda_ids verweist. A selbst hat keine
  element_nr und kein radverkehrsnetz. Achtung: gematcht_m und gewonnen_m beziehen sich auf das ganze REN+
  (Matching je TILDA-Weg über alle Netzquellen), nicht auf das Radvorrangnetz allein.

EINGABE -> AUSGABE (relativ zu processing/; mit --clip <region> kommt _<region> an den Dateinamen)
  A  output/map-matching-ren/matched_tilda_ways[_clip].fgb         -> output/map-matching/matched_tilda_ways[_clip].fgb
  B  output/snapping_converted_bikelanes_ren[_clip].fgb            -> output/snapping_converted_bikelanes[_clip].fgb
  C  output/aggregated_rvn_final_ren[_clip].gpkg                   -> output/aggregated_rvn_final[_clip].gpkg
     (Layer: bei einem Layer heißt er wie der Ausgabe-Dateistamm, bei mehreren bleiben die Namen)
  Knoten  ../knotenpunkte/output/knotenpunkte_abgabe.gpkg          -> ../knotenpunkte/output/knotenpunkte_abgabe_rvn.gpkg
          (Layer knotenpunkte, dazu .geojson in WGS84)

Aufruf (aus processing/):
    python scripts/export_rvn_teilnetz.py [--clip neukoelln|norden|sueden]   # A, B, C
    python scripts/export_rvn_teilnetz.py --knoten                           # nur die Knoten
(execute_processing.sh --netz ren ruft den ersten Aufruf am Ende von Schritt 4 auf, 3_publish_ergebnisse_tilda.sh den zweiten.)
"""

import argparse
import logging
import os
import sys
from pathlib import Path

import pyogrio

PROCESSING_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROCESSING_DIR))
from helpers.netz import MATCHING_DIR, datei_zusatz  # noqa: E402
from helpers.radverkehrsnetz import ATTRIBUT, RVN_VORRANG  # noqa: E402

KNOTEN_LAYER = "knotenpunkte"
KNOTEN_REN = PROCESSING_DIR.parent / "knotenpunkte" / "output" / "knotenpunkte_abgabe.gpkg"
KNOTEN_RVN = PROCESSING_DIR.parent / "knotenpunkte" / "output" / "knotenpunkte_abgabe_rvn.gpkg"
COORDINATE_PRECISION = 7


def dateien(netz, clip=None):
    """Pfade der Datensätze A, B und C eines Netzes, relativ zu processing/."""
    zusatz = datei_zusatz(netz, clip)
    clip_zusatz = f"_{clip}" if clip else ""
    return {
        "A": f"{MATCHING_DIR[netz]}/matched_tilda_ways{clip_zusatz}.fgb",
        "B": f"output/snapping_converted_bikelanes{zusatz}.fgb",
        "C": f"output/aggregated_rvn_final{zusatz}.gpkg",
    }


def nur_vorrang(gdf, name):
    """Zeilen mit radverkehrsnetz == Radvorrangnetz. ValueError(name), wenn die Spalte fehlt oder nichts übrig bleibt."""
    if ATTRIBUT not in gdf.columns:
        raise ValueError(f"{name}: Spalte {ATTRIBUT} fehlt")
    ergebnis = gdf[gdf[ATTRIBUT] == RVN_VORRANG]
    if ergebnis.empty:
        raise ValueError(f"{name}: keine Zeile mit {ATTRIBUT} = {RVN_VORRANG}")
    return ergebnis


def tilda_ids(b_rvn):
    """TILDA-IDs aus den Spalten tilda_id und tilda_ids (;-getrennt) als Menge, ohne leere Werte."""
    ids = set()
    for spalte in ("tilda_id", "tilda_ids"):
        if spalte not in b_rvn.columns:
            continue
        for wert in b_rvn[spalte]:
            if wert is None or wert != wert:
                continue
            for teil in str(wert).split(";"):
                teil = teil.strip()
                if teil:
                    ids.add(teil)
    return ids


def nur_tilda_wege(a, ids):
    """Zeilen von Datensatz A, deren tilda_id in ids liegt."""
    return a[a["tilda_id"].isin(ids)]


def _tmp_pfad(ziel):
    ziel = Path(ziel)
    return ziel.with_name(f"{ziel.stem}.tmp{ziel.suffix}")


def _schreibe_atomar(ziel, schreiben):
    """Schreibt erst in <stem>.tmp<suffix> im Zielordner und ersetzt dann die Zieldatei."""
    ziel = Path(ziel)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_pfad(ziel)
    if tmp.exists():
        tmp.unlink()
    try:
        schreiben(tmp)
        os.replace(tmp, ziel)
    finally:
        if tmp.exists():
            tmp.unlink()


def exportiere_fgb(ren_pfad, rvn_pfad, filter_funktion):
    """Liest eine FlatGeobuf, filtert und schreibt sie. Gibt (Zeilen REN, Zeilen RVN, gdf) zurück.

    Der Layername bleibt, außer er ist der Dateistamm der REN-Datei (z. B. snapping_converted_bikelanes_ren):
    dann heißt er wie der Stamm der RVN-Datei, wie beim alten Zweig --netz rvn.
    """
    layer = pyogrio.read_info(ren_pfad)["layer_name"]
    if not layer or layer == Path(ren_pfad).stem:
        layer = Path(rvn_pfad).stem
    gdf = pyogrio.read_dataframe(ren_pfad)
    ergebnis = filter_funktion(gdf)
    _schreibe_atomar(rvn_pfad, lambda tmp: pyogrio.write_dataframe(ergebnis, tmp, layer=layer))
    return len(gdf), len(ergebnis), ergebnis


def exportiere_gpkg(ren_pfad, rvn_pfad, name):
    """Filtert jeden Layer des REN-GeoPackages. Bei genau einem Layer heißt er wie der Ausgabe-Dateistamm."""
    layer_namen = [str(n) for n in pyogrio.list_layers(ren_pfad)[:, 0]]
    layer = {}
    for n in layer_namen:
        gdf = pyogrio.read_dataframe(ren_pfad, layer=n)
        layer[n] = (gdf, nur_vorrang(gdf, f"{name} (Layer {n})"))
    ziel_namen = {n: (Path(rvn_pfad).stem if len(layer_namen) == 1 else n) for n in layer_namen}

    def schreiben(tmp):
        for i, n in enumerate(layer_namen):
            pyogrio.write_dataframe(layer[n][1], tmp, layer=ziel_namen[n], driver="GPKG", append=i > 0)

    _schreibe_atomar(rvn_pfad, schreiben)
    return sum(len(g) for g, _ in layer.values()), sum(len(e) for _, e in layer.values())


def exportiere_knoten(ren_pfad=KNOTEN_REN, rvn_pfad=KNOTEN_RVN):
    """Filtert die Knoten auf das RVN und schreibt GeoPackage (Layer knotenpunkte) und GeoJSON (WGS84)."""
    knoten = pyogrio.read_dataframe(ren_pfad, layer=KNOTEN_LAYER)
    rvn = nur_vorrang(knoten, "Knotenpunkte")
    _schreibe_atomar(rvn_pfad, lambda tmp: pyogrio.write_dataframe(rvn, tmp, layer=KNOTEN_LAYER, driver="GPKG"))
    geojson = Path(rvn_pfad).with_suffix(".geojson")
    _schreibe_atomar(geojson, lambda tmp: pyogrio.write_dataframe(
        rvn.to_crs("EPSG:4326"), tmp, layer=geojson.stem, driver="GeoJSON", COORDINATE_PRECISION=COORDINATE_PRECISION))
    return len(knoten), len(rvn), geojson


def _pruefe_ausgabe(ren_pfad, rvn_pfad, name):
    """Ausgabe enthält nur Radvorrangnetz, Spalten wie die Eingabe in gleicher Reihenfolge."""
    for layer in pyogrio.list_layers(rvn_pfad)[:, 0]:
        spalten_ren = list(pyogrio.read_info(ren_pfad, layer=_ren_layer(ren_pfad, layer, rvn_pfad))["fields"])
        info = pyogrio.read_info(rvn_pfad, layer=str(layer))
        if list(info["fields"]) != spalten_ren:
            raise SystemExit(f"{name}: Spalten der Ausgabe weichen von der Eingabe ab")
        werte = pyogrio.read_dataframe(rvn_pfad, layer=str(layer), columns=[ATTRIBUT], read_geometry=False)[ATTRIBUT]
        if not (werte == RVN_VORRANG).all():
            raise SystemExit(f"{name}: Ausgabe enthält Zeilen außerhalb des Radvorrangnetzes")


def _ren_layer(ren_pfad, rvn_layer, rvn_pfad):
    """Layer der REN-Datei, der zum Ausgabe-Layer gehört (bei einem einzigen Layer der einzige)."""
    ren_layer = [str(n) for n in pyogrio.list_layers(ren_pfad)[:, 0]]
    return ren_layer[0] if len(ren_layer) == 1 else str(rvn_layer)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s", datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(description="Schreibt das RVN als Teilnetz des REN+-Ergebnisses unter den bisherigen RVN-Namen.")
    parser.add_argument("--clip", choices=["neukoelln", "norden", "sueden"], help="Regionaler Zuschnitt (Dateiname-Zusatz)")
    parser.add_argument("--knoten", action="store_true", help="Nur die Knotenpunkte filtern (statt A, B, C)")
    args = parser.parse_args()

    if args.knoten:
        if not KNOTEN_REN.exists():
            raise SystemExit(f"Nicht gefunden: {KNOTEN_REN}. Zuerst knotenpunkte/merge_bewertungen.py <ratings>.geojson ausführen.")
        try:
            gesamt, anzahl, geojson = exportiere_knoten()
        except ValueError as e:
            raise SystemExit(str(e))
        logging.info(f"Knoten: {gesamt} -> {anzahl}: {KNOTEN_RVN} und {geojson}")
        return

    os.chdir(PROCESSING_DIR)
    ren = dateien("ren", args.clip)
    rvn = dateien("rvn", args.clip)
    for schluessel in ("A", "B", "C"):
        if not os.path.exists(ren[schluessel]):
            raise SystemExit(f"Nicht gefunden: {ren[schluessel]}. Zuerst ./execute_processing.sh --netz ren"
                             + (f" --clip {args.clip}" if args.clip else ""))

    try:
        gesamt, anzahl, b_rvn = exportiere_fgb(ren["B"], rvn["B"], lambda g: nur_vorrang(g, "Datensatz B"))
        logging.info(f"B: {gesamt} -> {anzahl} Zeilen: {rvn['B']}")
        _pruefe_ausgabe(ren["B"], rvn["B"], "B")

        gesamt, anzahl = exportiere_gpkg(ren["C"], rvn["C"], "Datensatz C")
        logging.info(f"C: {gesamt} -> {anzahl} Zeilen: {rvn['C']}")
        _pruefe_ausgabe(ren["C"], rvn["C"], "C")
    except ValueError as e:
        raise SystemExit(str(e))

    ids = tilda_ids(b_rvn)
    gesamt, anzahl, _ = exportiere_fgb(ren["A"], rvn["A"], lambda g: nur_tilda_wege(g, ids))
    logging.info(f"A: {gesamt} -> {anzahl} TILDA-Wege (gematcht_m/gewonnen_m gelten für das ganze REN+): {rvn['A']}")


if __name__ == "__main__":
    main()
