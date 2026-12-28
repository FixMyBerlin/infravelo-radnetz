#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
prepare_ren_netz.py
--------------------------------------------------------------------
Bereitet das REN+ für das Map-Matching vor, in einem Schritt direkt aus der REN+-Quelle:
- Geometrie und element_nr bleiben, wie sie in der Quelle stehen (inkl. der Lagekorrekturen aus der App
  Netzanpassungen); keine Neuvergabe der element_nr, keine Anreicherung mit dem Detailnetz.
- Kanten mit verkehrsrichtung = G werden gedreht, damit ri = 0 die Fahrtrichtung ist (Wert G bleibt).
- Die Kanten werden hier nicht an virtuellen Knotenpunkten geteilt. Das macht nur
  netzanpassungen/apply_app_result.py. Hier wird geprüft, ob jeder aktive virtuelle Knoten an einem
  Kantenende liegt; sonst bricht das Skript ab (--virtuelle-knoten warnung: nur warnen, zum Testen).
- Das Ergebnis wird gegen den Netzvertrag geprüft (helpers/netz_vertrag.py).

Mit --quelle wählt man das Eingangsnetz: die korrigierte Fassung (ren_netz_korrigiert.gpkg, Standard, wenn die
Datei existiert) oder das Original. Im korrigierten Netz entfallen die Kanten mit ausgeschlossen = ja.

INPUT:
- ../ren-network/output/ren_netz_korrigiert.gpkg bzw. ren_netz.gpkg (Layer ren_netz, siehe --quelle)
- virtuelle Knotenpunkte über read_active() aus data/virtuelle_knotenpunkte.py
- ../netzstaende/kanten.csv (Verlauf der Kanten je Netzstand): daraus netz_aenderung, siehe helpers/netz_aenderung.py;
  fehlt die Datei, ist netz_aenderung überall „Unverändert“

OUTPUT (Pfad in helpers/netz.py):
- output/ren/ren_netz_details_combined.fgb

Aufruf: ../.venv/bin/python scripts/prepare_ren_netz.py [--quelle auto|korrigiert|original]
        [--virtuelle-knoten fehler|warnung]   (meist über ./process_radnetz.sh)
"""

import argparse
import logging
import os
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import LineString, MultiLineString

sys.path.append(str(Path(__file__).parent.parent))
sys.path.append(str(Path(__file__).resolve().parents[2] / "data"))
from helpers import kante_quelle, knoten_ids, netz_aenderung, netz_vertrag, netzattribut  # noqa: E402
from helpers.netz import MATCHING_NETZ, QUELLE_LAYER, add_quelle_argument, waehle_quelle  # noqa: E402
import virtuelle_knotenpunkte as vk  # noqa: E402

# Ein Knoten gilt als auf einer Kante, wenn er höchstens so weit von ihr entfernt ist
# (wie NODE_ON_EDGE_TOLERANCE_M in netzanpassungen/apply_app_result.py)
ABSTAND_KANTE_M = 1.0
# Liegt er näher als das am Ende eines Kantenteils, zählt er als dort endend
ABSTAND_ENDE_M = 1.0
CRS = netz_vertrag.CRS_EPSG
MODI = ("fehler", "warnung")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def kehre_um(geom):
    """Kehrt die Digitalisierungsrichtung um. MultiLineString: Reihenfolge der Teile und jeder Teil."""
    if isinstance(geom, LineString):
        return LineString(list(geom.coords)[::-1])
    if isinstance(geom, MultiLineString):
        return MultiLineString([kehre_um(teil) for teil in list(geom.geoms)[::-1]])
    raise ValueError(f"Nur LineString oder MultiLineString lassen sich umkehren, nicht {getattr(geom, 'geom_type', type(geom).__name__)}")


def drehe_gegenrichtung(gdf):
    """Kopie von gdf, in der die Geometrie aller Kanten mit verkehrsrichtung == 'G' gedreht ist (ri = 0 ist
    dann die Fahrtrichtung). Der Wert G bleibt; beginnt_bei_vp und endet_bei_vp bleiben unverändert."""
    gdf = gdf.copy()
    maske = gdf["verkehrsrichtung"] == "G"
    gdf.loc[maske, gdf.geometry.name] = gdf.loc[maske].geometry.apply(kehre_um)
    logging.info(f"{int(maske.sum())} Kanten mit verkehrsrichtung G gedreht")
    return gdf


def pruefe_virtuelle_knoten(netz, knoten, modus="fehler", pfad="Eingangsnetz"):
    """Prüft, dass kein aktiver Knoten mitten auf einer Kante liegt, die dort nicht endet.

    Verstoß: Knoten mit Abstand <= ABSTAND_KANTE_M zur Kante, dessen ID keiner der Knoten der Kante ist (von_knoten,
    bis_knoten und die tatsächlichen Enden knoten_anfang, knoten_ende) und dessen Projektion auf den nächsten Kantenteil mehr als ABSTAND_ENDE_M von beiden Enden des Teils
    entfernt liegt. Knoten, die an keiner Kante liegen, werden nur als Warnung gemeldet.

    Rückgabe: DataFrame Knotenpunkt-ID, element_nr, abstand_m, station_m (station_m auf dem nächsten Teil).
    modus "fehler": bei Verstößen SystemExit, "warnung": nur logging.warning. pfad nennt die Quelle in der Meldung.
    """
    if modus not in MODI:
        raise ValueError(f"modus muss {MODI} sein, nicht {modus!r}")
    kanten = netz.geometry.values
    baum = shapely.STRtree(kanten)
    punkte = knoten.geometry.values
    ids = knoten[vk.ID_COLUMN].astype(str).tolist()
    pkt_idx, kanten_idx = baum.query(punkte, predicate="dwithin", distance=ABSTAND_KANTE_M)

    zeilen = []
    for i, k in zip(pkt_idx, kanten_idx):
        zeile = netz.iloc[k]
        if ids[i] in {str(zeile.get(spalte)) for spalte in ("von_knoten", "bis_knoten", "knoten_anfang", "knoten_ende")}:
            continue
        geom = kanten[k]
        teile = list(geom.geoms) if isinstance(geom, MultiLineString) else [geom]
        teil = min(teile, key=lambda t: t.distance(punkte[i]))
        station = teil.project(punkte[i])
        if station > ABSTAND_ENDE_M and teil.length - station > ABSTAND_ENDE_M:
            zeilen.append({vk.ID_COLUMN: ids[i], "element_nr": zeile["element_nr"],
                           "abstand_m": round(geom.distance(punkte[i]), 2), "station_m": round(station, 2)})
    verstoesse = pd.DataFrame(zeilen, columns=[vk.ID_COLUMN, "element_nr", "abstand_m", "station_m"])

    fern = sorted(set(ids) - {ids[i] for i in pkt_idx})
    if fern:
        logging.warning(f"{len(fern)} aktive virtuelle Knoten liegen an keiner Kante (Abstand > {ABSTAND_KANTE_M} m): "
                        f"{', '.join(fern[:20])}{' …' if len(fern) > 20 else ''}")

    if not verstoesse.empty:
        liste = ", ".join(f"{knoten_id} auf {element_nr} (bei {f'{station:.2f}'.replace('.', ',')} m)"
                          for knoten_id, element_nr, station in
                          zip(verstoesse[vk.ID_COLUMN], verstoesse["element_nr"], verstoesse["station_m"]))
        meldung = (f"❌ Das REN+ ({pfad}) passt nicht zu den aktiven virtuellen Knoten "
                   f"(netzanpassungen/output/virtuelle_knoten.gpkg): {len(verstoesse)} Knoten liegen mitten auf einer "
                   f"Kante, die dort nicht endet: {liste}. "
                   f"Zuerst python netzanpassungen/apply_app_result.py ausführen (teilt die Kanten an den virtuellen "
                   f"Knoten), dann ./process_radnetz.sh erneut. "
                   f"Nur zum Testen: ./process_radnetz.sh --knoten-warnung")
        if modus == "fehler":
            raise SystemExit(meldung)
        logging.warning(meldung.removeprefix("❌ "))
    return verstoesse


def vorbereiten(quelle, knoten, korrigiert, modus="fehler", pfad="Eingangsnetz"):
    """REN+-Quelle -> Netz nach Vertrag (rein, ohne Dateizugriff)."""
    gdf = quelle
    if korrigiert and "ausgeschlossen" in gdf.columns:
        ausgeschlossen = gdf["ausgeschlossen"] == "ja"
        logging.info(f"{int(ausgeschlossen.sum())} ausgeschlossene Kanten entfernt")
        gdf = gdf[~ausgeschlossen]
    gdf = gdf.copy()

    pruefe_virtuelle_knoten(gdf, knoten, modus, pfad)
    gdf = drehe_gegenrichtung(gdf)

    gdf["beginnt_bei_vp"], gdf["endet_bei_vp"] = knoten_ids.tatsaechliche_endknoten(gdf)
    gdf[kante_quelle.ATTRIBUT] = kante_quelle.bestimme(gdf)
    gdf[netz_aenderung.ATTRIBUT] = netz_aenderung.bestimme(gdf)
    for attr in netzattribut.alle():
        gdf[attr.name] = attr.fuelle_leer(gdf[attr.name])

    gdf = gdf[netz_vertrag.SPALTEN + [gdf.geometry.name]].reset_index(drop=True)
    netz_vertrag.pruefe(gdf, "REN+-Netz")
    return gdf


def schreibe_netz(netz, ziel):
    """Schreibt erst in <stem>.tmp.fgb und ersetzt dann das Ziel. Der Layer heißt wie der Stamm des Ziels."""
    Path(ziel).parent.mkdir(parents=True, exist_ok=True)
    tmp = str(ziel).replace(".fgb", ".tmp.fgb")
    try:
        netz.to_file(tmp, driver="FlatGeobuf", layer=Path(ziel).stem)
        os.replace(tmp, ziel)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def main(quelle_wahl="auto", modus="fehler"):
    pfad, korrigiert = waehle_quelle(quelle_wahl)
    ziel = MATCHING_NETZ
    logging.info(f"Lese {pfad}")
    quelle = gpd.read_file(pfad, layer=QUELLE_LAYER)
    if quelle.crs is None or quelle.crs.to_epsg() != CRS:
        quelle = quelle.to_crs(CRS)
    knoten = vk.read_active().to_crs(CRS)

    netz = vorbereiten(quelle, knoten, korrigiert, modus, pfad)

    schreibe_netz(netz, ziel)

    ausgeschlossen = len(quelle) - len(netz)
    logging.info(f"Kanten Quelle: {len(quelle)}, ausgeschlossen: {ausgeschlossen}, Ausgabe: {len(netz)} ({ziel})")
    logging.info(f"Gedrehte G-Kanten: {int((netz['verkehrsrichtung'] == 'G').sum())}")
    logging.info("Verteilung verkehrsrichtung: " +
                 str(netz["verkehrsrichtung"].fillna("leer").value_counts().to_dict()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="REN+ für das Map-Matching vorbereiten (Netzvertrag prüfen)")
    add_quelle_argument(parser)
    parser.add_argument("--virtuelle-knoten", choices=MODI, default="fehler",
                        help="Knoten mitten auf einer Kante: fehler (Abbruch, Standard) oder warnung (nur zum Testen)")
    args = parser.parse_args()
    main(args.quelle, args.virtuelle_knoten)
