"""
Netzklasse `radverkehrsnetz` (Attribut nach Leistungsbeschreibung): einzige Definition der Werte.

Bestimmt wird sie in ren-network/merge_networks.py, nur aus dem Datensatz Radverkehrsnetz
(Spalte ist_radvorrangnetz). Radschnellverbindungen und Hauptstraßennetz tragen keine Klasse,
eine Kante nur aus ihnen ist „Kein Radverkehrsnetz vorhanden“. Die Prozessierung reicht die
Klasse je Kante bis in Datensatz A, B und C durch, Knotenpunkte übernehmen sie von den Kanten.
"""

ATTRIBUT = "radverkehrsnetz"

RVN_VORRANG = "Radvorrangnetz"
RVN_ERGAENZUNG = "Radergänzungsnetz"
RVN_KEIN = "Kein Radverkehrsnetz vorhanden"

# Alle gültigen Werte, höchster Rang zuerst
WERTE = (RVN_VORRANG, RVN_ERGAENZUNG, RVN_KEIN)
# Rang für Konflikte (höher gewinnt); RVN_KEIN ist kein Rang, sondern das Fehlen einer Klasse
RVN_RANK = {RVN_VORRANG: 2, RVN_ERGAENZUNG: 1}


def best_rvn(values):
    """Höchste Klasse unter values (Vorrang > Ergänzung), None ohne Klasse."""
    ranked = [v for v in values if v in RVN_RANK]
    return max(ranked, key=RVN_RANK.get) if ranked else None


def ungueltig(series):
    """Maske der Werte, die leer sind oder keine der drei Klassen."""
    return ~series.isin(WERTE)


def pruefe(gdf, name):
    """Bricht ab, wenn die Spalte fehlt oder ein Wert leer bzw. ungültig ist."""
    if ATTRIBUT not in gdf.columns:
        raise ValueError(f"{name}: Spalte {ATTRIBUT} fehlt")
    bad = ungueltig(gdf[ATTRIBUT])
    if bad.any():
        beispiele = sorted(gdf.loc[bad, ATTRIBUT].astype(str).unique())[:5]
        raise ValueError(f"{name}: {bad.sum()} Zeilen mit leerem oder ungültigem {ATTRIBUT}, z. B. {beispiele}")
