# Radverkehrsnetz Berlin: changes of November 2026

Work notes of the analysis of 2026-12-08: how the official Radverkehrsnetz in the Geoportal differs from the release the pipeline uses, and what that means for the REN+, the apps and the node ratings. Nothing in the pipeline, the apps, the KV databases or TILDA was changed.

## Inputs

| File | Source | sha256 |
| --- | --- | --- |
| `data/netzquellen/radverkehrsnetz_2026-09-29.gpkg` (old release, 14,882 edges) | Drive input folder, `netzquellen_radverkehrsnetz_2026-09-29.gpkg` in `data/inputs.json`, downloaded 2026-11-03. The Drive file shows an update on 2026-12-08 08:38; downloaded at 10:12 it is byte-identical to this one (gpkg timestamp 2026-09-29) | `532cd759…3689` |
| `data/radverkehrsnetz_wfs_2026-12-08.geojson` (new release, 14,899 edges) | WFS of the Geoportal, see the command below, 2026-12-08 | `88d057d7…443c` |
| `data/Radverkehrsnetz Änderungen Nov 2026.gpkg` | Handed over on 2026-12-08, written 2026-12-07 (`gpkg_contents`). Not read by the scripts | `63720bf2…fa2b` |
| `ren-network/output/ren_netz.gpkg` | Step 3 of 2026-12-03 | – |
| `knotenpunkte/output/knotenpunkte_abgabe.gpkg` | `merge_bewertungen.py` of 2026-12-03 | – |
| Node ratings | KV database of the Knotenpunkte app, area `berlin`, read only on 2026-12-08 (3,015 entries, last change 2026-12-07 13:50 UTC) | – |

The two files in `data/` are not versioned (`../.gitignore`). The WFS answers with the current release only, so the snapshot of 2026-12-08 cannot be loaded again. It belongs in the Drive input folder if the comparison is to be repeated exactly. Download:

```bash
curl -s "https://gdi.berlin.de/services/wfs/radverkehrsnetz?service=WFS&version=2.0.0&request=GetFeature&typeNames=radverkehrsnetz:radverkehrsnetz&outputFormat=application/json&srsName=EPSG:25833" \
  -o radverkehrsnetz-aenderungen/2026-11/data/radverkehrsnetz_wfs_$(date +%F).geojson
```

## Scripts

Run from the repository root; both write to `output/` (not versioned).

```bash
.venv/bin/python radverkehrsnetz-aenderungen/2026-11/scripts/diff_network.py --neu radverkehrsnetz-aenderungen/2026-11/data/radverkehrsnetz_wfs_2026-12-08.geojson
.venv/bin/python radverkehrsnetz-aenderungen/2026-11/scripts/impact_ren.py --neu radverkehrsnetz-aenderungen/2026-11/data/radverkehrsnetz_wfs_2026-12-08.geojson --kv
```

- `diff_network.py`: edge status old against new (`output/diff.gpkg`, layers `alt_status`, `neu_status`). Match by identical geometry, then by coverage within 1 m. Never by `gisid`: the WFS numbers its rows, so every `gisid` moves when an edge is added or removed.
- `impact_ren.py`: estimate for the REN+ and its nodes (`output/impact.gpkg`, layers `ren_kanten`, `knoten`, `neu_nicht_im_ren`). It does not rerun step 1; the rules are in its docstring. `--kv` reads the node ratings.

They are kept because a further release of the network is possible. For a new release: download the WFS with today's date, point `--alt` at the release in use and `--neu` at the download, and make a new dated folder for the notes.

## The GeoPackage `Radverkehrsnetz Änderungen Nov 2026.gpkg`

- Layer `aenderungen` (474 pieces): a geometric diff with `art` = Netz neu, Netz entfernt, neu Radvorrangnetz, nicht mehr Radvorrangnetz, Attribut geändert. `diff_network.py` gives the same lengths within 0.2 km. The kinds overlap (neu / nicht mehr Radvorrangnetz include the reclassified and the new or removed pieces).
- Layer `rvn_aenderungen` (14,834 rows): compares by `gisid` and marks 14,817 edges as changed with Hausdorff distances up to 21 km. Not usable.

## Results (2026-12-08)

Radverkehrsnetz, old against new:

| Status | Edges | km |
| --- | ---: | ---: |
| unchanged | 14,663 | 2,330.9 |
| Ergänzungsnetz → Radvorrangnetz | 75 | 9.96 |
| Radvorrangnetz → Ergänzungsnetz | 45 | 5.63 |
| only `existenz` changed | 1 | 0.98 |
| removed | 57 | 12.76 |
| partly removed | 2 | 2.22 |
| cut differently (same line) | 39 → 41 | 18.5 |
| new | 72 + 2 partly | 12.9 |

Radvorrangnetz 873.2 → 878.3 km. `elem_nr` of unchanged edges stays the same.

REN+ (estimate):

| Effect | Edges | km |
| --- | ---: | ---: |
| drops out (only source Radverkehrsnetz) | 49 | 10.85 |
| of these delivered in 2025 | 25 | 7.45 |
| partly cut | 6 | 1.53 |
| Ergänzungsnetz → Radvorrangnetz | 76 | 10.20 |
| Radvorrangnetz → Ergänzungsnetz | 47 | 6.13 |
| Kein Radverkehrsnetz → Vorrang or Ergänzung | 40 | 7.00 |
| Vorrang or Ergänzung → Kein Radverkehrsnetz (stays through the Hauptstraßennetz) | 7 | 2.78 |
| new pieces outside the REN+ | 23 pieces | 4.33 |

No dropping edge carries an entry of the Netzanpassungen app or lies on a Radfernweg; 2 reclassified edges carry entries, 5 run along a Radfernweg.

Nodes (14,808 in the delivery): 29 drop out (7 delivered in 2025, 22 open, none rated in the app); 149 change class (45 of them rated in the app, ratings stay valid because all REN+ nodes are rated); about 25 new nodes from the ends of new pieces, plus splits of existing edges.

## Findings for the pipeline

- The done marks of the mappers (KV `infravelo-tracker`, read by the Fortschritt app) are keyed by the fixed `lfd_nr` of `mapping-zuteilung/assignment.csv`, which finds each edge by its `element_nr` and never gives a number twice; the `lfd_nr` that `ren-network/merge_networks.py` counts anew is not used for them. Marks are lost only where an edge changes its `element_nr`. A test run of steps 1 to 3 with the new release (2026-12-09): 17,420 of 17,495 `element_nr` stay; 49 edges removed, 18 renamed on the same line (digitized the other way round or another node at the end), 4 split, 4 unclear; 13 of 3,511 done marks affected (3 on renamed edges); 7 accepted node proposals (position ids `P<x>-<y>`) and 1 Radfernweg section assignment lose their key; no node rating affected.
- Netzanpassungen: corrections are keyed by `element_nr` and checked against their original geometry; missing edges show under „Korrekturen mit Problemen“, assignments without a section on the data page. Orphaned `parallel`, `sackgasse`, `bauwerk` and `automatik` entries are not checked.
- Knotenpunkte: ratings of nodes no longer in the file are skipped without a message; the new node file and `knotenpunkte_bewerten_stand.json` need a push.
- Smaller: `data/inputs.json` lists `detailnetz_strassenabschnitte_2026-10-06.fgb`, the Drive input folder does not have it.

## Decisions (2026-12-08) and the run-through

Decided by Tobias for the work on 2026-12-09:

- The new release is the truth. Removed edges leave the REN+ and every dataset built from it.
- New edges go in like any other edge; that they are new is only secondary information.
- Edges and nodes need stable ids across releases and dataset versions, with a history of what changed when. Ids of removed edges and nodes stay reserved and are never given again. Data of the old release matters less than the new state.

Parts to run through with the new release, in order:

1. **Inputs**: new release as dated file in the Drive input folder, `data/inputs.json`, `data/download_inputs.py`.
2. **Stable ids and history** (to build): `element_nr`, the fixed `lfd_nr` of the assignment, node numbers, a history file of the releases.
3. **`1_build_ren_netz.sh`**: release gate; `ren-network/merge_networks.py` (element numbers, node proposals, `check_regression_spots.py`); `netzanpassungen/match_cycle_routes.py` (Radfernwege and their sections); `netzanpassungen/write_app_input.py`; `netzanpassungen/apply_app_result.py`; check of the virtual nodes; `netzanpassungen/check_parallel_edges.py`; node list.
4. **App Netzanpassungen**: import the new input file, node proposals of the new edges, „Korrekturen mit Problemen“, assignments without a section, orphaned `parallel` / `sackgasse` / `bauwerk` / `automatik` entries.
5. **Nodes**: `knotenpunkte/build_knotenpunkte.py`, `knotenpunkte_bewerten_stand.json` (push), ML proposals in `infravelo-ml-knotenpunkte`, App Knotenpunkte, `knotenpunkte/merge_bewertungen.py`.
6. **Mapper outputs (`build_mapper_outputs.sh`)**: `ren-network/create_mask.py` (buffer masks of the REN+ and of the mapping network), `mapping-zuteilung/update_assignment.py` (accounts, `lfd_nr`), `befahrungsbedarf/build.py` (with `--befahrung`: every way with a need compared with the saved TILDA Prüfliste), `maproulette-centerline-tracks/extract_centerline_tracks.py` and `push_challenge.sh`.
7. **App Fortschritt and Bearbeitungsstand**: done marks keyed by `lfd_nr` (KV `infravelo-tracker`), `bearbeitungsstand/4_publish_bearbeitungsstand.sh`.
8. **`processing/2_process_tilda.sh`**: `data/download_tilda.sh`, `prepare_tilda_routing.py`, `prepare_ren_netz.py`, HMM matching (`processing/map-matching`), bus stops, bike lane conversion, aggregation, `ren-network/map_back_to_original.py`, `export_rvn_teilnetz.py` (RVN subnetwork by class), validation.
9. **Datensatz B/C comparison**: `graph-interface/bikegraph/diff_geo.sh` against the delivery of 2026-12-03, the difference datasets in tilda-static-data.
10. **App Bewertung and the private evaluation repo**: export `bewertung-rvn-app`, scoring by `element_nr`.
11. **TILDA**: `processing/3_publish_ergebnisse_tilda.sh` (B, C, nodes), `tilda-pseudo-tags/build_csv.py` (`infravelo_netz`), static datasets (REN+ network, masks, assignment, B/C of REN+ and RVN, nodes), the 2025 RVN mask in `region-berlin`, `tilda-qa` (QA cells).
12. **OSM cleanup lists**: the MAID lists built on Datensatz C of the Radvorrangnetz (maxspeed, smoothness, width) may lose or gain edges.

### Field for the change in Datensatz B/C (open, to decide on 2026-12-09)

Not `kante_quelle` (that field, from commit 62ae43a, says where the geometry of an edge comes from). Constraints of the existing tools:

- A network attribute (`processing/helpers/netzattribut.py`) checks every value against a fixed list (`werte`); empty values are invalid unless `leer_wert` is set. So a fixed field fits, e.g. `netz_aenderung_art` with `neu` / `umgestuft` / `unverändert`. A date or a sentence goes in plain columns beside it.
- `anteile=False` leaves out the column `<attr>_anteile` in C for an attribute with one value per `element_nr`.
- In TILDA a field with up to 30 values becomes checkboxes (empty shows as „Ohne Angabe“); the upload fails when no feature has any value for a listed field (a single value no edge has is fine; TILDA reads the values from the data). The field goes into `mapFilterKeys` and `keyLabels2026` in tilda-static-data `_infravelo-ren-ergebnisse-2026/buildMeta.ts`.
