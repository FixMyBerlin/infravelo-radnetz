# Netzstände

Releases of the Berlin Radverkehrsnetz (Geoportal, layer `radverkehrsnetz:radverkehrsnetz`) that the pipeline knows, and the history of the REN+ edge numbers across them. Each release is its own file, named after the day it was fetched. A file in the Drive input folder is never replaced: a new release is a new file, so the old ids and lines stay available.

The pipeline computes with one release, `RADVERKEHRSNETZ_STAND` in [`data/download_inputs.py`](../data/download_inputs.py). Older releases are kept for the comparison of old and new edges.

| Release (fetched) | Date of the Senate | Label | Drive (input folder) | Local | Edges | sha256 |
| --- | --- | --- | --- | --- | ---: | --- |
| 2026-09-29 | – | Netz bis Dezember 2026 | `netzquellen_radverkehrsnetz_2026-09-29.gpkg` | `data/netzquellen/radverkehrsnetz_2026-09-29.gpkg` | 14,882 | `532cd759…3689` |
| 2026-12-08 | 2026-11-18 | Netz ab Dezember 2026 | `netzquellen_radverkehrsnetz_2026-12-08.gpkg` | `data/netzquellen/radverkehrsnetz_2026-12-08.gpkg` | 14,899 | `29cfbd81…d887` |

- 2026-09-29: the date of the GeoPackage (`gpkg_contents`), the day it was taken from the Geoportal. The Senate's date of that release is not known.
- 2026-12-08: WFS download of that day. Date of the Senate: time stamp of the metadata record of the dataset in the Geoportal (record `1670bcb6-1065-4939-82e6-c39e12de9441`, read 2026-12-09). What changed against 2026-09-29 and what it does to the REN+: [`radverkehrsnetz-aenderungen/2026-11/README.md`](../radverkehrsnetz-aenderungen/2026-11/README.md).

## History of the edge numbers

Everything the mappers and the apps store hangs on our own ids, never on `gisid` or `elem_nr` of the Senate: the `element_nr` of the REN+ edge, node numbers, node proposal ids, Radfernweg sections and the fixed `lfd_nr` of `mapping-zuteilung/assignment.csv`. The REN+ follows the newest release of the Senate as closely as possible, its numbers included: where the Senate turns a line or another node lies at its end, the edge takes the new `element_nr`. We deviate only with our own lines and virtual nodes woven in (they split and rename edges as well). Data in the KV databases is never rewritten when a release changes. Instead, what changes is written down in [`kanten.csv`](kanten.csv), one row per number the REN+ had since the release the history starts with, and whoever reads an old number looks up its successor there:

| Column | Content |
| --- | --- |
| `element_nr` | the REN+ number |
| `im_netz_seit`, `im_netz_bis` | release (date above) in which the number appeared, and the release in which it is gone; `im_netz_bis` empty = active |
| `beziehung` | for a number that is gone: `umbenannt` (same line, other number), `geteilt` (the line is now several edges), `zusammengelegt` (the line is now part of a longer edge), `gekuerzt` (only part of it is left), `entfernt`, `unklar` |
| `nachfolger`, `anteile` | the numbers that took the line (`; `), and the share of the old line each covers |
| `methode`, `hausdorff_m` | `geometrie` (update_history.py) or `hand`; distance old – new |
| `klasse_vorher`, `klasse_geaendert_am` | Radverkehrsnetz class before the release that changed it |
| `aenderung`, `aenderung_seit` | `neu` (new in the Radverkehrsnetz) or `umgestuft` (class changed) with this release; the Netzattribut `netz_aenderung` of datasets B and C (`processing/helpers/netz_aenderung.py`) shows it for the release the pipeline computes with |
| `herkunft` | where the number is used: `kartierung` (mapper network, step 3), `eingabe` (input file of the app, step 2), `kv` (named by an entry of the app) |

[`pruefliste.csv`](pruefliste.csv) lists the numbers of the last release that are `unklar`, `gekuerzt` or `zusammengelegt`. A row decided by hand gets `methode = hand`; the script keeps it on its next run.

Who reads the history:

- step 3 (`netzanpassungen/apply_app_result.py`): an entry of the app that names a number that was renamed acts on its successor, in memory only;
- the release gate (`netzanpassungen/compare_app_input.py`): every vanished edge is listed with its relation and successor; a vanished edge the history does not know is a warning;
- the assignment (`mapping-zuteilung/update_assignment.py`): a renamed, split or shortened edge keeps its `lfd_nr` (the done mark of the mapper stays); further pieces of a split edge get a new `lfd_nr` and `vorgaenger_lfd_nr`, and count as done when their predecessor is (`bearbeitungsstand/load_status.py`). An edge joined to others is mapped anew.

The history starts with the REN+ released on 2026-12-03 (the mapper network in tilda-static-data `infravelo-ren-netz`, commit `514e910`, and the input file of the app in `netzanpassungen/output/released/`), with `im_netz_seit = 2026-09-29`. Their numbers differ by design: step 3 splits the edges at the nodes accepted in the app and replaces proposal ids by node numbers, so 506 numbers are only in the input file and 670 only in the mapper network; the history holds both. The rows for 2026-12-08 come from the build of 2026-12-10, when the pipeline switched. The two networks of 2026-12-03 are kept locally in `netzstaende/vorher/` (`ren_netz_2026-09-29.gpkg`, `netzanpassungen_berlin_2026-09-29.json`, not in git).

## A new release

1. Download the layer with the date of the day:

   ```bash
   curl -s "https://gdi.berlin.de/services/wfs/radverkehrsnetz?service=WFS&version=2.0.0&request=GetFeature&typeNames=radverkehrsnetz:radverkehrsnetz&outputFormat=application/json&srsName=EPSG:25833" -o /tmp/radverkehrsnetz.geojson
   ogr2ogr -f GPKG -nln radverkehrsnetz -nlt MULTILINESTRING "data/netzquellen/radverkehrsnetz_$(date +%F).gpkg" /tmp/radverkehrsnetz.geojson
   ```

2. Add the date to `RADVERKEHRSNETZ_STAENDE`, the file to `data/.gitignore` and a row to the table above; write `data/inputs.json` with `data/download_inputs.py --write-manifest` and upload the file to the Drive under its Drive name.
3. Save the networks of the release in use, named by the old release: `ren-network/output/ren_netz.gpkg` as `netzstaende/vorher/ren_netz_<old>.gpkg` and `netzanpassungen/output/released/netzanpassungen_berlin.json` as `netzstaende/vorher/netzanpassungen_berlin_<old>.json`. The build overwrites the first (the mapper network in tilda-static-data only links to it), the release gate the second.
4. Switch `RADVERKEHRSNETZ_STAND` and build without release: `./1_build_ren_netz.sh --ohne-freigabe`.
5. Write the history and decide the rows of `pruefliste.csv` (`methode = hand`):

   ```bash
   .venv/bin/python netzstaende/update_history.py --kv
   ```

   It compares the two saved networks with the new build and stops if old and new have the same numbers. It reads the KV database of the app only to fill `herkunft`.
6. Build again, so that step 3 and the gate read the history, and release: `./1_build_ren_netz.sh`. The gate errors that are left are hand work in the app (virtual nodes on removed edges, sections cut anew).

Tests: `.venv/bin/python netzstaende/test_kanten_historie.py`.
