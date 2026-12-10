"""
Netzvertrag: Schema und Prüfung des Zielnetzes für das Map-Matching (output/ren/ren_netz_details_combined.fgb).

Geschrieben wird das Netz von scripts/prepare_ren_netz.py (REN+), das die Prüfung vor dem Schreiben aufruft.
Gelesen wird es vom Rust-Matching (map-matching/src/network/mod.rs, NETWORK_FIELDS und NETZATTRIBUTE) und über die
Referenztabellen in graph-interface/sql/01_reference.sql. Ändert sich eine Spalte, müssen SPALTEN, Rust und SQL
zusammen angepasst werden.

Der Vertrag: genau die Spalten in SPALTEN (plus Geometrie), eine eindeutige element_nr je Kante, Linien in
EPSG:25833, gültige Werte für verkehrsrichtung und alle Netzattribute (helpers/netzattribut.py).
"""

from helpers import netzattribut

CRS_EPSG = 25833
# B = beide Richtungen, R = nur in Digitalisierungsrichtung, G = nur gegen sie (dann ist die Geometrie gedreht);
# leer = beide Richtungen
VERKEHRSRICHTUNGEN = ("B", "R", "G")
GEOMETRIETYPEN = ("LineString", "MultiLineString")
SPALTEN = ["element_nr", "strassenname", "strassenklasse", "verkehrsrichtung",
           "beginnt_bei_vp", "endet_bei_vp", *netzattribut.namen()]


def pruefe_datei(pfad):
    """Liest das Netz unter pfad und prüft es gegen den Vertrag. Für ein Netz, das vor einer Änderung des
    Vertrags geschrieben wurde (z. B. ohne ein neues Netzattribut): dann zuerst ./process_radnetz.sh."""
    import geopandas as gpd

    try:
        pruefe(gpd.read_file(pfad), str(pfad))
    except ValueError as e:
        raise SystemExit(f"❌ {e}. Zuerst ./process_radnetz.sh ausführen.")


def _leer(series):
    """Maske der leeren Werte: None, NaN, "" und nur Leerzeichen."""
    return series.isna() | series.astype(str).str.strip().eq("")


def _beispiele(werte, n=5):
    return sorted({str(w) for w in werte})[:n]


def pruefe(gdf, name):
    """Prüft gdf gegen den Vertrag, sammelt alle Verstöße und wirft am Ende einen ValueError (je Verstoß
    Anzahl und bis zu fünf Beispiele)."""
    fehler = []
    spalten = [c for c in gdf.columns if c != gdf.geometry.name]

    # 1. Spalten
    fehlend = [c for c in SPALTEN if c not in spalten]
    zusaetzlich = [c for c in spalten if c not in SPALTEN]
    if fehlend:
        fehler.append(f"{len(fehlend)} fehlende Spalten: {fehlend[:5]}")
    if zusaetzlich:
        fehler.append(f"{len(zusaetzlich)} zusätzliche Spalten: {zusaetzlich[:5]}")

    # 2. element_nr
    if "element_nr" in spalten:
        nr = gdf["element_nr"]
        leer = _leer(nr)
        if leer.any():
            fehler.append(f"{int(leer.sum())} Zeilen mit leerer element_nr")
        unbekannt = nr.astype(str).str.contains("UNKNOWN", regex=False) & ~leer
        if unbekannt.any():
            fehler.append(f"{int(unbekannt.sum())} Zeilen mit UNKNOWN in element_nr, z. B. {_beispiele(nr[unbekannt])}")
        doppelt = nr[~leer & nr.duplicated(keep=False)]
        if len(doppelt):
            fehler.append(f"{len(doppelt)} Zeilen mit doppelter element_nr ({doppelt.nunique()} Nummern), "
                          f"z. B. {_beispiele(doppelt)}")

    # 3. Anschlüsse
    for spalte in ("beginnt_bei_vp", "endet_bei_vp"):
        if spalte in spalten:
            leer = _leer(gdf[spalte])
            if leer.any():
                fehler.append(f"{int(leer.sum())} Zeilen mit leerem {spalte}")

    # 4. verkehrsrichtung
    if "verkehrsrichtung" in spalten:
        vr = gdf["verkehrsrichtung"]
        ungueltig = ~_leer(vr) & ~vr.isin(VERKEHRSRICHTUNGEN)
        if ungueltig.any():
            fehler.append(f"{int(ungueltig.sum())} Zeilen mit ungültiger verkehrsrichtung, z. B. "
                          f"{_beispiele(vr[ungueltig])} (erlaubt: {list(VERKEHRSRICHTUNGEN)} oder leer)")

    # 5. Netzattribute
    for attr in netzattribut.alle():
        try:
            attr.pruefe(gdf, name)
        except ValueError as e:
            fehler.append(str(e).removeprefix(f"{name}: "))

    # 6. Geometrie
    geom = gdf.geometry
    leer = geom.isna() | geom.is_empty.fillna(True)
    if leer.any():
        fehler.append(f"{int(leer.sum())} Zeilen ohne Geometrie (None oder leer)")
    typ = geom.geom_type
    falsch = ~leer & ~typ.isin(GEOMETRIETYPEN)
    if falsch.any():
        fehler.append(f"{int(falsch.sum())} Zeilen mit falschem Geometrietyp, z. B. {_beispiele(typ[falsch])} "
                      f"(erlaubt: {list(GEOMETRIETYPEN)})")

    # 7. CRS
    if gdf.crs is None:
        fehler.append(f"kein CRS gesetzt (erwartet EPSG:{CRS_EPSG})")
    elif gdf.crs.to_epsg() != CRS_EPSG:
        fehler.append(f"CRS ist {gdf.crs.to_epsg() or gdf.crs.name}, erwartet EPSG:{CRS_EPSG}")

    if fehler:
        raise ValueError(f"{name}: verletzt den Netzvertrag (helpers/netz_vertrag.py): " + "; ".join(fehler))
