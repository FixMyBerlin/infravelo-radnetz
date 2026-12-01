# -*- coding: utf-8 -*-
"""
pfade.py
Gemeinsame Pfade und Argumente der Analyse-Skripte.

Die Dateinamen folgen execute_processing.sh: das REN+ mit dem Suffix `_ren`, dazu der Zuschnitt (`_<clip>`).
Ordner kommen aus helpers/netz.py.

Verwendung in einem Analyse-Skript:

    from pfade import argumente, Pfade
    args = argumente("Was das Skript auswertet").parse_args()
    p = Pfade(args.clip)
    gdf = gpd.read_file(p.snapping_enriched)
"""

import argparse
import sys
from pathlib import Path

PROCESSING = Path(__file__).resolve().parents[1]
if str(PROCESSING) not in sys.path:
    sys.path.insert(0, str(PROCESSING))

from helpers.netz import MATCHING_DIR, TILDA_ROUTING_DIR, datei_zusatz  # noqa: E402

OUTPUT = PROCESSING / "output"
ANALYSIS_DIR = OUTPUT / "analysis"
CLIPS = ("neukoelln", "norden", "sueden")


def argumente(beschreibung: str) -> argparse.ArgumentParser:
    """Parser mit --clip; das Skript kann weitere Argumente ergänzen."""
    parser = argparse.ArgumentParser(description=beschreibung)
    parser.add_argument("--clip", choices=CLIPS, default=None, help="Zuschnitt (Standard: ganz Berlin)")
    return parser


class Pfade:
    """Ein- und Ausgabedateien der Prozessierung (REN+) für einen Zuschnitt."""

    def __init__(self, clip: str | None = None):
        self.clip = clip
        self.clip_suffix = f"_{clip}" if clip else ""
        self.suffix = datei_zusatz("ren", clip)

    def _out(self, name: str, endung: str = "fgb") -> Path:
        return OUTPUT / f"{name}{self.suffix}.{endung}"

    @property
    def snapping_enriched(self) -> Path:
        """Netz mit den Attributen aus dem Matching, vor der Konvertierung (Eingang von start_bikelane_conversion.py)."""
        return self._out("snapping_network_enriched")

    @property
    def datensatz_b(self) -> Path:
        """Datensatz B, Radverkehrsanlagen."""
        return self._out("snapping_converted_bikelanes")

    @property
    def datensatz_c(self) -> Path:
        """Datensatz C, aggregiertes Netz."""
        return self._out("aggregated_rvn_final", "gpkg")

    @property
    def matched_tilda_ways(self) -> Path:
        """TILDA-Wege mit gematchter Länge (Rust-Matching)."""
        return PROCESSING / MATCHING_DIR / f"matched_tilda_ways{self.clip_suffix}.fgb"

    def tilda_routing(self, quelle: str) -> Path:
        """Übersetzte TILDA-Routing-Wege, quelle = bikelanes | streets | paths."""
        return PROCESSING / TILDA_ROUTING_DIR / f"TILDA Routing {quelle.title()} Translated.fgb"

    @property
    def knotenpunkte(self) -> Path:
        """Knotenpunkte, wie sie start_bikelane_conversion.py für die Konvertierung an Kreuzungen liest."""
        from helpers.knotenpunkte import knotenpunkte_pfad
        return knotenpunkte_pfad()

    @property
    def knotenpunkte_abgabe(self) -> Path:
        """Knotenpunkte des REN+, Abgabestand (deckt auch das RVN ab); derselbe Pfad wie Datensatz K der Validierung."""
        from validation.datasets import KNOTENPUNKTE_PATH
        return KNOTENPUNKTE_PATH

    def analyse(self, name: str) -> Path:
        """Ausgabedatei unter output/analysis/, mit Suffix; legt den Ordner an."""
        ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
        stamm, _, endung = name.rpartition(".")
        return ANALYSIS_DIR / f"{stamm}{self.suffix}.{endung}"
