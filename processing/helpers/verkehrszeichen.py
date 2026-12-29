# -*- coding: utf-8 -*-
"""
verkehrszeichen.py
--------------------------------------------------------------------
The one rule for a missing traffic sign on a foot and cycle path. Every place that decides whether the sign is missing
imports it from here, so a change to the rule reaches all of them at once:

- processing/validation/checks/attribute.py: B-VERKEHRSZEICHEN
- osm-cleanup/traffic-sign-<yyyy-mm>/scripts/build_list.py: the checklist of ways without a sign

processing/test_verkehrszeichen.py checks that these files import this module. A new user goes into USERS there.

The sign decides `fuehr` and `pflicht` of a shared or segregated foot and cycle path (prepare_tilda_routing.py:
"Gemeinsamer Geh- und Radweg mit Z240", "Radweg", or "Sonstige Wege" for a shared path with `traffic_sign=none`;
Z240 in only one direction counts for `fuehr` in that direction). The rule:
- A piece of Datensatz B needs a sign when its TILDA category is a shared or segregated foot and cycle path
  (FAMILIES) and it is not a crossing (`fuehr` starts with "Kreuzungsweg").
- The sign is missing when the OSM way has none at all: `traffic_sign` is empty and so are `traffic_sign:forward` and
  `traffic_sign:backward`. `traffic_sign=none` is a value, not a gap.
- A way that TILDA marks as under construction (`lifecycle` construction*) needs no sign.

Datensatz B carries only `tilda_traffic_sign`. The directional signs and `lifecycle` come from the TILDA export
(`processing/data-raw-tilda/bikelanes.fgb`, layer `infravelo`), joined on the TILDA id (`tilda_id` in B, `id` in the
export); tilda_extra() reads them.
"""

from pathlib import Path

import pandas as pd

from helpers.breite import is_kreuzungsweg

__all__ = ["FAMILIES", "TILDA_EXPORT", "family_of", "needs_sign", "sign_missing", "b_missing", "tilda_extra"]

# TILDA category families whose ways need a sign
FAMILIES = ("footAndCyclewayShared", "footAndCyclewaySegregated")
# TILDA export with the directional signs and lifecycle, relative to processing/
TILDA_EXPORT = Path("data-raw-tilda") / "bikelanes.fgb"
TILDA_LAYER = "infravelo"
EXTRA_COLUMNS = ["traffic_sign_forward", "traffic_sign_backward", "lifecycle"]


def family_of(category) -> str | None:
    """The family of a TILDA category, or None."""
    if not isinstance(category, str):
        return None
    return next((family for family in FAMILIES if category.startswith(family)), None)


def _empty(series: pd.Series) -> pd.Series:
    return series.isna() | (series.astype(str).str.strip().isin(["", "nan", "None"]))


def needs_sign(category: pd.Series, fuehr: pd.Series) -> pd.Series:
    """A shared or segregated foot and cycle path that is not a crossing."""
    family = category.map(family_of).notna()
    return family & ~fuehr.map(is_kreuzungsweg).astype(bool)


def sign_missing(category, fuehr, traffic_sign, forward, backward, lifecycle) -> pd.Series:
    """Needs a sign and has none in any direction, and is not under construction."""
    under_construction = lifecycle.fillna("").astype(str).str.startswith("construction")
    no_sign = _empty(traffic_sign) & _empty(forward) & _empty(backward)
    return needs_sign(category, fuehr) & no_sign & ~under_construction


def tilda_extra(path) -> pd.DataFrame:
    """Directional signs and lifecycle per TILDA id from the TILDA export."""
    import pyogrio

    df = pyogrio.read_dataframe(path, layer=TILDA_LAYER, columns=["id"] + EXTRA_COLUMNS, read_geometry=False)
    return df.drop_duplicates("id").set_index("id")[EXTRA_COLUMNS]


def b_missing(b: pd.DataFrame, extra: pd.DataFrame) -> pd.Series:
    """Per piece of Datensatz B: the sign is missing. `extra` comes from tilda_extra()."""
    joined = extra.reindex(b["tilda_id"].values)
    joined.index = b.index
    return sign_missing(
        b["tilda_category"], b["fuehr"], b["tilda_traffic_sign"],
        joined["traffic_sign_forward"], joined["traffic_sign_backward"], joined["lifecycle"],
    )
