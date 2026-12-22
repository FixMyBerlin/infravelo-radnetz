# -*- coding: utf-8 -*-
"""
breite.py
--------------------------------------------------------------------
The one rule for a missing width (`breite`). Every place that decides whether a width is missing imports it from here,
so a change to the rule reaches all of them at once:

- processing/start_aggregation.py: Datensatz C, `breite` and "[TODO] Breite fehlt" (REQUIREMENTS.md, `breite`)
- processing/validation/checks/attribute.py: B-NULL breite, C-TODO ([TODO] Breite fehlt)
- osm-cleanup/width-<yyyy-mm>/scripts/build_maid.py: the MAID list of ways without width

processing/test_breite.py checks that these files import this module. A new user goes into USERS there.

The rule:
- A piece of Datensatz B needs a width unless it is a crossing (`fuehr` starts with "Kreuzungsweg", which includes
  "Kreuzungsweg (Konvertiert)" and footway crossings), mixed traffic on the carriageway or "Keine Radinfrastruktur
  vorhanden". A piece that needs a width and has none is a gap in OSM.
- A cycle lane between car lanes (Radfahrstreifen in Mittellage, `tilda_category` BETWEEN_LANES, `fuehr` stays
  "Radfahrstreifen") does not count for the width: a missing width is no gap, and an existing one does not count for
  `breite` in Datensatz C. Provisional.
- Datensatz C writes MISSING_WIDTH where such gaps add up to MIN_SIGNIFICANT_LENGTH or more, or where no piece has a
  width and the kind of way of the edge needs one. Otherwise an empty `breite` in C is intended (only crossings,
  mixed traffic, lanes between car lanes or no cycling infrastructure): the gaps of C are the MISSING_WIDTH values,
  not the empty ones.
"""

import pandas as pd

# A value counts when all pieces with it are together at least this long (Regel 2 in REQUIREMENTS.md)
MIN_SIGNIFICANT_LENGTH = 50.0
# `breite` in Datensatz C where the width is missing
MISSING_WIDTH = "[TODO] Breite fehlt"
NO_INFRA = "Keine Radinfrastruktur vorhanden"
CROSSING_PREFIX = "Kreuzungsweg"
# TILDA category (`tilda_category` in Datensatz B) of a cycle lane between car lanes (Radfahrstreifen in Mittellage)
BETWEEN_LANES = "cyclewayOnHighwayBetweenLanes"


def is_kreuzungsweg(fuehr_value):
    """True for a crossing, including "Kreuzungsweg (Konvertiert)"."""
    if pd.isna(fuehr_value):
        return False
    return str(fuehr_value).startswith(CROSSING_PREFIX)


def needs_width(fuehr_value):
    """True when this kind of way should have a width: all but mixed traffic and "Keine Radinfrastruktur vorhanden".
    Crossings and lanes between car lanes are left out separately (piece_needs_width)."""
    fuehr = "" if pd.isna(fuehr_value) else str(fuehr_value)
    return "mischverkehr" not in fuehr.lower() and fuehr != NO_INFRA


def is_between_lanes(tilda_category: pd.Series) -> pd.Series:
    """Per piece of Datensatz B: a cycle lane between car lanes, its width does not count."""
    return tilda_category.eq(BETWEEN_LANES).fillna(False).astype(bool)


def piece_needs_width(fuehr: pd.Series, tilda_category: pd.Series) -> pd.Series:
    """Per piece of Datensatz B: needs a width (not a crossing, not mixed traffic, not between car lanes, not without
    infrastructure)."""
    return (
        fuehr.map(needs_width).astype(bool)
        & ~fuehr.map(is_kreuzungsweg).astype(bool)
        & ~is_between_lanes(tilda_category)
    )


def width_missing(fuehr: pd.Series, breite: pd.Series, tilda_category: pd.Series) -> pd.Series:
    """Per piece of Datensatz B: needs a width and has none. The gap the validation reports and the MAID list maps."""
    return piece_needs_width(fuehr, tilda_category) & pd.to_numeric(breite, errors="coerce").isna()
