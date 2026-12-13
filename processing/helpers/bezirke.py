# -*- coding: utf-8 -*-
"""
bezirke.py
--------------------------------------------------------------------
The districts of Berlin and the delivery (Abgabe) each belongs to. The leading source is the GeoPackage the
processing intersects with, `data/Berlin Bezirke.gpkg` (layer bezirksgrenzen): next to the geometry each row holds

- `gem` (e.g. 008) and `bezirksnummer` (08, the value of Bezirksnummer in Datensatz B and C),
- `namgem` (name, e.g. Neukölln),
- `abgabe_nr` (2 or 3) and `abgabe` (its name, e.g. "Abgabe 2: Süd und West").

`data/Berlin Bezirke Zusatzflächen.gpkg` carries the same columns (data/build_district_extensions.py copies them).
To move a district to another delivery, change its row in `Berlin Bezirke.gpkg` (QGIS) and run
data/build_district_extensions.py. Every list of districts in this repository reads this module (Python) or the
GeoPackage (TypeScript in osm-cleanup/qa-tools, `lib/districts.ts`; bearbeitungsstand/tagesstand/tagesstand.py with
sqlite3, so it needs no dependencies); processing/test_bezirke.py checks that no file
keeps its own list.

Abgabe 1 is the Radvorrangnetz; it is a filter on `radverkehrsnetz`, not a set of districts.
"""

from functools import cache
from pathlib import Path

import pyogrio

DISTRICTS_PATH = Path(__file__).resolve().parents[2] / "data" / "Berlin Bezirke.gpkg"
COLUMNS = ["gem", "bezirksnummer", "namgem", "abgabe_nr", "abgabe"]


@cache
def table():
    """One row per district, sorted by bezirksnummer, without geometry."""
    df = pyogrio.read_dataframe(DISTRICTS_PATH, read_geometry=False, columns=COLUMNS)
    return df.sort_values("bezirksnummer").reset_index(drop=True)


def bezirksnummer(value):
    """Two-digit Bezirksnummer ('08') from 8, '8', '08' or '008'."""
    return str(int(value)).zfill(2)


def names():
    """Bezirksnummer -> name, e.g. {'01': 'Mitte', ...}."""
    return dict(zip(table()["bezirksnummer"], table()["namgem"]))


def abgabe_nr(value):
    """Delivery (2 or 3) of a district, given as any form of its Bezirksnummer."""
    return int(table().set_index("bezirksnummer").loc[bezirksnummer(value), "abgabe_nr"])


def abgaben():
    """Delivery number -> its name, e.g. {2: 'Abgabe 2: Süd und West', 3: ...}."""
    return dict(sorted(zip(table()["abgabe_nr"].astype(int), table()["abgabe"])))


def bezirksnummern(abgabe):
    """The Bezirksnummern of a delivery (2 or 3)."""
    return table().loc[table()["abgabe_nr"] == int(abgabe), "bezirksnummer"].tolist()
