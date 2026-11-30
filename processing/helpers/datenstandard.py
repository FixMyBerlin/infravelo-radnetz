"""
Datenstandardnummern (Leistungsbeschreibung, Attribut 13 „Datenstandardnr. Radverkehrsführung“ und
Attribut 18 „Datenstandardnr. Oberflächenmaterial“): einzige Definition der Zuordnung.

`fuehr_nr` und `ofm_nr` sind reine Ableitungen aus den finalen Werten von `fuehr` (bei Radweg zusätzlich
`verkehrsri`) und `ofm`, als Text, z. B. „301“ oder „131 & 140“. Werte ohne Nummer sind NULL. Datensatz B
leitet sie in start_bikelane_conversion.py ab, Datensatz C in start_aggregation.py neu aus den aggregierten
Werten (nicht aus B übernommen), damit die Nummer zum Wert der Kante passt. Das Schema tilda hat sie nicht.
"""

import pandas as pd

FUEHR_NR_SPALTE = "fuehr_nr"
OFM_NR_SPALTE = "ofm_nr"

# Quellspalten
FUEHR = "fuehr"
VERKEHRSRI = "verkehrsri"
OFM = "ofm"

RADWEG = "Radweg"
RADFAHRSTREIFEN = "Radfahrstreifen"
MISCHVERKEHR = "Mischverkehr mit motorisiertem Verkehr"

# Varianten von Radfahrstreifen in Datensatz B (aus den Konvertierungen), die start_aggregation.py
# (normalize_radfahrstreifen_types) vor der Aggregation zu „Radfahrstreifen“ vereinheitlicht
RADFAHRSTREIFEN_VARIANTEN = (
    "Radfahrstreifen (OSM:Schutzstreifen an Haltestelle)",
    "Radfahrstreifen (OSM:Kurzer Schutzstreifen)",
)
# normalize_mischverkehr_types erkennt Mischverkehr an diesem Namensteil (Groß-/Kleinschreibung egal);
# jede solche Führung bekommt die Nummer von Mischverkehr
MISCHVERKEHR_PRAEFIX = "mischverkehr"

# Zuordnung fuehr -> Nummer, Schreibweise normalisiert (siehe normalisiere): ASCII-Bindestrich, drei Punkte.
# Radweg fehlt hier, seine Nummer hängt von verkehrsri ab (RADWEG_NR).
FUEHR_NR = {
    "Radfahrstreifen": "200",
    "Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)": "200",
    "Geschützter Radfahrstreifen": "200",
    "Schutzstreifen": "103",
    "Fahrradstraße /-zone (Z 244)": "101",
    "Gemeinsamer Geh- und Radweg mit Z240": "401",
    'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)': "402",
    MISCHVERKEHR: "100",
    "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)": "500",
}
# Radweg nach verkehrsri; ohne verkehrsri keine Nummer
RADWEG_NR = {"Zweirichtungsverkehr": "302", "Einrichtungsverkehr": "301"}

OFM_NR = {
    "Asphalt": "110",
    "Beton (Platte etc.)": "120",
    "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)": "131 & 140",
    "Kopfsteinpflaster / Großstein": "132",
    "Ungebunden": "300",
}

# Typografische Bindestriche (U+2010 bis U+2013) kommen in Werten wie „Z1022‐10“ vor
_BINDESTRICHE = {ord(c): "-" for c in "‐‑‒–"}


def normalisiere(wert):
    """Wert für die Suche in FUEHR_NR/OFM_NR: Bindestriche zu „-“, „…“ zu „...“, None bei leer."""
    if wert is None or pd.isna(wert):
        return None
    return str(wert).translate(_BINDESTRICHE).replace("…", "...").strip()


def fuehr_nr(fuehr, verkehrsri=None):
    """Nummer der Radverkehrsführung, None ohne Nummer. verkehrsri zählt nur bei Radweg."""
    fuehr = normalisiere(fuehr)
    if fuehr is None:
        return None
    if fuehr in RADFAHRSTREIFEN_VARIANTEN:
        fuehr = RADFAHRSTREIFEN
    elif MISCHVERKEHR_PRAEFIX in fuehr.lower():
        fuehr = MISCHVERKEHR
    if fuehr == RADWEG:
        return RADWEG_NR.get(normalisiere(verkehrsri))
    return FUEHR_NR.get(fuehr)


def ofm_nr(ofm):
    """Nummer des Oberflächenmaterials, None ohne Nummer („Sonstige“, „NICHT-GEFUNDEN“, „[TODO] Fehlt“, NULL)."""
    return OFM_NR.get(normalisiere(ofm))


def erwartet(gdf):
    """Erwartete Nummern aus den Werten von gdf: (fuehr_nr, ofm_nr) als Series mit dem Index von gdf.

    Fehlt eine Quellspalte, ist ihr Wert überall NULL.
    """
    leer = pd.Series([None] * len(gdf), index=gdf.index, dtype=object)
    fuehr = gdf[FUEHR] if FUEHR in gdf else leer
    ri = gdf[VERKEHRSRI] if VERKEHRSRI in gdf else leer
    ofm = gdf[OFM] if OFM in gdf else leer
    # Wenige verschiedene Werte, daher je Wert statt je Zeile nachschlagen
    paare = pd.DataFrame({"f": fuehr.astype(object), "r": ri.astype(object)})
    f_nr = paare.groupby(["f", "r"], dropna=False, sort=False).ngroup()
    tabelle = paare.assign(g=f_nr).drop_duplicates("g")
    nr_je_gruppe = {g: fuehr_nr(f, r) for g, f, r in zip(tabelle["g"], tabelle["f"], tabelle["r"])}
    fuehr_ergebnis = f_nr.map(nr_je_gruppe).astype(object)
    o = ofm.astype(object)
    ofm_ergebnis = o.map({w: ofm_nr(w) for w in o.unique()}).astype(object)
    return fuehr_ergebnis, ofm_ergebnis


def ergaenze(gdf):
    """Setzt `fuehr_nr` und `ofm_nr` aus den aktuellen Werten (überschreibt vorhandene), ändert gdf und gibt es zurück."""
    gdf[FUEHR_NR_SPALTE], gdf[OFM_NR_SPALTE] = erwartet(gdf)
    for spalte in (FUEHR_NR_SPALTE, OFM_NR_SPALTE):
        gdf[spalte] = gdf[spalte].astype(object).where(gdf[spalte].notna(), None)
    return gdf


def abweichend(gdf):
    """Maske der Zeilen, deren `fuehr_nr` oder `ofm_nr` nicht zur Zuordnung passt (NULL passt zu NULL).

    Fehlt eine der Nummernspalten, gilt sie als überall NULL.
    """
    fuehr_erwartet, ofm_erwartet = erwartet(gdf)
    maske = pd.Series(False, index=gdf.index)
    for spalte, soll in ((FUEHR_NR_SPALTE, fuehr_erwartet), (OFM_NR_SPALTE, ofm_erwartet)):
        ist = gdf[spalte] if spalte in gdf else pd.Series([None] * len(gdf), index=gdf.index, dtype=object)
        maske |= ist.astype(object).fillna("").ne(soll.astype(object).fillna(""))
    return maske
