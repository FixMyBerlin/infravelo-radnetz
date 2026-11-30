"""
Netzattribut `routen_fernradweg` (Leistungsbeschreibung Nr. 10 „Routen Fernradweg“): einzige Definition der Werte.

Zugeordnet wird es im REN+ aus data/netzquellen/touristisches_radnetz.gpkg (Spalte name): automatisch in Schritt 2
(netzanpassungen/match_cycle_routes.py), von Hand in der App Netzanpassungen (Schritt 3, apply_app_result.py).
Eine Kante kann zu mehreren Routen gehören, dann stehen sie sortiert mit „; “ getrennt in der Spalte
(match_cycle_routes.routes_text). Kanten ohne Route sind im Netz leer und bekommen ab der Prozessierung
„Kein Radfernweg vorhanden“. Die Prozessierung reicht den Wert je Kante bis in Datensatz B und C durch
(helpers/netzattribut.py). Das RVN 2025 hat die Spalte nicht, dort bleibt sie leer.

Die Namen sind die der Quelle. Abweichend von der Leistungsbeschreibung (mit infraVelo abzustimmen):
- „Berlin-Leipzig“: in der Leistungsbeschreibung „Berlin-Leizpig“ (Tippfehler)
- „Berlin-Kopenhagen“: in der Leistungsbeschreibung „D11 Berlin-Copenhagen“
- „Europaradweg R1“: in der Leistungsbeschreibung vermutlich „D3 Hauptstadtroute“
- „DahmeRadweg“: nicht in der Leistungsbeschreibung, in der Quelle enthalten
"""

from helpers.netzattribut import Netzattribut

ATTRIBUT = "routen_fernradweg"

ROUTEN = (
    "Berlin-Usedom",
    "Berlin-Leipzig",
    "Berlin-Dresden",
    "Berlin-Kopenhagen",
    "Europaradweg R1",
    "Havelradweg",
    "Spreeradweg",
    "DahmeRadweg",
)
KEIN_RADFERNWEG = "Kein Radfernweg vorhanden"
WERTE = ROUTEN + (KEIN_RADFERNWEG,)

# Mehrere Routen je Kante, wie in netzanpassungen/match_cycle_routes.py (routes_text)
TRENNZEICHEN = "; "

NETZATTRIBUT = Netzattribut(ATTRIBUT, WERTE, leer_wert=KEIN_RADFERNWEG, trennzeichen=TRENNZEICHEN)
