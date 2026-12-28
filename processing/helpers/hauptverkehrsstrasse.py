"""
Netzattribut `hauptverkehrsstrasse` (Leistungsbeschreibung Nr. 11 „Hauptverkehrsstraße“: Straßenstufen I bis III
des übergeordneten Straßennetzes, ja/nein): einzige Definition der Werte und der Regel.

Bestimmt wird es in ren-network/merge_networks.py aus data/netzquellen/hauptstrassennetz.gpkg: „ja“, wenn die
Kante (auch) aus dem Hauptstraßennetz stammt und dort Straßenklasse I bis III hat. Eine Korrektur der App
Netzanpassungen ersetzt den Wert je Kante (netzanpassungen/apply_app_result.py). Die Prozessierung reicht den
Wert je Kante wie die Netzklasse bis in Datensatz B und C durch (helpers/netzattribut.py). Das RVN 2025 hat die
Spalte nicht, dort bleibt sie leer.
"""

from helpers.netzattribut import Netzattribut

ATTRIBUT = "hauptverkehrsstrasse"

HVS_JA = "ja"
HVS_NEIN = "nein"
WERTE = (HVS_JA, HVS_NEIN)

# Quelle und Straßenstufen I bis III des Hauptstraßennetzes
NETZQUELLE = "hauptstrassennetz"
KLASSEN = {"I", "II", "III"}

NETZATTRIBUT = Netzattribut(ATTRIBUT, WERTE)


def bestimme(netz_quellen, strassenklasse):
    """ja/nein je Kante: aus dem Hauptstraßennetz (netz_quellen enthält es) und Straßenklasse I bis III.
    netz_quellen: Series mit ;-getrennten Quellen, strassenklasse: Series."""
    aus_hsn = netz_quellen.fillna("").str.split(";").apply(lambda quellen: NETZQUELLE in quellen)
    return (aus_hsn & strassenklasse.isin(KLASSEN)).map({True: HVS_JA, False: HVS_NEIN})
