# -*- coding: utf-8 -*-
"""
netz.py
Pfade der Prozessierung. Zielnetz ist das REN+, also alle Netzquellen gemeinsam (ren-network/output/ren_netz.gpkg).
Mit den Korrekturen aus der App Netzanpassungen (netzanpassungen/apply_app_result.py) liegt daneben
ren_netz_korrigiert.gpkg; das Matching rechnet damit, solange die Datei existiert (--quelle, siehe waehle_quelle).

Jeder Lauf von execute_processing.sh schreibt zwei Fassungen der Datensätze A, B und C (datensaetze()):
- ren: das ganze REN+, Dateien mit dem Zusatz _ren
- rvn: das Radvorrangnetz als Teilnetz des REN+ (radverkehrsnetz = Radvorrangnetz, scripts/export_rvn_teilnetz.py),
  unter den bisherigen RVN-Namen ohne Zusatz

Virtuelle Knotenpunkte teilen die Kanten nur in netzanpassungen/apply_app_result.py; scripts/prepare_ren_netz.py
prüft das nur. Alle Pfade sind relativ zu processing/.
"""

import logging
from pathlib import Path

# Eingangsnetz und Netz für das Matching (process_radnetz.sh, scripts/prepare_ren_netz.py)
QUELLE = "../ren-network/output/ren_netz.gpkg"
QUELLE_KORRIGIERT = "../ren-network/output/ren_netz_korrigiert.gpkg"
QUELLE_LAYER = "ren_netz"
MATCHING_NETZ = "output/ren/ren_netz_details_combined.fgb"

# TILDA-Routing (scripts/prepare_tilda_routing.py); die Rust-Konfiguration (map-matching/config/default.toml) liest
# denselben Ordner
TILDA_ROUTING_DIR = "output/TILDA-routing-ren"

# Bushaltestellen am Netz (scripts/prepare_bus_stops.py), Eingang der Schutzstreifen-Konvertierung
BUSHALTESTELLEN = "output/bus_stops_on_ren.fgb"

# Ausgabeordner des Rust-Matchings (Datensatz A des REN+) und Ordner von Datensatz A des RVN-Teilnetzes
MATCHING_DIR = "output/map-matching-ren"
RVN_MATCHING_DIR = "output/map-matching"

# Fassungen der Ausgaben: das ganze REN+ und das RVN-Teilnetz
TEILNETZE = ("ren", "rvn")

# Welche Quelle das REN+ liefert: korrigiert, falls vorhanden (auto), oder erzwungen
QUELLE_WAHL = ("auto", "korrigiert", "original")
DEFAULT_QUELLE = "auto"


def waehle_quelle(wahl=DEFAULT_QUELLE):
    """Eingangsnetz der Prozessierung: (Pfad, korrigiert).

    auto: ren_netz_korrigiert.gpkg, wenn die Datei existiert, sonst das Original.
    korrigiert: wie auto, bricht aber ab, wenn die Datei fehlt.
    original: immer ren_netz.gpkg (der Stand, den der Kunde bekommt).
    """
    vorhanden = Path(QUELLE_KORRIGIERT).exists()
    if wahl == "korrigiert" and not vorhanden:
        raise SystemExit(f"{QUELLE_KORRIGIERT} fehlt. Zuerst python netzanpassungen/apply_app_result.py ausführen "
                         f"oder --quelle original wählen.")
    if wahl != "original" and vorhanden:
        logging.info(f"Eingangsnetz: korrigiertes REN+ ({QUELLE_KORRIGIERT})")
        return QUELLE_KORRIGIERT, True
    grund = "auf Wunsch (--quelle original)" if wahl == "original" else "keine korrigierte Fassung vorhanden"
    logging.info(f"Eingangsnetz: Original-REN+ ({QUELLE}), {grund}")
    return QUELLE, False


def datei_zusatz(teilnetz="ren", clip=None):
    """Zusatz der Ausgabedateien: _ren für das REN+, nichts für das RVN-Teilnetz, dann _<region>."""
    if teilnetz not in TEILNETZE:
        raise ValueError(f"Unbekanntes Teilnetz {teilnetz!r} (erlaubt: {', '.join(TEILNETZE)})")
    return ("_ren" if teilnetz == "ren" else "") + (f"_{clip}" if clip else "")


def datensaetze(teilnetz="ren", clip=None):
    """Pfade der Datensätze A, B und C einer Fassung (ren oder rvn), relativ zu processing/."""
    zusatz = datei_zusatz(teilnetz, clip)
    ordner_a = MATCHING_DIR if teilnetz == "ren" else RVN_MATCHING_DIR
    return {
        "A": f"{ordner_a}/matched_tilda_ways{f'_{clip}' if clip else ''}.fgb",
        "B": f"output/snapping_converted_bikelanes{zusatz}.fgb",
        "C": f"output/aggregated_rvn_final{zusatz}.gpkg",
    }


def add_quelle_argument(parser):
    """Fügt --quelle zu einem argparse-Parser hinzu."""
    parser.add_argument("--quelle", choices=QUELLE_WAHL, default=DEFAULT_QUELLE,
                        help="REN+-Eingangsnetz: korrigiert (aus der App Netzanpassungen) oder original. "
                             "Standard auto: korrigiert, wenn ren_netz_korrigiert.gpkg existiert")
