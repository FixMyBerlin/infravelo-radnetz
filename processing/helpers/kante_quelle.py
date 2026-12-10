"""
Netzattribut `kante_quelle`: where the line of a network edge comes from. Only definition of its values.

Not part of the Leistungsbeschreibung. It separates the edges of the Senate's networks from the ones added to the
REN+ for the long-distance cycle routes, above all the edges drawn in the app Netzanpassungen, so that TILDA can
filter them. It is the column `quelle` of the network (ren-network/README.md, step 3
netzanpassungen/apply_app_result.py) with a German label:

- „Senatsnetz“: `radnetz`, an edge of Radverkehrsnetz, Hauptstraßennetz or Radschnellverbindungen (merge_networks.py)
- „Detailnetz für Radfernweg (automatisch)“: `detailnetz_radfernweg`, a Detailnetz edge taken in for a route in step 2
- „Detailnetz für Radfernweg (von Hand)“: `detailnetz_manuell`, a Detailnetz edge taken in by an assignment in the app
- „Neu gezeichnet“: `neu_gezeichnet`, an edge drawn in the app (no line of the Senate below it)

scripts/prepare_ren_netz.py derives the column from `quelle` (bestimme); a network without `quelle` (the
raw network of step 1) consists of Senate edges only. The processing passes the value per edge through to datasets B and C like
the other Netzattribute (helpers/netzattribut.py). Each edge has one source, so C has no `kante_quelle_anteile`.
"""

import pandas as pd

from helpers.netzattribut import Netzattribut

ATTRIBUT = "kante_quelle"
# Column of the network the value comes from
NETZ_SPALTE = "quelle"

SENATSNETZ = "Senatsnetz"
DETAILNETZ_AUTOMATISCH = "Detailnetz für Radfernweg (automatisch)"
DETAILNETZ_VON_HAND = "Detailnetz für Radfernweg (von Hand)"
NEU_GEZEICHNET = "Neu gezeichnet"

# Value of `quelle` in the network -> value in B and C
AUS_NETZ = {
    "radnetz": SENATSNETZ,
    "detailnetz_radfernweg": DETAILNETZ_AUTOMATISCH,
    "detailnetz_manuell": DETAILNETZ_VON_HAND,
    "neu_gezeichnet": NEU_GEZEICHNET,
}
WERTE = tuple(AUS_NETZ.values())

NETZATTRIBUT = Netzattribut(ATTRIBUT, WERTE, anteile=False)


def bestimme(netz):
    """kante_quelle per edge of the network (GeoDataFrame) from its column `quelle`. Without the column every edge
    is a Senate edge. An empty or unknown `quelle` stays as it is, so that the network contract
    (helpers/netz_vertrag.py) stops on it."""
    if NETZ_SPALTE not in netz.columns:
        return pd.Series(SENATSNETZ, index=netz.index)
    quelle = netz[NETZ_SPALTE]
    return quelle.map(AUS_NETZ).where(quelle.isin(AUS_NETZ.keys()), quelle)
