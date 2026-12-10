"""
Netzattribut `netz_aenderung`: what a release of the Senate network changed for a network edge. Only definition of
its values.

Not part of the Leistungsbeschreibung. It lets TILDA highlight the edges that are new or changed their class with the
release the pipeline computes with (`RADVERKEHRSNETZ_STAND` in data/download_inputs.py, standard_stand()), with a German label:

- „Neu im Radverkehrsnetz“: `neu`, the edge is new in the Senate network with this release
- „Netzklasse geändert“: `umgestuft`, its Radverkehrsnetz class changed (Vorrangnetz <-> Ergänzungsnetz, or into or
  out of the Radverkehrsnetz)
- „Unverändert“: everything else, also an edge the history does not know and a run without the history file

The source is the history file netzstaende/kanten.csv, one row per REN+ edge (`element_nr`) and release. Columns used:
`element_nr`, `im_netz_bis` (empty: the edge is active), `aenderung` (`neu`, `umgestuft` or empty) and
`aenderung_seit` (the release date the `aenderung` belongs to). An `aenderung` counts only when its `aenderung_seit`
is the release in use, so an older change shows as „Unverändert“ once the pipeline moves to a newer release.

This is a fact of its own, next to `kante_quelle` (where the line comes from) and `radverkehrsnetz` (the current class).

scripts/prepare_ren_netz.py derives the column from the history (bestimme); the processing passes the value per edge
through to datasets B and C like the other Netzattribute (helpers/netzattribut.py). Each edge has one value, so C has
no `netz_aenderung_anteile`. All values are valid even when no edge has them (while the release in use has no new
edges, no edge is „Neu im Radverkehrsnetz“): the value list only says what is allowed.
"""

import logging
import sys
from pathlib import Path

import pandas as pd

from helpers.netzattribut import Netzattribut

ATTRIBUT = "netz_aenderung"
# History of the edges per release
KANTEN_CSV = Path(__file__).resolve().parents[2] / "netzstaende" / "kanten.csv"
SPALTEN = ("element_nr", "im_netz_bis", "aenderung", "aenderung_seit")

NEU = "Neu im Radverkehrsnetz"
KLASSE_GEAENDERT = "Netzklasse geändert"
UNVERAENDERT = "Unverändert"

# Value of `aenderung` in the history -> value in B and C
AUS_AENDERUNG = {
    "neu": NEU,
    "umgestuft": KLASSE_GEAENDERT,
}
WERTE = (NEU, KLASSE_GEAENDERT, UNVERAENDERT)

NETZATTRIBUT = Netzattribut(ATTRIBUT, WERTE, anteile=False)

_gewarnt = set()


def standard_stand():
    """The release the pipeline computes with (RADVERKEHRSNETZ_STAND). Imported here and not at the top: importing
    data/download_inputs.py sets up the root logger, and this module is loaded by every program that imports
    helpers/netzattribut.py."""
    sys.path.append(str(Path(__file__).resolve().parents[2] / "data"))
    from download_inputs import RADVERKEHRSNETZ_STAND
    return RADVERKEHRSNETZ_STAND


def _lese_aktive_zeilen(pfad):
    """Active rows (empty `im_netz_bis`) of the history as DataFrame, or None without the file. A file without the
    needed columns stops the run."""
    pfad = Path(pfad)
    if not pfad.exists():
        if pfad not in _gewarnt:
            _gewarnt.add(pfad)
            logging.warning(f"{pfad} fehlt: {ATTRIBUT} ist für alle Kanten „{UNVERAENDERT}“")
        return None
    kanten = pd.read_csv(pfad, dtype=str, keep_default_na=False)
    fehlend = [s for s in SPALTEN if s not in kanten.columns]
    if fehlend:
        raise ValueError(f"{pfad}: Spalten fehlen: {', '.join(fehlend)}")
    return kanten[kanten["im_netz_bis"].str.strip() == ""]


def bestimme(netz, pfad=None, stand=None):
    """netz_aenderung per edge of the network (GeoDataFrame with `element_nr`) from the history file `pfad`: the label
    of `aenderung` of the active row when its `aenderung_seit` is `stand`, else „Unverändert“. An edge not in the
    file, or no file at all (one warning): „Unverändert“. An `aenderung` the labels do not know stays as it is, so
    that the network contract (helpers/netz_vertrag.py) stops on it. `pfad` and `stand` default to KANTEN_CSV and
    standard_stand(); tests pass their own."""
    pfad = KANTEN_CSV if pfad is None else pfad
    stand = standard_stand() if stand is None else stand
    ergebnis = pd.Series(UNVERAENDERT, index=netz.index, dtype=object)
    aktiv = _lese_aktive_zeilen(pfad)
    if aktiv is None:
        return ergebnis
    aktuell = aktiv[(aktiv["aenderung_seit"].str.strip() == stand) & (aktiv["aenderung"].str.strip() != "")]
    # An edge has one active row; should there be several, the last one counts
    aenderung = aktuell.drop_duplicates("element_nr", keep="last").set_index("element_nr")["aenderung"].str.strip()
    wert = netz["element_nr"].map(aenderung)
    hat = wert.notna()
    ergebnis[hat] = wert[hat].map(lambda a: AUS_AENDERUNG.get(a, a))
    return ergebnis
