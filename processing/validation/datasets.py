# -*- coding: utf-8 -*-
"""
datasets.py
--------------------------------------------------------------------
Die geprüften Datensätze, ihre Dateien und ihre stabilen Objektschlüssel.

Kürzel (wie in VALIDIERUNG_OFFEN.md):
- B  = snapping_converted_bikelanes (Radverkehrsanlagen je Kante, konvertiert)
- C  = aggregated_rvn_final (aggregiert, ein Layer; ältere Läufe mit Layern hinrichtung/gegenrichtung)
- K  = Knotenpunkte, Abgabestand (knotenpunkte/output/knotenpunkte_abgabe.gpkg)
- VK = Virtuelle Knotenpunkte, Ausgabe von Schritt 3 (netzanpassungen/output/virtuelle_knoten.gpkg)

Der Schlüssel `_key` muss über Läufe hinweg gleich bleiben, damit der Diff
neue und behobene Verstöße erkennt. Zeilennummern (afid, sfid, Index) taugen
dafür nicht. Kommt ein Schlüssel mehrfach vor, wird er mit #2, #3 …
nach Lage (Bounding Box) durchnummeriert.
"""

import hashlib
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import pandas as pd

from .framework import EingabeFehlt

PROCESSING_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = PROCESSING_DIR.parent

sys.path.insert(0, str(PROCESSING_DIR))
sys.path.insert(0, str(REPO_DIR / "data"))
from helpers.clipping import clip_to_region  # noqa: E402
from helpers.datensatz_c import read_datensatz_c  # noqa: E402
from helpers.globals import DEFAULT_CRS  # noqa: E402
from helpers.netz import TEILNETZE, datensaetze  # noqa: E402
from helpers import bezirke  # noqa: E402
from helpers import radverkehrsnetz as rvn_klasse  # noqa: E402
import virtuelle_knotenpunkte as vk  # noqa: E402

DATENSAETZE = {
    "B": "Radverkehrsanlagen (snapping_converted_bikelanes)",
    "C": "Aggregiertes Netz (aggregated_rvn_final)",
    "K": "Knotenpunkte (knotenpunkte_abgabe)",
    "VK": "Virtuelle Knotenpunkte (Schritt 3)",
}

KP_ID = "Knotenpunkt‐ID"  # Achtung: Bindestrich ist U+2010, nicht ASCII


def stabile_schluessel(gdf, teile):
    """Schlüssel aus Spalten (Liste) bzw. Funktion; Dubletten werden nach Lage durchnummeriert."""
    key = teile(gdf) if callable(teile) else gdf[teile].astype(str).agg(" ".join, axis=1)
    key = key.astype(str)
    if key.duplicated().any():
        if isinstance(gdf, gpd.GeoDataFrame):
            b = gdf.geometry.bounds
            order = pd.concat([key.rename("k"), b.round(1)], axis=1)
            n = order.sort_values(["k", "minx", "miny", "maxx", "maxy"], kind="stable").groupby("k").cumcount() + 1
        else:
            n = key.groupby(key).cumcount() + 1
        n = n.reindex(key.index)
        key = key.where(n == 1, key + "#" + n.astype(str))
    return key


def _relativ(path):
    try:
        return str(Path(path).resolve().relative_to(REPO_DIR))
    except ValueError:
        return str(path)


def fingerabdruck(path):
    """Größe, Änderungszeit und Hash einer Datei; damit sieht der Diff, ob sich Eingaben geändert haben."""
    p = Path(path)
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    stat = p.stat()
    return {
        "pfad": _relativ(p),
        "bytes": stat.st_size,
        "geaendert": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "sha256": h.hexdigest()[:16],
    }


@dataclass
class Kontext:
    teilnetz: str  # ren: das ganze REN+, rvn: Radvorrangnetz (Abgabe 1), abgabe2/abgabe3: die Bezirke der Abgabe
    clip: str | None
    output_dir: Path
    eingaben: dict = field(default_factory=dict)  # Name -> Fingerabdruck (+ Objekte)
    _cache: dict = field(default_factory=dict, repr=False)

    def eingabe(self, name, path):
        """Pfad einer Eingabedatei; meldet sie für die Lauf-Metadaten an. Fehlt sie: EingabeFehlt."""
        p = Path(path)
        if not p.exists():
            raise EingabeFehlt(_relativ(p))
        if name not in self.eingaben:
            self.eingaben[name] = fingerabdruck(p)
        return p

    def datensatz(self, ds):
        """GeoDataFrame des Datensatzes mit Spalte `_key`; je Lauf nur einmal geladen."""
        if ds not in self._cache:
            try:
                gdf = LADER[ds](self)
            except EingabeFehlt as e:
                self._cache[ds] = e
                raise
            self._cache[ds] = gdf
            self.eingaben[ds]["objekte"] = len(gdf)
        if isinstance(self._cache[ds], Exception):
            raise self._cache[ds]
        return self._cache[ds]


# B und C kommen immer aus den REN+-Dateien. --teilnetz rvn prüft das Radvorrangnetz 2026: die Kanten mit
# radverkehrsnetz = Radvorrangnetz, wie tilda-static-data (filterRvn.ts) und wie bei K und VK.


# Die Validierung prüft außerdem je Abgabe: Abgabe 1 ist das Radvorrangnetz (rvn), Abgabe 2 und 3 sind die Bezirke,
# die data/Berlin Bezirke.gpkg der Abgabe zuordnet (helpers/bezirke.py), über die Spalte Bezirksnummer.
ABGABE_TEILNETZE = {f"abgabe{nr}": nr for nr in bezirke.abgaben()}
TEILNETZE_VALIDIERUNG = (*TEILNETZE, *ABGABE_TEILNETZE)
BEZIRK_SPALTE = "Bezirksnummer"


def _nur_teilnetz(ctx, gdf):
    """Nur die Zeilen des Teilnetzes: bei rvn über radverkehrsnetz, bei abgabe<n> über die Bezirksnummer."""
    if ctx.teilnetz in ABGABE_TEILNETZE:
        if BEZIRK_SPALTE not in gdf:
            raise ValueError(f"--teilnetz {ctx.teilnetz} filtert über {BEZIRK_SPALTE}, die Spalte fehlt")
        nummern = bezirke.bezirksnummern(ABGABE_TEILNETZE[ctx.teilnetz])
        return gdf[gdf[BEZIRK_SPALTE].isin(nummern)].reset_index(drop=True)
    if ctx.teilnetz != "rvn":
        return gdf
    if rvn_klasse.ATTRIBUT not in gdf:
        raise ValueError(f"--teilnetz rvn filtert über {rvn_klasse.ATTRIBUT}, die Spalte fehlt "
                         "(Prozessierung neu laufen lassen)")
    return gdf[gdf[rvn_klasse.ATTRIBUT] == rvn_klasse.RVN_VORRANG].reset_index(drop=True)


def _lade_b(ctx):
    path = ctx.output_dir / Path(datensaetze("ren", ctx.clip)["B"]).name
    if ctx.clip and not path.exists():
        # wie bisher: fehlt die zugeschnittene Datei, wird die vollständige dynamisch zugeschnitten
        path = ctx.output_dir / Path(datensaetze("ren")["B"]).name
        gdf = gpd.read_file(ctx.eingabe("B", path))
        gdf = clip_to_region(gdf, data_dir=str(PROCESSING_DIR / "data"), crs=f"EPSG:{DEFAULT_CRS}", region=ctx.clip)
        ctx.eingaben["B"]["zugeschnitten_auf"] = ctx.clip
    else:
        gdf = gpd.read_file(ctx.eingabe("B", path))
    if ctx.teilnetz in ABGABE_TEILNETZE:
        # Stücke einer Kante können verschiedene oder keine Bezirksnummer tragen: ein Stück gehört zur Abgabe seiner
        # Kantenrichtung in C, damit die Kante als Ganzes geprüft wird (50-m-Summen, beide Richtungen)
        c = ctx.datensatz("C")
        richtungen = set(zip(c["element_nr"], c["ri"]))
        gdf = gdf[[k in richtungen for k in zip(gdf["element_nr"], gdf["ri"])]].reset_index(drop=True)
    else:
        gdf = _nur_teilnetz(ctx, gdf)
    gdf["_key"] = stabile_schluessel(
        gdf, lambda g: g["element_nr"].astype(str) + " ri=" + g["ri"].astype(str) + " " + g["tilda_id"].astype(str))
    return gdf


def _lade_c(ctx):
    path = ctx.eingabe("C", ctx.output_dir / Path(datensaetze("ren", ctx.clip)["C"]).name)
    gdf = _nur_teilnetz(ctx, read_datensatz_c(path))
    gdf["_key"] = stabile_schluessel(
        gdf, lambda g: g["element_nr"].astype(str) + " ri=" + g["ri"].astype(str))
    return gdf


# Abgabestand der Knotenpunkt-Pipeline (knotenpunkte/README.md); --teilnetz rvn filtert über das Attribut radverkehrsnetz
KNOTENPUNKTE_PATH = REPO_DIR / "knotenpunkte" / "output" / "knotenpunkte_abgabe.gpkg"


def _lese_k(ctx):
    return gpd.read_file(ctx.eingabe("K", KNOTENPUNKTE_PATH))


def _lade_k(ctx):
    gdf = _nur_teilnetz(ctx, _lese_k(ctx))
    gdf["_key"] = stabile_schluessel(gdf, lambda g: g[KP_ID].fillna("ohne ID").astype(str))
    return gdf


def _lade_vk(ctx):
    gdf = vk.read_all(ctx.eingabe("VK", vk.OUTPUT_PATH))
    if ctx.teilnetz != "ren":
        # Die VK-Datei hat kein Attribut radverkehrsnetz und keine Bezirksnummer: Zuordnung über die
        # Knotenpunkt-ID in K. Gelöschte Knoten stehen nicht in K; die von 2025 (id_rvn_2025) sind per Definition
        # Radvorrangnetz, andere gelöschte lassen sich nicht zuordnen und fallen heraus.
        ids = set(_nur_teilnetz(ctx, _lese_k(ctx))[KP_ID])
        von_2025 = gdf["id_rvn_2025"].notna() if ctx.teilnetz == "rvn" else False
        gdf = gdf[gdf[vk.ID_COLUMN].isin(ids) | von_2025].reset_index(drop=True)
    gdf["_key"] = stabile_schluessel(gdf, lambda g: g[vk.ID_COLUMN].fillna("ohne Nummer").astype(str))
    return gdf


LADER = {"B": _lade_b, "C": _lade_c, "K": _lade_k, "VK": _lade_vk}


def git_stand():
    def git(*args):
        return subprocess.run(["git", "-C", str(REPO_DIR), *args], capture_output=True, text=True).stdout.strip()
    try:
        return {"commit": git("rev-parse", "--short", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
    except OSError:
        return {"commit": None, "dirty": None}
