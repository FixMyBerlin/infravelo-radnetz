# -*- coding: utf-8 -*-
"""
knotenpunkte.py
Knotenpunkte des REN+ für die Prozessierung: knotenpunkte_abgabe.gpkg (knotenpunkte/merge_bewertungen.py, mit den
Bewertungen der Knotenpunkt-App), solange es sie nicht gibt knotenpunkte_gesamt.gpkg (knotenpunkte/build_knotenpunkte.py,
nur die Bewertungen von 2025). start_bikelane_conversion.py
konvertiert an Knoten mit KP_Nichtbetrachten = 0 kurze Abschnitte zu „Kreuzungsweg (Konvertiert)“
(helpers/convert_segments_near_intersections.py); noch nicht bewertete Knoten (leer) zählen nicht.
"""

import logging
import sys
from pathlib import Path

import geopandas as gpd

from helpers.globals import DEFAULT_CRS

KNOTENPUNKTE_DIR = Path(__file__).resolve().parents[2] / "knotenpunkte" / "output"
KNOTENPUNKTE_GESAMT = KNOTENPUNKTE_DIR / "knotenpunkte_gesamt.gpkg"
KNOTENPUNKTE_ABGABE = KNOTENPUNKTE_DIR / "knotenpunkte_abgabe.gpkg"
NETZ_PFAD = Path(__file__).resolve().parents[2] / "ren-network" / "output" / "ren_netz.gpkg"


def knotenpunkte_pfad(gesamt=KNOTENPUNKTE_GESAMT, abgabe=KNOTENPUNKTE_ABGABE):
    """Die Knotenliste mit den Bewertungen: abgabe, sobald es sie gibt, sonst gesamt.

    Nur KP_Nichtbetrachten = 0 zählt, und das tragen in gesamt nur die Knoten von 2025. abgabe hat zusätzlich die
    Bewertungen der Knotenpunkt-App, deshalb gilt sie auch, wenn gesamt neuer ist (dann mit Warnung)."""
    if abgabe.exists():
        if gesamt.exists() and abgabe.stat().st_mtime < gesamt.stat().st_mtime:
            logging.warning(f"{abgabe.name} ist älter als {gesamt.name}: neue Knoten fehlen darin, bis "
                            "knotenpunkte/merge_bewertungen.py erneut läuft")
        return abgabe
    if gesamt.exists():
        logging.warning(f"{abgabe.name} fehlt (knotenpunkte/merge_bewertungen.py mit dem Export der Knotenpunkt-App): "
                        f"ohne die Bewertungen der App, Kreuzungswege nur an den bewerteten Knoten von 2025")
        return gesamt
    logging.error(f"Keine Knotenpunkte: {gesamt} fehlt. Zuerst ../.venv/bin/python ../knotenpunkte/build_knotenpunkte.py")
    sys.exit(1)


def load_knotenpunkte(path):
    """Knotenpunkte in DEFAULT_CRS; meldet, an wie vielen konvertiert wird (KP_Nichtbetrachten = 0)."""
    knoten = gpd.read_file(path)
    if knoten.crs is None or knoten.crs.to_epsg() != DEFAULT_CRS:
        knoten = knoten.to_crs(DEFAULT_CRS)
    werte = knoten["KP_Nichtbetrachten"]
    logging.info(f"Knotenpunkte: {path} ({len(knoten)} Knoten; KP_Nichtbetrachten = 0: {int((werte == 0).sum())}, "
                 f"= 1: {int((werte == 1).sum())}, noch nicht bewertet: {int(werte.isna().sum())})")
    if path.parent == KNOTENPUNKTE_DIR and NETZ_PFAD.exists() and path.stat().st_mtime < NETZ_PFAD.stat().st_mtime:
        logging.warning(f"{path.name} ist älter als {NETZ_PFAD.name}: knotenpunkte/build_knotenpunkte.py erneut laufen lassen")
    return knoten
