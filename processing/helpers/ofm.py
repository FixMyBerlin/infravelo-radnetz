# -*- coding: utf-8 -*-
"""
ofm.py
--------------------------------------------------------------------
The one rule for a missing Oberflächenmaterial (`ofm`). Every place that decides whether `ofm` is missing imports it
from here, so a change to the rule reaches all of them at once:

- processing/validation/checks/attribute.py: B-OFM, C-OFM
- osm-cleanup/surface-<yyyy-mm>/scripts/build_maid.py: the MAID list of ways without a surface

processing/test_ofm.py checks that these files import this module. A new user goes into USERS there.

The rule (Leistungsbeschreibung Teil B, 4.2 and 4.3; REQUIREMENTS.md, `ofm`):
- `ofm` is one of the five classes that have a Datenstandardnummer (helpers/datenstandard.py). NULL, "Sonstige",
  "NICHT-GEFUNDEN" and "[TODO] Fehlt" have none: the value is missing.
- A piece of Datensatz B needs `ofm` unless it is a crossing (`fuehr` starts with "Kreuzungsweg") or "Keine
  Radinfrastruktur vorhanden". Only a change over at least MIN_SIGNIFICANT_LENGTH must be recorded, so an edge
  direction of B has a gap when its pieces without `ofm` add up to that length.
- An edge direction of Datensatz C needs `ofm` unless its `fuehr` is a crossing or "Keine Radinfrastruktur vorhanden".
"""

import pandas as pd

from helpers import datenstandard
from helpers.breite import MIN_SIGNIFICANT_LENGTH, NO_INFRA, is_kreuzungsweg

__all__ = ["MIN_SIGNIFICANT_LENGTH", "needs_ofm", "ofm_missing", "b_gap_pieces"]


def needs_ofm(fuehr: pd.Series) -> pd.Series:
    """Per piece of B or edge direction of C: should have an `ofm` (not a crossing, not without infrastructure)."""
    return (fuehr != NO_INFRA) & ~fuehr.map(is_kreuzungsweg).astype(bool)


def has_class(ofm: pd.Series) -> pd.Series:
    """`ofm` is one of the five classes with a Datenstandardnummer."""
    return ofm.map(lambda value: datenstandard.ofm_nr(value) is not None).astype(bool)


def ofm_missing(fuehr: pd.Series, ofm: pd.Series) -> pd.Series:
    """Needs an `ofm` and has none of the five classes. In C this is the gap; in B see b_gap_pieces."""
    return needs_ofm(fuehr) & ~has_class(ofm)


def b_gap_pieces(b: pd.DataFrame) -> pd.Series:
    """Per piece of Datensatz B: without `ofm`, on an edge direction whose pieces without `ofm` add up to at least
    MIN_SIGNIFICANT_LENGTH."""
    missing = ofm_missing(b["fuehr"], b["ofm"])
    length = b["Länge"].where(missing, 0.0)
    per_direction = length.groupby([b["element_nr"], b["ri"]]).transform("sum")
    return missing & (per_direction >= MIN_SIGNIFICANT_LENGTH)
