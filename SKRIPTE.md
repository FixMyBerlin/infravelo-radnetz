# Skript-Hierarchie

## Übersicht (Mermaid)

```mermaid
flowchart TD
    subgraph A["1_build_ren_netz.sh (Repo-Root): baut das REN+-Netz"]
        direction TB
        A1[ren-network/merge_networks.py] --> A2[netzanpassungen/match_cycle_routes.py]
        A2 --> A3[netzanpassungen/write_app_input.py]
        A3 --> A4[netzanpassungen/apply_app_result.py]
        A4 --> A5[data/virtuelle_knotenpunkte.py pruefen]
        A5 --> A6[netzanpassungen/check_parallel_edges.py]
    end

    subgraph B["2_process_tilda.sh (processing/): TILDA-Daten auf das REN+-Netz prozessieren"]
        direction TB
        B1[data/download_tilda.sh] --> B2[scripts/prepare_tilda_routing.py]
        B2 --> B3[process_radnetz.sh]
        B3 --> B4["execute_processing.sh<br/>REN+, Grünanlagen-Flag und RVN-Teilnetz"]
        B4 --> B5[scripts/convert_to_geojson.py]
        B5 --> B6[run_validation.sh]
        B6 --> B7["befahrungsbedarf/download_pruefliste.py<br/>befahrungsbedarf/build.py"]
    end

    subgraph C["build_mapper_outputs.sh (Repo-Root): Ausgaben für Mapper"]
        direction TB
        C1[ren-network/create_mask.py] --> C2[mapping-zuteilung/update_assignment.py]
        C2 --> C4[ren-kartierung-tracks/build_kartierung_tracks.py]
    end

    subgraph F["Fotostand (von Hand, etwa alle 2 Monate)"]
        direction TB
        F2[mapillary-abdeckung/download_sequences.py] --> F3["gemeinsames Drive<br/>(data/download_inputs.py)"]
    end
    F3 -->|"Voraussetzung: mapillary_sequenzen.fgb"| B7
    B -->|"Voraussetzung: processing/data-raw-tilda/bikelanes.fgb"| C4

    subgraph D["Upload nach TILDA"]
        direction TB
        D1[processing/3_publish_ergebnisse_tilda.sh]
        D2[bearbeitungsstand/4_publish_bearbeitungsstand.sh]
    end

    A -->|"Voraussetzung: ren_netz*.gpkg"| B
    A -->|"Voraussetzung: ren_netz_korrigiert.gpkg"| C
    E["gruenanlagen/build_gruenanlagen.py (von Hand)<br/>Grünanlagen am REN+"]
    A -->|"Voraussetzung: ren_netz.gpkg"| E
    E -->|"Voraussetzung: gruenanlagen.gpkg"| B
    A -->|"Voraussetzung: virtuelle_knoten.gpkg"| D1
    B -->|"Voraussetzung: GeoJSON B und C des REN+"| D1
```

## Unterschied `1_build_ren_netz.sh` und `2_process_tilda.sh`

- `./1_build_ren_netz.sh` (Repo-Root): erzeugt das **Netz** (REN+). Sein Ergebnis ist die Voraussetzung für alle anderen.
- `processing/2_process_tilda.sh`: nimmt dieses Netz und **prozessiert** es mit den TILDA-Daten (Map-Matching, Aggregation, Validierung). Jeder Lauf schreibt das ganze REN+ und daraus gefiltert das RVN-Teilnetz (Kanten mit `radverkehrsnetz = Radvorrangnetz`); ein eigenes RVN-Netz gibt es nicht. Läuft erst nach `1_build_ren_netz.sh`.
- Keines der beiden ruft das andere auf.

## `1_build_ren_netz.sh` (Repo-Root)

- `1_build_ren_netz.sh`
  - `tools/status_line.sh` (per `source`)
  - `ren-network/merge_networks.py`
    - importiert `ren-network/auto_nodes.py`
    - importiert `processing/helpers/knoten_ids.py`
    - importiert `processing/helpers/district_assignment.py`
    - importiert `data/download_inputs.py`
    - importiert `data/virtuelle_knotenpunkte.py`
  - `netzanpassungen/match_cycle_routes.py`
    - importiert `ren-network/merge_networks.py`
    - importiert `ren-network/auto_nodes.py`
    - importiert `netzanpassungen/write_app_input.py`
  - `netzanpassungen/write_app_input.py`
    - importiert `ren-network/merge_networks.py`
    - importiert `data/virtuelle_knotenpunkte.py`
  - `netzanpassungen/apply_app_result.py`
    - importiert `netzanpassungen/kv_entries.py`
    - importiert `ren-network/merge_networks.py`
    - importiert `ren-network/auto_nodes.py`
    - importiert `data/virtuelle_knotenpunkte.py`
    - importiert `netzanpassungen/write_app_input.py`
    - importiert `netzanpassungen/match_cycle_routes.py`
  - `data/virtuelle_knotenpunkte.py pruefen`
  - `netzanpassungen/check_parallel_edges.py`

## `processing/2_process_tilda.sh`

- `processing/2_process_tilda.sh`
  - `tools/status_line.sh` (per `source`)
  - 1. `data/download_tilda.sh processing` (entfällt mit `--ohne-download`)
  - 2. `processing/scripts/prepare_tilda_routing.py` (entfällt, wenn Ausgaben aktuell)
  - 3. `processing/process_radnetz.sh`
    - `processing/scripts/prepare_ren_netz.py`
  - 4. `processing/execute_processing.sh`
    - `cargo run --release` in `processing/map-matching/` (Rust, HMM-Map-Matching)
    - `processing/scripts/prepare_bus_stops.py`
    - `processing/start_bikelane_conversion.py`
      - importiert `processing/helpers/*` (clipping, convert_schutzstreifen, convert_schutzstreifen_at_bus_stops, convert_segments_near_intersections, netz, globals)
    - `processing/start_aggregation.py`
      - importiert `processing/helpers/*` (progressbar, district_assignment, globals, tilda_link_generator)
    - `ren-network/map_back_to_original.py` (Schritt 5, Rückmatching von B und C auf `ren_netz.gpkg`)
      - importiert `processing/helpers/tilda_link_generator.py`
    - `processing/scripts/flag_gruenanlagen.py` (Schritt 5, Flag `in_gruenanlage` an B und C; liest `gruenanlagen/output/gruenanlagen.gpkg`)
      - importiert `processing/helpers/gruenanlagen.py`
    - `processing/scripts/export_rvn_teilnetz.py` (Schritt 5, RVN-Teilnetz unter den bisherigen RVN-Namen)
  - 5. `processing/scripts/convert_to_geojson.py` (REN+ und RVN-Teilnetz)
  - 6. `processing/run_validation.sh` (REN+; `--teilnetz rvn` prüft nur das RVN)
    - `python -m validation` (`processing/validation/`)

## `build_mapper_outputs.sh` (Repo-Root)

- `build_mapper_outputs.sh`
  - `ren-network/create_mask.py`
  - `mapping-zuteilung/update_assignment.py`
    - importiert `mapping-zuteilung/assign_accounts.py`
    - importiert `mapping-zuteilung/assignment_output.py`
  - `befahrungsbedarf/build.py`
    - importiert `befahrungsbedarf/merge_lines.py`
    - importiert `befahrungsbedarf/pruefliste.py`
    - importiert `processing/helpers/netz_aenderung.py`
  - `ren-kartierung-tracks/build_kartierung_tracks.py`
    - importiert `bearbeitungsstand/load_status.py`

## Upload nach TILDA (nur von Hand)

- `processing/3_publish_ergebnisse_tilda.sh`
  - `knotenpunkte/build_knotenpunkte.py`
    - importiert `ren-network/merge_networks.py`
    - importiert `ren-network/auto_nodes.py`
    - importiert `data/virtuelle_knotenpunkte.py`
    - importiert `processing/helpers/knoten_ids.py`
  - `knotenpunkte/merge_bewertungen.py`
  - `tilda-pseudo-tags/build_csv.py`
- `bearbeitungsstand/4_publish_bearbeitungsstand.sh` (täglich, auch unbeaufsichtigt)
  - `bearbeitungsstand/apply_status.py`
  - nur mit `--neu-bauen`: `mapping-zuteilung/update_assignment.py`, `ren-kartierung-tracks/build_kartierung_tracks.py`

## Eigenständige Skripte (von keinem Skript oben aufgerufen)

- `mapillary-abdeckung/download_sequences.py` (Mapillary-Fotostand mit Stichtag, über das Drive Eingang von `befahrungsbedarf/build.py`)
- `knotenpunkte/download_lsa.py`
- `knotenpunkte/build_rvn_check.py` (Knoten für das Gebiet `berlin-rvn-check` der Knotenpunkt-App)
- `gruenanlagen/build_gruenanlagen.py` (Grünanlagen am REN+, Eingang von `processing/scripts/flag_gruenanlagen.py`)
- `graph-interface/load.sh`
- `graph-interface/bikegraph/graph.sh`
  - `graph-interface/bikegraph/osm_nodes.py`
- `graph-interface/bikegraph/datensatz_c.sh`
  - `processing/start_bikelane_conversion.py`
  - `graph-interface/bikegraph/aggregate_parallel.py`
  - `graph-interface/bikegraph/compare_c.sh`
- `graph-interface/bikegraph/radweg_faltung.sh`
- `graph-interface/bikegraph/diff_geo.sh`
- `graph-interface/bikegraph/routing/abschnitte.sh`
  - `graph-interface/bikegraph/routing/abschnitte_2s_steiner.py`
- `graph-interface/bikegraph/routing/routing_qa.sh`
  - `graph-interface/bikegraph/routing/abschnitte.sh`
- `graph-interface/bikegraph/routing/rvn_korrektur.sh`
- `graph-interface/bikegraph/routing/martin_konfig.py`
- `ren-network/audit_double_edges.py`
- `tilda-qa/build_qa_cells.py`
- `tilda-qa/build_qa_reference.py`
- `osm-cleanup/oneway-2026-11/scripts/run.sh`
  - `rules.py`
  - `history_check.py`
  - `build_cleanup.py`
  - `validate_osc.py`
