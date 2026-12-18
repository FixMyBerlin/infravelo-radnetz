# Processing: TILDA → Radvorrangnetz

Die Pipeline überträgt die TILDA-Radinfrastruktur auf das Radvorrangnetz (RVN) und erzeugt daraus die Datensätze A–C.

Alle Pfade in diesem Ordner sind relativ zu `processing/`. Die Shell-Skripte wechseln selbst hierher und können von überall aufgerufen werden. Gemeinsame Eingangsdaten liegen im Projekt-Root unter `data/`. `processing/data` ist ein Symlink darauf.

Das System nutzt Zwischendateien zur Beschleunigung, was zu **Caching-Problemen** führen kann. Bei Problemen: `output`-Ordner löschen oder `--clean-cache` verwenden.

Siehe [REQUIREMENTS.md](./REQUIREMENTS.md) für Geodaten-Anforderungen. *Getestet mit Python 3.13.3.*

## Setup

Das Python-Environment liegt im Projekt-Root. Für das Map-Matching wird zusätzlich Rust (`cargo`) benötigt.

```sh
# im Projekt-Root
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Ordner

- `data-raw-tilda/` – Rohdaten aus den TILDA-Exporten (bikelanes, roads, roadsPathClasses), geladen mit `../data/download_tilda.sh processing`
- `scripts/` – Aufbereitung von TILDA und RVN, Exporte (siehe [scripts/README.md](./scripts/README.md))
- `map-matching/` – HMM-/Viterbi-Map-Matching in Rust (siehe [map-matching/README.md](./map-matching/README.md))
- `helpers/` – gemeinsame Python-Module der Verarbeitungsschritte
- `validation/` – Validierung der Ergebnisse
- `analysis/` – Auswertungen der Ergebnisse, keine Prüfungen (siehe [analysis/README.md](./analysis/README.md))
- `output/` – alle erzeugten Dateien
- `output-last-run/` – Backup der Ausgaben vom letzten Lauf
- `QGIS QA Processing.qgz`, `QGIS Aggregated Visualization.qgz` – QGIS-Projekte zur Kontrolle

## Verarbeitungskette

Voraussetzung ist ein Lauf von `../1_build_ren_netz.sh` (REN+-Netz und virtuelle Knoten). Danach in einem Aufruf, mit den neusten TILDA-Daten. TILDA rechnet einmal pro Nacht neu, deshalb lädt `2_process_tilda.sh` höchstens einmal am Tag:

```sh
processing/2_process_tilda.sh                   # aus dem Projekt-Root, oder ./2_process_tilda.sh in processing/
processing/2_process_tilda.sh --ohne-download   # mit den vorhandenen Dateien in data-raw-tilda/
processing/2_process_tilda.sh --neu-laden       # TILDA-Daten auch laden, wenn heute schon geladen
processing/2_process_tilda.sh --neu-uebersetzen # Schritt 2 auch, wenn seine Ausgaben neuer sind als TILDA-Dateien und Code
```

`2_process_tilda.sh` führt diese Schritte aus (einzeln aufrufbar, aus `processing/`):

```sh
../data/download_tilda.sh processing                          # 1. TILDA-Exporte laden (data-raw-tilda/, data/TILDA Routing Berlin.gpkg)
../.venv/bin/python scripts/prepare_tilda_routing.py  # 2. TILDA-Routing verbinden und übersetzen
./process_radnetz.sh                                  # 3. REN+ für das Matching vorbereiten
../.venv/bin/python ../knotenpunkte/merge_bewertungen.py  # 4. Knotenliste mit den Bewertungen der Knotenpunkt-App (KV)
./execute_processing.sh                               # 5. Hauptverarbeitung, am Ende Rückmatching und RVN-Teilnetz
../.venv/bin/python scripts/convert_to_geojson.py     # 6. GeoJSON-Export der Datensätze A, B, C (REN+ und RVN)
./run_validation.sh                                   # 7. Validierung (--teilnetz rvn: nur das RVN)
../.venv/bin/python ../befahrungsbedarf/download_pruefliste.py  # 8. Prüfliste „Foto-Befahrung“ laden (einmal am Tag)
../.venv/bin/python ../befahrungsbedarf/build.py      #    Befahrungsbedarf aus Datensatz B, Abgleich mit der Prüfliste
```

Schritt 8 meldet am Ende, wie viele Strecken mit Befahrungsbedarf der Prüfliste „Foto-Befahrung“ fehlen und hochgeladen werden sollten ([befahrungsbedarf/README.md](../befahrungsbedarf/README.md#turnus)). Er braucht den Mapillary-Fotostand aus S3. Schlägt er fehl, ist das nur eine Warnung: Die Lieferdateien liegen dann schon vor, und der Exit-Code bleibt unverändert.

Schritt 4 holt die Bewertungen der Knotenpunkt-App aus deren KV-Datenbank und schreibt `../knotenpunkte/output/knotenpunkte_abgabe.gpkg`, daraus liest Schritt 5 die Knoten für die Kreuzungswege. Vorher prüft `merge_bewertungen.py --pruefen` mit einer kleinen Anfrage, ob sich seit dem letzten Abgleich Bewertungen geändert haben. Ist alles aktuell, entfällt der Schritt. Gibt es neue Bewertungen, fragt das Skript im Terminal, ob es sie übernehmen soll (Enter = ja, `n` behält den alten Stand); ohne Terminal übernimmt es sie. Fehlt `knotenpunkte_abgabe.gpkg` oder ist `knotenpunkte_gesamt.gpkg` neuer, läuft der Abgleich ohne Rückfrage. Ohne Verbindung zur KV-Datenbank bricht der Lauf ab.

Von Hand danach: `./3_publish_ergebnisse_tilda.sh` bringt Datensatz B und C (Kategorie „Ergebnisse REN+ 2026“) und die Knotenpunkte in `../../tilda-static-data/geojson/region-infravelo` auf den neuesten Stand und baut danach die CSV für TILDA in `../tilda-pseudo-tags`. Es committet nichts; beide Repos danach prüfen und einchecken. Details unter [Ergebnisse 2026 in TILDA](#ergebnisse-2026-in-tilda).

`execute_processing.sh` und `run_validation.sh` akzeptieren `--clip neukoelln|norden|sueden`. `execute_processing.sh` außerdem `--start-step 1-5` und `--clean-cache` (über `2_process_tilda.sh --clean-cache` durchgereicht).

### Zielnetz und RVN-Teilnetz

Die Prozessierung läuft auf dem REN+, also allen Netzquellen gemeinsam (`../ren-network/output/ren_netz.gpkg`). Jeder Lauf schreibt das ganze REN+ und daraus gefiltert das RVN-Teilnetz (siehe unten); eine Wahl des Netzes gibt es nicht. Die Pfade stehen in `helpers/netz.py`. `run_validation.sh --teilnetz rvn` prüft nur die Kanten und Knoten des Radvorrangnetzes. Virtuelle Knotenpunkte teilen die Kanten des REN+ nur in `netzanpassungen/apply_app_result.py`; `process_radnetz.sh` teilt nichts, prüft nur, dass jeder aktive Knoten an einem Kantenende liegt, und bricht sonst ab (zum Testen `--knoten-warnung`). Die Knoten leben in der App Netzanpassungen; `netzanpassungen/apply_app_result.py` schreibt sie nach `netzanpassungen/output/virtuelle_knoten.gpkg`, ohne diese Datei brechen `process_radnetz.sh`, die Validierung und `knotenpunkte/build_knotenpunkte.py` mit einem Hinweis ab (Pfad zentral in `helpers/virtuelle_knoten.py`).

Korrekturen aus der App Netzanpassungen (`netzanpassungen/apply_app_result.py`): `process_radnetz.sh` nimmt standardmäßig `ren_netz_korrigiert.gpkg` (`--quelle original` erzwingt das Original). Die 18 Korrekturen von `verkehrsrichtung` aus der Liste von 2025 stehen als Einträge in der App. Gelöscht sind außerdem `helpers/override_edges.py`, `validation/analyse_einrichtungsfahrbahnen.py` und `qgis/erzeuge_einrichtungsfahrbahnen_projekt.py`.

**Bis 2026-12 gab es den Zweig `--netz rvn`.** Er hat das Radvorrangnetz 2025 (`data/Berlin Radvorrangsnetz.fgb`) eigenständig vorbereitet (Knotenpunkt-IDs, Teilen an virtuellen Knoten, `element_nr`, Anreicherung mit dem Detailnetz, TILDA-Routing auf einen 33-m-Puffer zugeschnitten) und gematcht. Ein Vergleich am 2026-12-01 auf denselben TILDA-Daten: Matching, Konvertierung und Aggregation sind dieselben, die Unterschiede kamen allein aus dem Netz. Auf den 5080 Kanten mit gleicher `element_nr` stimmte `fuehr` auf 99,4 % der Länge überein; das REN+ hat 21 km RVN-Kanten mehr, ohne die App-Korrekturen fehlen sie im alten Netz. Mit dem Zweig sind der Schalter `--netz` (in allen Skripten und im Rust-Matching) und die vier Skripte `scripts/assign_node_ids.py`, `scripts/split_rvn_at_virtual_nodes.py`, `scripts/assign_element_nr_to_rvn.py` und `scripts/enrich_rvn_with_detailnetz.py` entfallen; die zwei Funktionen, die `ren-network/merge_networks.py` und `knotenpunkte/build_knotenpunkte.py` brauchen, liegen in `helpers/knoten_ids.py`.

Die Befehle stehen oben unter [Verarbeitungskette](#verarbeitungskette).

Das Radvorrangnetz 2025 wird nicht mehr aktualisiert. `3_publish_ergebnisse_tilda.sh` kopiert nur das REN+ (das RVN 2026 entsteht in tilda-static-data per Filter daraus): `infravelo-datensatz-{a,b,c}-fortlaufend` in tilda-static-data ist das Ergebnis 2025, aus dem `ren-network/merge_networks.py` `bearbeitet_2025` berechnet. Wenn überhaupt, werden diese Daten von Hand in tilda-static-data ersetzt.

| | REN+ |
|---|---|
| Eingangsnetz | `../ren-network/output/ren_netz_korrigiert.gpkg` (sonst `ren_netz.gpkg`) |
| TILDA-Routing | `output/TILDA-routing-ren/` (ganz Berlin) |
| Netz für das Matching | `output/ren/ren_netz_details_combined.fgb` |
| Matching | `output/map-matching-ren/` |
| Folgeschritte | `output/snapping_*_ren.fgb`, `output/aggregated_rvn_final_ren.gpkg` |
| GeoJSON (`convert_to_geojson.py`) | dieselben Namen mit `_ren`; B und C mit den Spalten `radverkehrsnetz`, `routen_fernradweg`, `hauptverkehrsstrasse`, `kante_quelle` und `netz_aenderung` (siehe [Netzattribute](#netzattribute)) |
| TILDA (`3_publish_ergebnisse_tilda.sh`) | B und C: `infravelo-ren-datensatz-{b,c}-fortlaufend`, gefiltert `infravelo-rvn-2026-datensatz-{b,c}-fortlaufend` |

Die Pfade stehen in `helpers/netz.py` und in `map-matching/config/default.toml`. `scripts/prepare_ren_netz.py` übernimmt Geometrie und `element_nr` aus der Quelle (keine Neuvergabe, keine Anreicherung mit dem Detailnetz) und dreht die Kanten mit `verkehrsrichtung = G`. Das Ergebnis muss den Netzvertrag `helpers/netz_vertrag.py` erfüllen (Spalten, eindeutige `element_nr`, gültige Werte, EPSG:25833).

**RVN-Teilnetz.** Das Radvorrangnetz wird nicht mehr separat prozessiert, sondern aus dem Ergebnis des REN+ gefiltert: einmal auf dem ganzen REN+ matchen und aggregieren, dann in Schritt 5 von `execute_processing.sh` alle Kanten mit `radverkehrsnetz = Radvorrangnetz` ausgeben (`scripts/export_rvn_teilnetz.py`). So hat jede Kante im RVN dieselben Werte wie im REN+. Die Dateien tragen die bisherigen RVN-Namen (ohne `_ren`), Spalten und Werte wie in der REN+-Datei (`afid`, `sfid`, `lfd_nr` bleiben). Für die Knotenpunkte gibt es hier keine RVN-Datei, die RVN-Sicht entsteht in tilda-static-data. `convert_to_geojson.py` konvertiert die RVN-Dateien mit, sofern sie nicht älter sind als ihr REN+-Gegenstück.

| Datensatz | REN+ | RVN-Teilnetz |
|---|---|---|
| A | `output/map-matching-ren/matched_tilda_ways[_clip].fgb` | `output/map-matching/matched_tilda_ways[_clip].fgb`: TILDA-Wege, auf die B des RVN verweist (`gematcht_m`/`gewonnen_m` gelten fürs ganze REN+) |
| B | `output/snapping_converted_bikelanes_ren[_clip].fgb` | `output/snapping_converted_bikelanes[_clip].fgb` |
| C | `output/aggregated_rvn_final_ren[_clip].gpkg` | `output/aggregated_rvn_final[_clip].gpkg` |

### Netzattribute

Drei Attribute nach Leistungsbeschreibung (`radverkehrsnetz`, `routen_fernradweg`, `hauptverkehrsstrasse`), die Herkunft der Kante (`kante_quelle`) und die Änderung der Kante mit dem Netzstand (`netz_aenderung`) kommen aus dem Zielnetz und werden je Netzkante bis in B und C durchgereicht. Den Weg gibt es nur einmal (`helpers/netzattribut.py`, `alle()`); jedes Attribut definiert seine Werte in einem eigenen Modul:

- `radverkehrsnetz` (Netzklasse): Radvorrangnetz, Radergänzungsnetz und Kein Radverkehrsnetz vorhanden (`helpers/radverkehrsnetz.py`, auch für Knotenpunkte, Validierung und Pseudo-Tags). Das RVN 2025 hat die Spalte nicht, dort gilt Radvorrangnetz.
- `routen_fernradweg` (Nr. 10 „Routen Fernradweg“): Namen der Radfernwege (`helpers/routen_fernradweg.py`). Quelle ist `data/netzquellen/touristisches_radnetz.gpkg`; zugeordnet wird automatisch in `netzanpassungen/match_cycle_routes.py` (Schritt 2) und von Hand in der App Netzanpassungen (`apply_app_result.py`, Schritt 3). Gehört eine Kante zu mehreren Routen, stehen sie mit „; “ getrennt in der Spalte (z. B. „Berlin-Dresden; Spreeradweg“). Leere Felder ersetzt `scripts/prepare_ren_netz.py` beim Übernehmen aus dem REN+ durch „Kein Radfernweg vorhanden“ (`fuelle_leer`, `leer_wert`; beim RVN 2025 bleibt die Spalte leer). Die Namen sind die der Quelle und weichen teils von der Leistungsbeschreibung ab, siehe Docstring in `helpers/routen_fernradweg.py` (mit infraVelo abzustimmen). Datensatz C: ganze Kombination als Text mit dem größten Längenanteil, dazu `routen_fernradweg_anteile`.
- `hauptverkehrsstrasse` (Nr. 11 „Hauptverkehrsstraße“): ja/nein (`helpers/hauptverkehrsstrasse.py`). Bestimmt in `ren-network/merge_networks.py` aus `data/netzquellen/hauptstrassennetz.gpkg`: „ja“, wenn die Kante (auch) aus dem Hauptstraßennetz stammt und dort Straßenklasse I bis III hat. Beim RVN 2025 bleibt sie leer (in C auch `hauptverkehrsstrasse_anteile`).
- `kante_quelle` (nicht in der Leistungsbeschreibung): woher die Linie der Kante stammt (`helpers/kante_quelle.py`), abgeleitet in `scripts/prepare_ren_netz.py` aus der Netzspalte `quelle` (Schritt 3, [ren-network/README.md](../ren-network/README.md)): „Senatsnetz“ (`radnetz`: Radverkehrsnetz, Hauptstraßennetz, Radschnellverbindungen), „Detailnetz für Radfernweg (automatisch)“ (`detailnetz_radfernweg`, für einen Radfernweg in Schritt 2), „Detailnetz für Radfernweg (von Hand)“ (`detailnetz_manuell`, Zuordnung in der App), „Neu gezeichnet“ (`neu_gezeichnet`, in der App gezeichnet, ohne Linie des Senats darunter). Ein Netz ohne `quelle` besteht nur aus Kanten des Senats. Damit filtert TILDA die neuen Kanten. Jede Kante hat genau eine Herkunft, deshalb gibt es in C keine `kante_quelle_anteile`.
- `netz_aenderung` (not in the Leistungsbeschreibung): what the release in use (`RADVERKEHRSNETZ_STAND` in `data/download_inputs.py`) changed for the edge (`helpers/netz_aenderung.py`), derived in `scripts/prepare_ren_netz.py` from the history file `netzstaende/kanten.csv` by `element_nr`: „Neu im Radverkehrsnetz“ (`aenderung = neu`: the edge is new in the Senate network with this release), „Netzklasse geändert“ (`umgestuft`: Vorrangnetz <-> Ergänzungsnetz, or into or out of the Radverkehrsnetz), „Unverändert“ (everything else, also an edge missing in the file and a run without the file, which logs one warning). An `aenderung` counts only for the active row (`im_netz_bis` empty) whose `aenderung_seit` is `RADVERKEHRSNETZ_STAND`; with an older release in use, the changes of a newer one do not show. It is a fact of its own: `kante_quelle` says where the line comes from, `radverkehrsnetz` is the current class, `netz_aenderung` is what happened to the edge with the release. One value per edge, so C has no `netz_aenderung_anteile`. All three values are valid even when no edge has one (with the release of 2026-09-29 no edge is „Neu im Radverkehrsnetz“); the lists only say what is allowed, and TILDA reads the filter values from the data.

Für die Netzklasse im Einzelnen:

- **Bestimmt** wird sie in `ren-network/merge_networks.py`, nur aus dem Datensatz Radverkehrsnetz. Radschnellverbindungen und Hauptstraßennetz tragen keine Klasse; eine Kante nur aus ihnen ist „Kein Radverkehrsnetz vorhanden“.
- **Durchgereicht** je Kante: `scripts/prepare_ren_netz.py` übernimmt sie direkt aus dem REN+ und bricht über den Netzvertrag ab, wenn eine Kante keine gültige Klasse hat. Das Rust-Matching schreibt sie nach `network_enriched_hmm.fgb`, Datensatz B übernimmt sie.
- **Datensatz C**: `element_nr` ist je Netzkante eindeutig (Netzvertrag), eine Kante in C hat also genau eine Klasse. Die Regel für mehrere Klassen je `element_nr` bleibt als Absicherung: Die Kante bekäme die Klasse mit dem größten Längenanteil, dazu `radverkehrsnetz_anteile` (`aggregate_netzattribute` in `start_aggregation.py`, Regel vorläufig; `routen_fernradweg` und `hauptverkehrsstrasse` ebenso mit `<attr>_anteile`, Spaltenreihenfolge in C: `radverkehrsnetz`, `routen_fernradweg`, `hauptverkehrsstrasse`, `kante_quelle` und `netz_aenderung` ohne Anteile).
- Datensatz A (TILDA-Wege) hat keine `element_nr` und keine Netzattribute.
- `convert_to_geojson.py` bricht ab, wenn B oder C des REN+ ohne gültige Klasse sind (ebenso ohne gültiges `routen_fernradweg`, `hauptverkehrsstrasse`, `kante_quelle` oder `netz_aenderung`; bei `routen_fernradweg` prüft jeder „; “-Teil). Die Validierung prüft das mit `RADVERKEHRSNETZ` (bzw. `ROUTEN_FERNRADWEG`, `HAUPTVERKEHRSSTRASSE`, `KANTE_QUELLE`, `NETZ_AENDERUNG`) und filtert mit `run_validation.sh --teilnetz rvn` darüber auf das Radvorrangnetz, wie `filterRvn.ts` in tilda-static-data.

Bis 2026-11-30 kam die Klasse erst beim GeoJSON-Export über `element_nr` an B und C. Weil `element_nr` nicht eindeutig ist und Detailnetz-Kanten eigene Nummern behalten, fehlte sie an 324 Features von C und 582 von B (fielen aus dem RVN-Filter), und 141 Nummern mit gemischten Klassen bekamen den höchsten Rang.

### Ergebnisse 2026 in TILDA

Datensatz B und C kommen in TILDA in die Kategorie „Ergebnisse REN+ 2026“ (`infravelo/ergebnisse_ren_2026`), je einmal fürs gesamte REN+ und einmal nur fürs Radvorrangnetz. Jeder Datensatz hat wie 2025 die Ansichten „Standard“ und „Oberflächenmaterial“.

| Ordner in `tilda-static-data/geojson/region-infravelo/` | Inhalt |
|---|---|
| `infravelo-ren-datensatz-{b,c}-fortlaufend` | `output/snapping_converted_bikelanes_ren.geojson.gz` bzw. `output/aggregated_rvn_final_ren.geojson.gz` |
| `infravelo-rvn-2026-datensatz-{b,c}-fortlaufend` | Symlink auf dieselbe Datei; `transform.ts` behält beim Upload nur `radverkehrsnetz = Radvorrangnetz` |
| `_infravelo-ren-ergebnisse-2026` | geteilte `buildMeta.ts` (mit dem Datenstand), `filterRvn.ts`, README |
| `infravelo-ren-knotenpunkte-ergebnisse` | Symlink auf `../knotenpunkte/output/knotenpunkte_abgabe.geojson` (gesamtes REN+, mit den Bewertungen der Knotenpunkt-App) |
| `infravelo-ren-knotenpunkte-bewerten` | Symlink auf `../knotenpunkte/output/knotenpunkte_bewerten.geojson` (Kategorie Kartierung) |

```bash
processing/3_publish_ergebnisse_tilda.sh                   # alles, Datenstand = heute
processing/3_publish_ergebnisse_tilda.sh --use-tilda-date  # Datenstand B und C = neuester TILDA-Export
processing/3_publish_ergebnisse_tilda.sh --ohne-knoten     # nur B und C
processing/3_publish_ergebnisse_tilda.sh --nur-knoten      # nur die Knotenpunkte
processing/3_publish_ergebnisse_tilda.sh --ohne-csv        # Pseudo-Tag-CSV nicht neu bauen
```

Die Knotenpunkte macht das Skript zuerst: `../knotenpunkte/build_knotenpunkte.py` (Netz und virtuelle Knoten aus dem letzten `../1_build_ren_netz.sh`), dann `../knotenpunkte/merge_bewertungen.py` mit den Bewertungen aus der KV-Datenbank der Knotenpunkt-App. Die beiden Knotenpunkt-Ordner in tilda-static-data sind Symlinks auf `knotenpunkte/output/` und zeigen danach den neuen Stand; das Skript prüft die Symlinks vorher und setzt `dataUpdatedNote` in ihren `meta.ts` auf heute. Achtung: `build_knotenpunkte.py` überschreibt auch `knotenpunkte_bewerten.geojson`, die Eingabe der Knotenpunkt-App und von infravelo-ml-knotenpunkte.

Das Skript bricht ab, wenn `output/snapping_converted_bikelanes_ren.fgb` oder `output/aggregated_rvn_final_ren.gpkg` neuer ist als die GeoJSON (dann fehlt `scripts/convert_to_geojson.py`). `--use-tilda-date` nimmt das Datum des zuletzt geladenen Exports; stammt das Ergebnis aus einem älteren Lauf, das Datum in `buildMeta.ts` von Hand korrigieren. Hochladen in `tilda-geo/app`, erst nur das RVN: `bun run static-datasets-update -- --env=staging --folder-filter=infravelo-rvn-2026-datensatz`, später das REN+ mit `--folder-filter=infravelo-ren-datensatz`, die Knotenpunkte mit `--folder-filter=infravelo-ren-knotenpunkte`.

### 1. TILDA-Daten laden und vorbereiten (`../data/download_tilda.sh`, `scripts/prepare_tilda_routing.py`)

`../data/download_tilda.sh processing` lädt die Exporte `bikelanes`, `roads`, `roadsPathClasses` (Region `infravelo`) nach `data-raw-tilda/` und `routing` nach `data/TILDA Routing Berlin.gpkg`. Die Datenstände stehen danach in `data-raw-tilda/tilda_export.json` (siehe [data-raw-tilda/README.md](./data-raw-tilda/README.md)).

`scripts/prepare_tilda_routing.py` verbindet jede Routing-Kante mit den Attributen ihres Quellobjekts, teilt die Wege an gemeinsamen Stützpunkten, behält das zusammenhängende Hauptnetz und übersetzt in RVN-Attribute; Verbindungsstücke (`cycleway=link`) übernehmen die Werte des Wegs, von dem sie kommen ([REQUIREMENTS.md](./REQUIREMENTS.md), `fuehr`) (Details: [Workdoc](./map-matching/docs/tilda-routing.md)).

**Ausgabe**: `output/TILDA-routing-ren/TILDA Routing {Bikelanes,Streets,Paths} Translated.fgb`, `ausserhalb_hauptnetz.fgb`, `report.json`

### 2. Netz vorbereiten (`process_radnetz.sh`)

Ein Schritt, `scripts/prepare_ren_netz.py`: übernimmt das REN+ aus `ren_netz_korrigiert.gpkg` mit Geometrie und `element_nr` der Quelle, dreht die G-Kanten, prüft gegen die aktiven virtuellen Knoten und gegen den Netzvertrag (`helpers/netz_vertrag.py`). Geteilt wird dabei nicht; liegt ein Knoten mitten auf einer Kante, bricht der Schritt ab: erst `netzanpassungen/apply_app_result.py`, dann erneut (`--knoten-warnung` nur zum Testen).

**Ausgabe**: `output/ren/ren_netz_details_combined.fgb` (Netz für das Map-Matching)

### 3. Hauptverarbeitung (`execute_processing.sh`)

#### Schritt 1-2: Map-Matching (`map-matching/`, Rust)
Matcht die TILDA-Wege per Hidden Markov Model und Viterbi auf die gerichteten Kanten des REN+, teilt jede Kante nach den Routen-Anteilen auf und überträgt die TILDA-Attribute.

**Ausgabe**: `output/map-matching-ren/network_enriched_hmm.fgb`, von `execute_processing.sh` nach `output/snapping_network_enriched_ren.fgb` kopiert

Vom gewinnenden TILDA-Weg gehen außerdem Oberfläche, Fahrqualität und Höchstgeschwindigkeit der Fahrbahn in Datensatz B (`transfer_attributes` in `map-matching/config/default.toml`):

| Spalte | Inhalt |
|---|---|
| `tilda_surface` | OSM-`surface` des Wegs (Rohwert) |
| `tilda_smoothness`, `tilda_smoothness_source` | `smoothness` und seine Herkunft (`tag`, `surface_to_smoothness`, `parent_highway_tag`, …). `tilda_smoothness` heißt ab Datensatz B `zustand_nach_osm` (Attribut 23 „Zustand nach OSM“ der Leistungsbeschreibung, umbenannt in Schritt 3) |
| `tilda_maxspeed`, `tilda_maxspeed_source` | Höchstgeschwindigkeit der Fahrbahn in km/h in Fahrtrichtung `ri`: das höchste Tempo, das in der Woche gilt (Regel unten). Heißt ab Datensatz B `tempolimit_nach_osm` (umbenannt in Schritt 3). `tilda_maxspeed_source` ist die Herkunft des Tempos werktags tagsüber: Straßen TILDA `maxspeed_source`, Radwege `parent_maxspeed`, sonst `adjoining_maxspeed`, sonstige Wege `adjoining_maxspeed` (Quelle = Spaltenname). |
| `tilda_maxspeed_day` | Tempo werktags tagsüber in Fahrtrichtung `ri`: TILDA `maxspeed` (Radwege `parent_maxspeed`, sonst `adjoining_maxspeed`), in der Richtung eines zweiten Tempos der Kategorie `direction` dieses |
| `tilda_maxspeed_timed` | Zweites Tempo zu einer Zeit, das in Fahrtrichtung `ri` gilt, mit Kategorie: `<km/h> (<Kategorie>)`, z. B. `30 (night)` oder `50 (night_and_weekend)` (Tempo 30 werktags tagsüber, sonst 50); `none` heißt dann kein Tempolimit. Nur für die Kategorien `night`, `night_and_weekend`, `weekend`, `day`, sonst leer |

Das Tempo kommt aus TILDA `roads`: `maxspeed` ist das Tempo werktags (Mo–Fr) tagsüber, `maxspeed_conditional` ein zweites Tempo mit `maxspeed_conditional_category` (wann es gilt) und `maxspeed_conditional_direction` (`forward`/`backward` relativ zur Linie des Wegs, leer für beide Richtungen; Bedeutung in tilda-geo `processing/topics/roads_bikelanes/maxspeed/README.md`). `scripts/prepare_tilda_routing.py` (`add_maxspeed_attributes`) gibt sie als `tilda_maxspeed_conditional*` ans Matching. Radwege mit `parent_maxspeed` bekommen das zweite Tempo ihrer Straße (vorne in der `id` des Radwegs); läuft der Radweg gegen die Linie der Straße (meist die linke Seite), dreht sich die Richtung um. Radwege mit `adjoining_maxspeed` und Wege haben kein zweites Tempo.

Das Matching bildet daraus je Teilsegment und Fahrtrichtung das Tempo (`travel_maxspeed` in `map-matching/src/pipeline.rs`). Vorwärts heißt: Fahrtrichtung auf dem Teilsegment = Linienrichtung des TILDA-Wegs. Ein zweites Tempo mit Richtung gilt nur in dieser.

- `night`, `night_and_weekend`, `weekend`, `day`: `tilda_maxspeed` ist das höhere von `maxspeed` und dem zweiten Tempo (nachts ohne Tempolimit zählt nicht, `maxspeed` bleibt).
- `direction`: Das zweite Tempo ersetzt `maxspeed` in seiner Richtung (gilt dort immer; leer heißt kein Tempolimit, dann bleiben `tilda_maxspeed` und `tilda_maxspeed_day` leer). Die andere Richtung behält `maxspeed`.
- `weather`, `vehicle`, `other`, `invalid`: `maxspeed` zählt.

Werte über 200 km/h zählen beim Vergleich nicht (Tippfehler in OSM).

`tilda_maxspeed` (`tempolimit_nach_osm`) und `tilda_smoothness` (`zustand_nach_osm`) kommen vom gewinnenden Weg: bei Radinfrastruktur die Werte des Radwegs, ohne Weg (`Keine Radinfrastruktur vorhanden`) sind alle leer. Enthält der TILDA-Export `parent_maxspeed` und `adjoining_maxspeed` nicht (so in den Exporten bis 2026-10-05), bleibt `tilda_maxspeed` an Radwegen und Wegen leer.

#### Schritt 3: Schutzstreifen-Konvertierung (`start_bikelane_conversion.py`)
Konvertiert Schutzstreifen unter bestimmten Bedingungen:
- An Bushaltestellen → Radfahrstreifen (nur rechte Seite, benachbart zu Radfahrstreifen)
- Kurze Segmente (<50m) → Radfahrstreifen (benachbart zu Radfahrstreifen)
- Kurze Segmente an Knotenpunkten → Kreuzungswege: Abschnitte unter 50 m, die zu mindestens 60 % im Umkreis von 25 m um einen Knoten, der nicht `KP_Nichtbetrachten = 1` hat, liegen, werden „Kreuzungsweg (Konvertiert)“. Die Knoten kommen aus `../knotenpunkte/output/` (`knotenpunkte/build_knotenpunkte.py`, Pfad in `helpers/knotenpunkte.py`): `knotenpunkte_abgabe.gpkg`, die Knotenliste mit den Bewertungen von 2025 und denen der Knotenpunkt-App (`knotenpunkte/merge_bewertungen.py`, Schritt 4 von `2_process_tilda.sh`). Noch nicht bewertete Knoten (`KP_Nichtbetrachten` leer, die neuen Knoten des REN+ vor der Bewertung) zählen mit; nur `KP_Nichtbetrachten = 1` nimmt einen Knoten aus. Fehlt die Datei, bricht der Schritt ab; ist sie älter als `knotenpunkte_gesamt.gpkg` oder das Netz, warnt er.

Dabei bekommen die Werte, die wir in den Datensatz übernehmen, einen Namen mit `_nach_osm`: `tilda_smoothness` heißt `zustand_nach_osm` (Attribut 23 der Leistungsbeschreibung), `tilda_maxspeed` heißt `tempolimit_nach_osm` (`OUTPUT_RENAMES`, Werte unverändert). Alle übrigen Werte aus TILDA behalten `tilda_*`, auch `tilda_smoothness_source`, `tilda_maxspeed_source`, `tilda_maxspeed_day` und `tilda_maxspeed_timed`.

Außerdem setzt der Schritt `fuehr_nr` und `ofm_nr` (Datenstandardnummern, Text; Attribute 13 und 18 der Leistungsbeschreibung) aus den finalen `fuehr`, `verkehrsri` und `ofm` (`helpers/datenstandard.py`, Zuordnung in [REQUIREMENTS.md](REQUIREMENTS.md)).

**Ausgabe**: `output/snapping_converted_bikelanes.fgb`

#### Schritt 4: Aggregation (`start_aggregation.py`)
Aggregiert Segmente nach `element_nr` + `ri` (Fahrtrichtung). Regelbasiert: längster Abschnitt für Führungsform/Bezirk/Material, schlechteste Ausprägung für Breite/Trennstreifen/Tempo unter den Werten mit zusammen mindestens 50 m („[TODO] Breite fehlt“, wenn die Breite auf zusammen mindestens 50 m fehlt, oder wenn kein Segment eine Breite hat, sie auf einem fehlt und die Führungsform der Kante eine braucht); Kreuzungswege zählen außer bei Führungsform und Bezirk nicht. Ein einzelnes Segment folgt denselben Regeln wie eine Kante aus mehreren (Ausnahme: die Breite bei Kanten nur aus Kreuzungswegen, siehe REQUIREMENTS.md). Dazu führt C die Spalten `breite_fuehr`, `trennstreifen_fuehr`, `ofm_fuehr`, `zustand_nach_osm_fuehr` und `tempolimit_nach_osm_fuehr`: derselbe Wert nur über die Segmente mit der Führungsform der Kante (ohne `_anteile`; zusätzlich zu den Spalten ohne Endung, die unverändert bleiben).

Die geltenden Regeln und ihre gewollten Besonderheiten stehen in [REQUIREMENTS.md](REQUIREMENTS.md#aggregation-in-datensatz-c-geltende-regeln). Je Attribut zeigt `<attr>_anteile`, woraus der Wert entsteht, z. B. `86 % 1,50 m (Radweg); 8 % 0,90 m (Radweg); 6 % 2,00 m (nicht gewertet, da Kreuzungsbereich)` (der erste Eintrag ist der Wert der Kante). Ausprägungen unter 1 % der Länge fallen weg, außer dem Wert der Kante; die Liste ergibt dann nicht immer 100 %.

Die Datenstandardnummern `fuehr_nr` und `ofm_nr` übernimmt C nicht aus B, sondern leitet sie am Ende neu aus dem aggregierten `fuehr`, `verkehrsri` und `ofm` ab (nach der Leerung bei „Keine Radinfrastruktur vorhanden“); das Schema tilda hat sie nicht.

Für Netze mit `schema = "tilda"` in der Rust-Konfiguration (`map-matching/config/default.toml`) hat Datensatz C die Attribute mit Namen und Werten wie in TILDA. `category` ist die Kategorie des TILDA-Routings, das Gegenstück zu `fuehr` (Radwege ihre Kategorie aus bikelanes, Straßen `mixedTrafficMotor`, Wege `mixedTrafficFoot`), und wird wie `fuehr` aggregiert: längster Abschnitt, `crossing` nur, wenn es nichts anderes gibt, Stücke ohne Weg zählen mit wie „Keine Radinfrastruktur vorhanden“. Dazu `road`, `oneway`, `traffic_sign`, `surface`, `surface_color`, `separation_left`, `separation_right` (längster Abschnitt), `width` (kleinster Wert), `smoothness` (wie `zustand_nach_osm`) und `maxspeed` (höchstes Tempo, ohne 50-m-Grenze), je mit `<attr>_anteile`; Kreuzungen zählen bei `width`, `smoothness` und `maxspeed` nicht. In Klammern steht `category`. Die Infravelo-Nachbearbeitung entfällt. `start_aggregation.py` erkennt das Schema an der Eingabe (`--schema auto`: ohne `fuehr`, aber mit `routing_category` tilda, sonst infravelo).

**Ausgabe**: `output/aggregated_rvn_final.gpkg`, ein Layer `aggregated_rvn_final` mit beiden Richtungen (`ri`), wie Datensatz B (`helpers/datensatz_c.py` liest auch Dateien mit den zwei Layern `hinrichtung` und `gegenrichtung`)

Die `tilda_*`-Spalten (auch die neuen) fasst die Aggregation je Kante und Richtung als sortierte, mit `;` verbundene Liste der verschiedenen Werte zusammen. `tempolimit_nach_osm` (aus `tilda_maxspeed`) ist ein einzelner Wert ohne Kreuzungswege (außer die Kante besteht nur daraus): höchste Geschwindigkeit unter den Werten mit zusammen mindestens 50 m, ganze km/h. Ebenso `tempolimit_tagsueber_nach_osm` aus `tilda_maxspeed_day`. `tempolimit_zeitweise_nach_osm` aus `tilda_maxspeed_timed` (z. B. `50 (night_and_weekend)`): unter den Werten mit zusammen mindestens 50 m das höchste Tempo, bei gleichem Tempo der größere Teil der Woche (`night_and_weekend` vor `night` vor `weekend` vor `day`); erreicht keiner 50 m, der längste, wenn er länger ist als die Segmente ohne zweites Tempo. `tilda_maxspeed_day` und `tilda_maxspeed_timed` selbst stehen nicht in C. Ebenso `zustand_nach_osm` (aus `tilda_smoothness`, daher ohne Präfix; Fahrqualität mit dem größten Längenanteil, bei gleicher Länge die schlechtere nach der Reihenfolge der TILDA-Werte `excellent` < `good` < `intermediate` < `bad` < `very_bad`). Dazu `zustand_nach_osm_geschaetzt`: „ja“, wenn dieser gewählte Wert nicht in OSM selbst getaggt, sondern aus Oberfläche oder Straße abgeleitet ist (Herkunft `tilda_smoothness_source`), sonst „nein“; leer ohne Wert. Es zählen nur die Segmente mit dem gewählten Wert, nicht alle Segmente der Kante (Details in REQUIREMENTS.md).

#### Schritt 5: Rückmatching (`../ren-network/map_back_to_original.py`) und RVN-Teilnetz

Schritt 1 bis 4 rechnen auf dem Netz des Matchings, standardmäßig `ren_netz_korrigiert.gpkg` (näher an OSM), und schreiben `output/snapping_converted_bikelanes_ren_korrigiert.fgb` (B) und `output/aggregated_rvn_final_ren_korrigiert.gpkg` (C). Schritt 5 legt beide über `element_nr` auf `ren_netz.gpkg`, die Lage, die der Kunde bekommt, und schreibt die gelieferten Namen `output/snapping_converted_bikelanes_ren.fgb` und `output/aggregated_rvn_final_ren.gpkg`; daraus entstehen das RVN-Teilnetz, die GeoJSON-Dateien und die Dateien für TILDA. Verschoben werden nur Zeilen auf Kanten mit Lagekorrektur; alle anderen Zeilen und alle Spalten außer `Länge`, `tilda_link` und `tilda_link_mapillary` bleiben gleich. Schlägt eine Prüfung fehl (Zeilen verloren oder doppelt, Zeile nicht auf ihrer Kante, Abdeckung geändert, Kante des Matching-Netzes ohne Wert), bricht der Schritt ab. Bericht: `output/rueckmatching_ren.json` und `output/rueckmatching_ren_ohne_wert.csv` (jede Kante von `ren_netz.gpkg` ohne Wert in C, mit Grund). Details: [docs/network-pipeline.md](../docs/network-pipeline.md#back-mapping-of-b-and-c-rückmatching).

#### Grünanlagen-Flag (`scripts/flag_gruenanlagen.py`, in Schritt 5)

Nach dem Rückmatching und vor dem RVN-Teilnetz markiert Schritt 5 jede Zeile von B und C des REN+, die durch eine öffentliche Grünanlage führt. In Berliner Grünanlagen (meist geschützt nach Grünanlagengesetz) soll es keine Radinfrastruktur geben, nur „Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)“. Das Flag zeigt nur, welche Kanten betroffen sind: keine Prüfung, keine Änderung an `fuehr` oder anderen Spalten. Regel und Werte stehen in `helpers/gruenanlagen.py`.

Eine Spalte, `in_gruenanlage`: leer, wenn weniger als 50 % der Länge der Zeile in Grünanlagen liegen; sonst die Grünanlagen als „NAME (ID) (WIDMUNG)“, nach Länge sortiert und mit „; “ getrennt, z. B. „Hans-Baluschek-Park - Grünzug (17929) (gewidmet)“. ID ist das Kennzeichen (`kennzeich`) im Geoportal, WIDMUNG der Stand nach Grünanlagengesetz (`gewidmet`, `in Widmung`, `künftige Widmung`, „Widmung ohne Angabe“). So filtert TILDA mit „irgendein Wert“ und zeigt trotzdem, welche Fläche es ist.

In B gilt das je Stück, in C je `element_nr` und `ri` auf der Geometrie der Zeile. Die Flächen werden vorher um 0,5 m nach innen verkleinert, damit eine Kante genau auf einer Flurstücksgrenze nicht zählt; wo sich Flächen überlappen, zählt die Länge einmal. Genannt werden die Flächen mit mindestens 1 m der Zeile, immer aber die mit der größten Länge. Die Flächen sind Flurstücke: Straßen durch und entlang eines Parks sind eigene Flurstücke und liegen deshalb außerhalb; Mittelstreifen mit Grün sind dagegen teils Grünanlagen.

Die Flächen kommen aus `../gruenanlagen/output/gruenanlagen.gpkg` (Grünanlagenbestand des Geoportals Berlin, nur Flächen am REN+). Die Datei liegt bei den Eingangsdaten in S3 und kommt mit `.venv/bin/python data/download_inputs.py`; neu erzeugt wird sie von Hand mit `gruenanlagen/build_gruenanlagen.py` nach einem neuen REN+. Fehlt sie, bricht Schritt 5 mit diesem Hinweis ab. Details und die Wahl der Quelle: [gruenanlagen/README.md](../gruenanlagen/README.md). Das Skript ändert B und C in place und läuft auch einzeln auf einem vorhandenen Ergebnis (`python scripts/flag_gruenanlagen.py [--clip …] [--nur B|C]`).

### 4. Validierung (`run_validation.sh`)

Prüft Datensatz B und C, die Knotenpunkte (Abgabestand) und das Verzeichnis der virtuellen Knotenpunkte. Läuft unabhängig von der Prozessierung, speichert jeden Lauf unter `validation/runs/` und vergleicht beliebige Läufe (`./run_validation.sh diff`). Siehe [validation/README.md](validation/README.md).

## Helper-Module (`helpers/`)
- `globals.py`: Konstanten (CRS, Pfade)
- `district_assignment.py`: Bezirkszuweisung
- `clipping.py`: Regionale Zuschnitte
- `convert_*.py`: Schutzstreifen-Konvertierungslogik
- `datenstandard.py`: Datenstandardnummern `fuehr_nr` und `ofm_nr` (Zuordnung, Ableitung, Abgleich für die Validierung)
