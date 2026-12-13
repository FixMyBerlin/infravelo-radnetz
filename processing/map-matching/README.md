# map-matching – HMM-/Viterbi-Map-Matching TILDA → RVN

Ersetzt das bisherige Python-Matching und -Snapping der 2025er-Pipeline (archiviert im Tag
`rvn-final-state`). Das Ergebnis ist eine segmentierte Kantendatei
im Format von `snapping_network_enriched.fgb`. Die Python-Folgeschritte (Konvertierung,
Aggregation) können sie direkt weiterverwenden.

## Verwendung

Alle Datenpfade in `config/default.toml` sind relativ zu `processing/`.

```sh
cd processing/map-matching
cargo build --release

# Ganz Berlin (schreibt processing/output/map-matching-ren/network_enriched_hmm.fgb)
cargo run --release -- run

# Region + Debug-Layer + direkte Evaluation gegen die Referenz
cargo run --release -- run --clip neukoelln --debug --eval

# Nur Topologie-Report des RVN
cargo run --release -- topology

# Viterbi-Gitter einzelner TILDA-Wege (JSON)
cargo run --release -- debug-trace --tilda-id way/812944119

# Vorhandene Ergebnisdatei evaluieren (primär bzw. sekundäre Referenz)
cargo run --release -- eval
cargo run --release -- eval --secondary

# Parametergitter durchrechnen (Daten werden einmal geladen)
cargo run --release -- tune --clip neukoelln --grid grid.toml

# Beliebige Konfigurationswerte überschreiben
cargo run --release -- run --set hmm.beta_m=6 --set trace.sample_interval_m=4

# Ausgabeschema tilda statt infravelo (Namen und Werte wie in TILDA)
cargo run --release -- run --set assemble.schema=\"tilda\"

# Eingang aus PostGIS (pgRouting-Tabellen aus ../../graph-interface/) statt aus Dateien
MATCHING_PG="host=127.0.0.1 port=5432 dbname=… user=…" PGPASSWORD=… cargo run --release -- --pg run
```

### Eingang aus PostGIS (`--pg`)

Mit `--pg` (oder `--set postgres.enabled=true`) liest das Matching Referenz- und Eingangsnetz aus den Tabellen `matching.reference_edges` und `matching.input_edges` (`[postgres]` in `config/default.toml`), die `graph-interface/load.sh` im pgRouting-Format anlegt. Die Verbindung kommt aus der Umgebungsvariable `MATCHING_PG` (libpq), das Passwort aus `PGPASSWORD` oder `~/.pgpass`.

- Referenznetz: Knoten aus `source`/`target` statt aus Endpunkten innerhalb `network.node_tolerance_m`; Name aus `match_key`. `reverse_cost` wird nicht ausgewertet, gematcht wird gegen beide Richtungen.
- Eingangsnetz: je `paths.tilda[].data_source` die Zeilen mit gleicher `trace_group`, Knoten aus `source`/`target`, Einrichtungswege aus `reverse_cost < 0`, Name aus `match_key`, übertragene Attribute aus `attrs`.
- Bezirke und Zuschnitte (`--clip`) bleiben Dateien aus `[paths]`; die Ausgabe bleibt FlatGeobuf.

### Zwischenergebnis nach dem Matching und `assemble`

Mit `--pg` schreibt `run` zusätzlich die Intervalle nach dem Matching (Stufe 6) nach `postgres.intervals` (Standard `matching.intervals`): je Intervall `ref_id` (id in `reference_edges`), `ri`, `from_m`/`to_m` in Digitalisierungsrichtung der Referenzkante, `input_id` (id in `input_edges`), `input_ref`, `trace_group`, `trace_id`, `score`, `n_obs`, `mirrored` und das Stück der Referenzkante als Geometrie.

`assemble --pg` führt nur die fachliche Stufe 7 (Regel-Engine, Lücken, kurze Stücke) auf dieser Tabelle aus und schreibt das Ergebnis wie `run`. So lassen sich die Intervalle in PostGIS ändern oder aus anderen Schritten erzeugen (z. B. verkettete Matchings, siehe `graph-interface/osmnexus/`), ohne neu zu matchen.

```sh
cargo run --release -- --pg run                                              # schreibt matching.intervals
cargo run --release -- --pg assemble --set postgres.intervals=matching.intervals_union
```

`network.respect_direction = true` (nur `--pg`) beachtet die Fahrtrichtung des Referenznetzes: `cost < 0` sperrt die Digitalisierungsrichtung, `reverse_cost < 0` die Gegenrichtung, für Kandidaten und Routing. Gespiegelte Intervalle von Zweirichtungswegen landen weiter in beiden Richtungen.

Für ganz Berlin ist das Ergebnis von `assemble` auf den Intervallen eines Laufs in allen Zeilen, Geometrien und Attributen gleich dem Ergebnis des Laufs selbst. Positionen und Güte werden dafür exakt übertragen (GDAL schreibt Gleitkommazahlen sonst nur mit 15 Stellen).

Stand 2026-11-10 (Radvorrangnetz, ganz Berlin): gleiche Kanten-, Knoten- und Trace-Zahlen und eine Ausgabe, die in allen Zeilen, Geometrien und Attributen mit dem Lauf aus den Dateien übereinstimmt.

Zielnetz ist das REN+: `[paths]` in `config/default.toml` zeigt auf `output/ren/ren_netz_details_combined.fgb` und `output/TILDA-routing-ren/`, geschrieben wird nach `output/map-matching-ren/`. Das braucht `../process_radnetz.sh` und `../scripts/prepare_tilda_routing.py`. Das RVN ist ein Teilnetz des REN+-Ergebnisses (`../scripts/export_rvn_teilnetz.py`); `--netz` und `[netze.*]` gibt es seit 2026-12 nicht mehr.

`schema` in `[assemble]` wählt ein Ausgabeschema aus `[schemas.*]` (`--set assemble.schema=\"tilda\"`); dessen Werte ersetzen die gleichnamigen in `[assemble]` (`transfer_attributes`, `merge_attributes`). Standard ist `infravelo`, also `[assemble]` mit `fuehr`, `ofm`, `breite`, … (Berlin). `schema = "tilda"` schreibt die Attribute mit Namen und Werten wie in TILDA (`routing_category` als Gegenstück zu `fuehr`, `tilda_width`, `tilda_surface`, …), für Netze außerhalb Berlins. Matching und Auswahlregeln bleiben gleich: `[rules]` prüft auf `fuehr`, deshalb übersetzt `../scripts/prepare_tilda_routing.py` für jedes Netz ins Infravelo-Schema; `fuehr` ist dann nur Eingang der Regeln und steht nicht in der Ausgabe. `../start_aggregation.py` erkennt das Schema an der Ausgabe.

Log-Level über `RUST_LOG` (z. B. `RUST_LOG=debug`). Logs landen zusätzlich in `output/map-matching-ren/logs/`.

Voraussetzungen: Rust ≥ 1.85, GDAL (getestet mit 3.13) und libclang für die GDAL-Bindings.

## Methodik

Die TILDA-Wege sind die „Traces“, die gerichteten RVN-Kanten `(element_nr, ri)` die versteckten Zustände.

1. **Netz** (`src/network`): Knoten entstehen aus Endpunkten, die innerhalb von `network.node_tolerance_m`
   (1 cm, reines Gleitkomma-Rauschen) übereinstimmen. Es wird nichts repariert: Wo das RVN nicht
   topologisch korrekt ist (T-Stöße ohne Knoten, Lücken), gibt es keinen Übergang. Der
   Topologie-Report weist diese Stellen aus.
2. **Traces** (`src/trace`): TILDA-Wege aus Bikelanes, Streets und Paths werden zu Beobachtungen
   abgetastet. Die TILDA-Topologie wird nicht vorausgesetzt.
3. **HMM** (`src/hmm`): Kandidaten sind gerichtete RVN-Kanten im Radius plus ein Null-Zustand
   „nicht auf dem RVN“.
   - Emission: Abstand (Gauß), Kurs, Straßenseite bei Einrichtungs-RVA, Straßenname.
   - Übergang: `-|d_route − d_trace| / β`, mit Routing ohne Wenden auf dem RVN-Graphen.
   - Viterbi läuft im Log-Raum, parallel über alle Traces (rayon).
4. **Aufteilung** (`src/assemble`): Aus dem Viterbi-Pfad werden Intervalle je gerichteter Kante.
   Zweirichtungs-Wege werden auf beide `ri` gespiegelt. Je Elementarstück entscheidet die
   **Regel-Engine** (`[rules]` in der Konfiguration):
   - RVA vor Mischverkehr vor sonstigen Wegen. Kreuzungswege zählen als RVA, außer sie kommen aus
     den Paths (Gehwegquerungen `footway_crossing`, `footway_cycleway_crossing`): Die haben den Rang
     der sonstigen Wege und verlieren gegen die Fahrbahn.
   - Anschlussregel (`[[rules.needs_anchor]]`, nach dem Zuschlagen kurzer Stücke): Eine Gehwegquerung
     bleibt nur, wenn sie auf der Kante an einen Sonstigen Weg anschließt (aneinanderhängende
     Querungen als Gruppe). Sonst übernimmt sie den gematchten Nachbarn (Mischverkehr,
     Radinfrastruktur; bei zweien den längeren) oder bleibt ohne Match. So wechselt die Kette an einer
     Kreuzung nicht von der Fahrbahn oder dem Radweg auf den Gehweg. `hmm_regel` nennt die Regel, wo das Stück nicht im Nachbarn aufgeht.
     Herleitung und Prüfung: https://github.com/FixMyBerlin/private-issues/issues/3953.
   - Vorrang des Bussonderfahrstreifens vor einem unbeschilderten Hochbordradweg
   - innerhalb eines Rangs die HMM-Güte

   Danach werden Lücken geschlossen, Kleinstschnipsel entfernt und gleiche Nachbarn verschmolzen.
   Beide Richtungen jeder Kante werden immer ausgegeben; Abschnitte ohne Match, auch die Gegenrichtung einer Einbahnstraße, bekommen „Keine Radinfrastruktur vorhanden“.
5. **Evaluation** (`src/eval`): längengewichteter Vergleich mit der Referenz über lineare
   Referenzierung. Der Bericht enthält Attributquoten, Konfusionsmatrix, Bezirke und den Anteil
   der Abweichungen an Stellen mit manuellen Eingriffen des Altverfahrens.

Die manuellen OSM-Listen (`include_ways`, `exclude_ways`, `override_ways`) werden **nicht**
verwendet, nur in der Evaluation zur Einordnung. Die Liste `opposite_edge_overwrite_element_nr.txt` (`manual_element_lists`) liegt seit 2026-11 im Archiv
`netzanpassungen/one_time_import/2025/` und wird bis zur Lieferung des RVN von dort gelesen, ebenfalls nur in der Evaluation.
Fürs REN+ sind ihre Fälle als Korrekturen in der App Netzanpassungen erfasst (`verkehrsrichtung`).

Das REN+-Netz (`output/ren/ren_netz_details_combined.fgb`) übernimmt `../process_radnetz.sh` mit
`scripts/prepare_ren_netz.py` direkt aus `ren_netz_korrigiert.gpkg`, wenn die Datei existiert (`--quelle original`
erzwingt das Original): Geometrie und `element_nr` bleiben wie in der Quelle, G-Kanten sind gedreht
(`ri = 0` ist die Fahrtrichtung), eine Detailnetz-Anreicherung gibt es nicht. Das Netz hat genau die Spalten des
Vertrags `helpers/netz_vertrag.py`. Das Ergebnis liegt auf den korrigierten
Linien; `ren-network/map_back_to_original.py` legt es aufs Original.

## Ausgaben (`output/map-matching-ren/`)

| Datei | Inhalt |
|---|---|
| `network_enriched_hmm[_<clip>].fgb` | Ergebnis: Teilsegmente je `(element_nr, ri)` mit TILDA-Attributen, die Netzattribute `radverkehrsnetz`, `routen_fernradweg`, `hauptverkehrsstrasse`, `kante_quelle` und `netz_aenderung` (je Kante unverändert aus dem Netz durchgereicht, Liste `NETZATTRIBUTE` in `src/network/mod.rs`; fehlt die Spalte in der Eingabe, bleibt der Wert leer; bei `routen_fernradweg` stehen mehrere Routen mit „; “ getrennt, leer ist dort schon vor dem Matching „Kein Radfernweg vorhanden“), `hmm_konfidenz`, `hmm_regel`, `hmm_kandidaten` |
| `matched_tilda_ways[_<clip>].fgb` | TILDA-Wege mit gematchter und gewonnener Länge |
| `stats[_<clip>].json` | Zählwerte und Laufzeiten |
| `topology_report.fgb/.json` | Topologie-Auffälligkeiten des RVN |
| `debug[_<clip>]/` (`--debug`) | `observations`, `intervals_raw`, `conflicts`, `breaks`, `topology_report` |
| `evaluation[_<clip>]/` | `report.md`, CSVs, `disagreements.fgb` |
| `logs/` | Logdateien je Lauf |
