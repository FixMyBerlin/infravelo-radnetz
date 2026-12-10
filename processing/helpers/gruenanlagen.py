"""
Flag of Datensatz B and C: does a network piece run through a public green space (Grünanlage)?

Most public green spaces in Berlin are protected by the Grünanlagengesetz; they should hold no cycling
infrastructure, only "Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)". This module only marks the pieces;
it changes no `fuehr` rule and runs no check.

The areas come from gruenanlagen/build_gruenanlagen.py (Grünanlagenbestand Berlin of the Geoportal, see
gruenanlagen/README.md). A piece counts as "in a Grünanlage" when at least SCHWELLE of its length lies inside the
areas shrunk by RAND_M; where areas overlap, that length counts once. Areas are parcels: streets through and along a park are parcels of their own, so their
edges stay outside; the shrinking keeps an edge that runs exactly on a parcel boundary outside as well.

Column in_gruenanlage (B per piece, C per element_nr and ri, computed on the geometry of each row): empty when
less than SCHWELLE of the row lies in Grünanlagen, else the areas as "NAME (ID) (WIDMUNG)", sorted by length inside
and joined with "; ", e.g. "Hans-Baluschek-Park - Grünzug (17929) (gewidmet)". ID is the Geoportal key
(kennzeich), WIDMUNG the dedication status under the GrünanlG. One column, so TILDA can filter on "any value" and
still show which area it is.
"""

from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

# Relative to processing/
FLAECHEN = "../gruenanlagen/output/gruenanlagen.gpkg"
FLAECHEN_LAYER = "gruenanlagen"

IN_GRUENANLAGE = "in_gruenanlage"
# Text for a blank widmung in the Geoportal
WIDMUNG_LEER = "Widmung ohne Angabe"

# Share of a row's length inside the areas from which it counts as in a Grünanlage
SCHWELLE = 0.5
# The areas are shrunk by this many metres before measuring (edges on the boundary count as outside)
RAND_M = 0.5
# Areas with less than this length of a row (metres) are not named, except the longest area of a flagged row
MIN_LAENGE_M = 1.0
TRENNER = "; "


def lies_flaechen(pfad=FLAECHEN):
    """Areas from gruenanlagen/build_gruenanlagen.py with columns name, id and widmung, in EPSG:25833."""
    if not Path(pfad).exists():
        raise SystemExit(f"{pfad} fehlt. Aus dem Drive laden (im Projekt-Root): .venv/bin/python data/download_inputs.py "
                         "(oder neu erzeugen: gruenanlagen/build_gruenanlagen.py, siehe gruenanlagen/README.md)")
    flaechen = gpd.read_file(pfad, layer=FLAECHEN_LAYER)
    return flaechen[["name", "id", "widmung", "geometry"]].to_crs(25833)


def bezeichnung(name, kennzeichen, widmung):
    """ "NAME (ID) (WIDMUNG)" of one area."""
    widmung = widmung if isinstance(widmung, str) and widmung.strip() else WIDMUNG_LEER
    return f"{name} ({kennzeichen}) ({widmung})"


def markiere(gdf, flaechen, schwelle=SCHWELLE):
    """in_gruenanlage for each row of gdf (line geometries, EPSG:25833), as a Series on gdf's index."""
    linien = gdf[["geometry"]].reset_index(drop=True)
    flaechen = flaechen.reset_index(drop=True)
    flaechen = flaechen.set_geometry(flaechen.geometry.buffer(-RAND_M))
    flaechen = flaechen[~flaechen.geometry.is_empty].reset_index(drop=True)
    flaechen["bezeichnung"] = [bezeichnung(*werte) for werte in zip(flaechen["name"], flaechen["id"], flaechen["widmung"])]
    paare = gpd.sjoin(linien, flaechen, how="inner", predicate="intersects")
    anteil = pd.Series(0.0, index=linien.index)
    namen = pd.Series("", index=linien.index)
    if not paare.empty:
        stuecke = shapely.intersection(paare.geometry.values, flaechen.geometry.values[paare["index_right"].values])
        paare = paare.assign(laenge=shapely.length(stuecke), stueck=stuecke)
        # Share inside the union of the areas: overlapping areas count once.
        innen = paare.groupby(level=0)["stueck"].agg(lambda s: shapely.union_all(s.values).length)
        gesamt = linien.geometry.length.loc[innen.index]
        anteil.loc[innen.index] = (innen / gesamt.where(gesamt > 0)).fillna(0.0).clip(upper=1.0)
        # Names: every area with at least MIN_LAENGE_M, longest first; at least the longest area.
        paare = paare.sort_values("laenge", ascending=False, kind="stable")
        rang = paare.groupby(level=0).cumcount()
        sichtbar = paare[(paare["laenge"] >= MIN_LAENGE_M) | (rang == 0)]
        gruppen = sichtbar.groupby(level=0, sort=False)
        namen.loc[list(gruppen.groups.keys())] = gruppen["bezeichnung"].agg(_verbinde)
    ergebnis = namen.where(anteil.ge(schwelle))
    ergebnis.index = gdf.index
    return ergebnis.rename(IN_GRUENANLAGE)


def ergaenze(gdf, flaechen, schwelle=SCHWELLE):
    """gdf with in_gruenanlage (replaced if present), after fuehr_nr if it exists, else at the end."""
    werte = markiere(gdf, flaechen, schwelle)
    gdf = gdf.drop(columns=[IN_GRUENANLAGE], errors="ignore")
    gdf[IN_GRUENANLAGE] = werte
    spalten = [s for s in gdf.columns if s not in (IN_GRUENANLAGE, "geometry")]
    nach = "fuehr_nr" if "fuehr_nr" in spalten else spalten[-1]
    pos = spalten.index(nach) + 1
    return gdf[spalten[:pos] + [IN_GRUENANLAGE] + spalten[pos:] + ["geometry"]]


def _verbinde(werte):
    gesehen = []
    for wert in werte:
        if wert is not None and wert == wert and str(wert) not in gesehen:
            gesehen.append(str(wert))
    return TRENNER.join(gesehen)
