# -*- coding: utf-8 -*-
"""
netz.py
Zielnetz der Prozessierung: das REN+, also alle Netzquellen gemeinsam (ren-network/output/ren_netz.gpkg).
Mit den Korrekturen aus der App Netzanpassungen (netzanpassungen/apply_app_result.py) liegt daneben
ren_netz_korrigiert.gpkg. Das Matching rechnet standardmäßig mit dem korrigierten Netz, solange die Datei existiert
(--quelle, siehe waehle_quelle).

Das Radvorrangnetz (RVN) ist ein Teilnetz des REN+-Ergebnisses (scripts/export_rvn_teilnetz.py) und trägt die
bisherigen RVN-Dateinamen (Schlüssel "rvn" in MATCHING_DIR und datei_zusatz). Den alten Zweig --netz rvn, der das
Radvorrangnetz 2025 (data/Berlin Radvorrangsnetz.fgb) eigenständig vorbereitet und gematcht hat, gibt es seit 2026-12
nicht mehr; --netz nimmt nur noch ren an.

Virtuelle Knotenpunkte (netzanpassungen/output/virtuelle_knoten.gpkg, read_active() aus data/virtuelle_knotenpunkte.py)
teilen das REN+ nur in netzanpassungen/apply_app_result.py; scripts/prepare_ren_netz.py prüft das nur. Alle Pfade sind
relativ zu processing/.
"""

import logging
from pathlib import Path

NETZE = ("ren",)
DEFAULT_NETZ = "ren"

# Eingangsnetz und Ausgabe von process_radnetz.sh (scripts/prepare_ren_netz.py)
PFADE = {
    "ren": {
        "quelle": "../ren-network/output/ren_netz.gpkg",
        "quelle_layer": "ren_netz",
        "quelle_korrigiert": "../ren-network/output/ren_netz_korrigiert.gpkg",
        "kombiniert": "output/ren/ren_netz_details_combined.fgb",
    },
}

# TILDA-Routing (prepare_tilda_routing.py), ganz Berlin. Die Rust-Konfiguration (map-matching/config/default.toml)
# liest denselben Ordner.
TILDA_ROUTING_DIR = {
    "ren": "output/TILDA-routing-ren",
}

# Bushaltestellen am Zielnetz (scripts/prepare_bus_stops.py), Eingang der Schutzstreifen-Konvertierung
BUSHALTESTELLEN = {
    "ren": "output/bus_stops_on_ren.fgb",
}

# Ausgabeordner des Rust-Matchings (map-matching/config/default.toml); "rvn" ist der Ordner des RVN-Teilnetzes
# (Datensatz A, scripts/export_rvn_teilnetz.py)
MATCHING_DIR = {
    "rvn": "output/map-matching",
    "ren": "output/map-matching-ren",
}


# Welche Quelle das REN+ liefert: korrigiert, falls vorhanden (auto), oder erzwungen
QUELLE_WAHL = ("auto", "korrigiert", "original")
DEFAULT_QUELLE = "auto"


def waehle_quelle(netz=DEFAULT_NETZ, wahl=DEFAULT_QUELLE):
    """Eingangsnetz der Prozessierung: (Pfad, korrigiert).

    auto: ren_netz_korrigiert.gpkg, wenn die Datei existiert, sonst das Original.
    korrigiert: wie auto, bricht aber ab, wenn die Datei fehlt.
    original: immer ren_netz.gpkg (der Stand, den der Kunde bekommt).
    """
    pfade = PFADE[netz]
    korrigiert_pfad = pfade["quelle_korrigiert"]
    vorhanden = Path(korrigiert_pfad).exists()
    if wahl == "korrigiert" and not vorhanden:
        raise SystemExit(f"{korrigiert_pfad} fehlt. Zuerst python netzanpassungen/apply_app_result.py ausführen "
                         f"oder --quelle original wählen.")
    if wahl != "original" and vorhanden:
        logging.info(f"Eingangsnetz: korrigiertes REN+ ({korrigiert_pfad})")
        return korrigiert_pfad, True
    grund = "auf Wunsch (--quelle original)" if wahl == "original" else "keine korrigierte Fassung vorhanden"
    logging.info(f"Eingangsnetz: Original-REN+ ({pfade['quelle']}), {grund}")
    return pfade["quelle"], False


def datei_zusatz(netz=DEFAULT_NETZ, clip=None):
    """Zusatz der Ausgabedateien: _ren für das REN+, nichts für das RVN-Teilnetz (netz="rvn"), dann _<region>."""
    return ("_ren" if netz == "ren" else "") + (f"_{clip}" if clip else "")


def add_quelle_argument(parser):
    """Fügt --quelle zu einem argparse-Parser hinzu."""
    parser.add_argument("--quelle", choices=QUELLE_WAHL, default=DEFAULT_QUELLE,
                        help="REN+-Eingangsnetz: korrigiert (aus der App Netzanpassungen) oder original. "
                             "Standard auto: korrigiert, wenn ren_netz_korrigiert.gpkg existiert")


def add_netz_argument(parser):
    """Fügt --netz zu einem argparse-Parser hinzu."""
    parser.add_argument("--netz", choices=NETZE, default=DEFAULT_NETZ,
                        help="Zielnetz: ren (REN+, alle Netzquellen gemeinsam), einziger Wert. Das RVN entsteht als Teilnetz "
                             "des REN+ (scripts/export_rvn_teilnetz.py)")
