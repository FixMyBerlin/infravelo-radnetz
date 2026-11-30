"""
Netzklasse `radverkehrsnetz` (Attribut nach Leistungsbeschreibung): einzige Definition der Werte.

Bestimmt wird sie in ren-network/merge_networks.py, nur aus dem Datensatz Radverkehrsnetz
(Spalte ist_radvorrangnetz). Radschnellverbindungen und Hauptstraßennetz tragen keine Klasse,
eine Kante nur aus ihnen ist „Kein Radverkehrsnetz vorhanden“. Die Prozessierung reicht die
Klasse je Kante bis in Datensatz A, B und C durch (Netzattribut, helpers/netzattribut.py),
Knotenpunkte übernehmen sie von den Kanten.
"""

from helpers.netzattribut import Netzattribut

ATTRIBUT = "radverkehrsnetz"

RVN_VORRANG = "Radvorrangnetz"
RVN_ERGAENZUNG = "Radergänzungsnetz"
RVN_KEIN = "Kein Radverkehrsnetz vorhanden"

# Alle gültigen Werte, höchster Rang zuerst
WERTE = (RVN_VORRANG, RVN_ERGAENZUNG, RVN_KEIN)
# Rang für Konflikte (höher gewinnt); RVN_KEIN ist kein Rang, sondern das Fehlen einer Klasse
RVN_RANK = {RVN_VORRANG: 2, RVN_ERGAENZUNG: 1}

# Das RVN 2025 hat die Spalte nicht, es besteht nur aus Radvorrangnetz
NETZATTRIBUT = Netzattribut(ATTRIBUT, WERTE, ohne_spalte=RVN_VORRANG)

ungueltig = NETZATTRIBUT.ungueltig
pruefe = NETZATTRIBUT.pruefe


def best_rvn(values):
    """Höchste Klasse unter values (Vorrang > Ergänzung), None ohne Klasse."""
    ranked = [v for v in values if v in RVN_RANK]
    return max(ranked, key=RVN_RANK.get) if ranked else None
