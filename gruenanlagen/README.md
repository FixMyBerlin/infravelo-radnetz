# Grünanlagen (public green spaces)

Public green spaces in Berlin are mostly protected by the Grünanlagengesetz (GrünanlG). They should hold no cycling infrastructure, only „Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)“. To see which network edges are affected, the processing fills the column `in_gruenanlage` of every row of Datensatz B and C that runs through such an area (see [processing/README.md](../processing/README.md#grünanlagen-flag-scriptsflag_gruenanlagenpy-in-schritt-5)). It is a flag only: no check, no change to the `fuehr` rules.

This folder builds the areas.

```bash
.venv/bin/python gruenanlagen/build_gruenanlagen.py   # from the project root, a few seconds
```

Usually you do not build it but fetch the shared copy (see below). Rebuild it after a new REN+ (`./1_build_ren_netz.sh`), since it keeps only the areas the REN+ touches. Output: `output/gruenanlagen.gpkg` (EPSG:25833, not in the repo), layer `gruenanlagen`:

| Column | Geoportal field | Content |
|---|---|---|
| `id` | `kennzeich` | key of the area |
| `name` | `namenr` | name |
| `widmung` | `widmung` | dedication status under the GrünanlG: `gewidmet`, `in Widmung`, `künftige Widmung` or empty |
| `bezirk` | `bezirkname` | district |
| `katasterflaeche_m2` | `katasterfl` | cadastral area |
| `quelle` | | source and licence |

Source: Geoportal Berlin, [Grünanlagenbestand Berlin (einschließlich der öffentlichen Spielplätze)](https://gdi.berlin.de/services/wfs/gruenanlagen), WFS layer `gruenanlagen`, read live. Licence: Datenlizenz Deutschland – Zero – Version 2.0 (dl-de/zero-2.0), © Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen Berlin; no attribution required. Only areas marked `entwidmet` are left out; the flag writes the `widmung` of every other area into its value, so a later rule can filter on it.

## Why the Geoportal and not OSM

- It is the official list of the public green spaces the districts manage, with the dedication status under the GrünanlG. OSM has no such status.
- The areas are parcels. Streets through and along a park are parcels of their own, so their edges stay outside. OSM park areas often include the street (e.g. Puschkinallee in Treptower Park, a Busspur and Radweg that OSM counts as „in the park“).
- A comparison on Datensatz B of 2026-12-03 (edges in green spaces that are not „Sonstige Wege“, OSM: `leisure=park|garden|common`, `landuse=recreation_ground|village_green`) found 293 edges in both, 97 only in the Geoportal and 169 only in OSM. Only in OSM: mostly unnamed OSM parks and recreation grounds that are not public Grünanlagen (22 of 27 km), and streets inside OSM park areas. Only in the Geoportal: green corridors and promenades that OSM maps as plain paths (57 of 97 edges have no park-like OSM area at all), as `landuse=grass` or as nature reserve.

Left out on purpose (OSM and Geoportal alike): cemeteries (Friedhofsgesetz, not GrünanlG), forests and nature reserves (Landeswaldgesetz, nature conservation), allotments, plain verges.

Limits of the Geoportal data: it also holds green medians and street-side green (names like „… - Mittelstreifen - GA“); an edge on such a median counts as in a Grünanlage (about 1 km of B on 2026-12-08).

## Rule of the flag

`processing/helpers/gruenanlagen.py`: a row counts as in a Grünanlage when at least 50 % of its length lies inside the areas, shrunk by 0.5 m so that an edge exactly on a parcel boundary stays outside; where areas overlap, that length counts once. `in_gruenanlage` then holds the areas with at least 1 m of the row (and always the longest one) as „NAME (ID) (WIDMUNG)“, sorted by length inside and joined with „; “; otherwise it is empty.

## Shared input in Google Drive

The file is not in the repo but in the shared Google Drive folder of the input data, as `gruenanlagen.gpkg`, so everybody flags with the same areas. `.venv/bin/python data/download_inputs.py` fetches it (size and checksum in `data/inputs.json`, see [data/README.md](../data/README.md#eingangsdaten-aus-google-drive)).

The WFS is live and the REN+ changes, so every build gives a new checksum. After a rebuild: `.venv/bin/python data/download_inputs.py --write-manifest`, commit `data/inputs.json`, upload the new file to the Drive folder in place of the old one.
