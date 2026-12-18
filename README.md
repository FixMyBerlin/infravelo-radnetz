# infraVelo Radnetz

Dieses Projekt hat zum Ziel, bereits verarbeitete Fahrrad-Geodaten aus [TILDA](https://tilda-geo.de/) (basierend auf OpenStreetMap) in das Berliner [Detailnetz](https://gdi.berlin.de/geonetwork/geonetwork/api/records/cf374cd3-d0b8-3e6a-92c3-75e18dd595a1) zu überführen.

## Ordnerstruktur

Jeder Ordner ist für eine Aufgabe zuständig und hat eine eigene README.

- [`processing/`](./processing/README.md) – Pipeline TILDA → Radvorrangnetz: TILDA- und RVN-Aufbereitung, Map-Matching (Rust; daneben das Induktions-Matching in `processing/induction-matching/`), Schutzstreifen-Konvertierung, Overrides, Aggregation, Validierung. Mit eigenen Outputs.
- [`ren-network/`](./ren-network/README.md) – Einheitliches Netz für REN+ aus Radverkehrsnetz, Hauptstraßennetz und Radschnellverbindungen.
- [`knotenpunkte/`](./knotenpunkte/README.md) – Knotenpunkt-Datensatz für alle REN+-Knoten, Abgleich mit der Lieferung 2025, Übergabe an Knotenpunkt-App und ML.
- [`netzanpassungen/`](./netzanpassungen/README.md) – Eingabedatei für die App „Netzanpassungen“ (neue Kanten entlang der Radfernwege, virtuelle Knoten, Korrekturen am REN+) und Anwenden ihrer Einträge (direkt aus ihrer KV-Datenbank).
- [`gruenanlagen/`](./gruenanlagen/README.md) – Öffentliche Grünanlagen am REN+ (Grünanlagenbestand des Geoportals) für das Flag `in_gruenanlage` in Datensatz B und C.
- [`befahrungsbedarf/`](./befahrungsbedarf/README.md) – OSM-Wege am REN+-Netz ohne aktuelle Fotos, die neu befahren werden müssen.
- [`mapillary-abdeckung/`](./mapillary-abdeckung/README.md) – Mapillary-Fotostand mit Fotos ab dem Stichtag 2024-01-01 (eine Datei in S3), Eingabe für den Befahrungsbedarf.
- [`ren-kartierung-tracks/`](./ren-kartierung-tracks/README.md) – Liste der Radwege, die in OSM nur an der Straßen-Mittellinie erfasst sind (TILDA-Datensatz „Radwege an der Mittellinie“ und Editor).
- [`mapping-zuteilung/`](./mapping-zuteilung/README.md) – Aufteilung des REN+-Netzes auf die Mapping-Accounts; die Zuteilung steht in `assignment.csv`, regelmäßig läuft nur das Update.
- [`tilda-pseudo-tags/`](./tilda-pseudo-tags/README.md) – CSV für den TILDA-Pseudo-Tag `infravelo_netz` (welche OSM-Wege zum Radnetz gehören), eingecheckt und von TILDA aus dem Repo geladen.
- [`bearbeitungsstand/`](./bearbeitungsstand/README.md) – Liest aus dem Mapping-Editor, welche Linien erledigt sind; genutzt von den beiden Ordnern darüber.
- [`tilda-qa/`](./tilda-qa/README.md) – QA-Ansichten in TILDA je Lieferung: Bereiche je Netzkante und Referenzwerte zum Stand der Lieferung (SQL-Dateien für tilda-geo `data-schema/`).
- [`osm-cleanup/`](./osm-cleanup/README.md) – Bereinigungen in OSM, je Bereinigung ein Ordner mit README, Regeln und Skripten; zuerst [`oneway-2026-11/`](./osm-cleanup/oneway-2026-11/README.md) (falsche `cycleway:*:oneway=yes`), dann [`sidepath-direction-2026-11/`](./osm-cleanup/sidepath-direction-2026-11/README.md) (separate Radwege mit `-1` oder gegen den Verkehr daneben, Maid-Aufgabenlisten).
- [`data/`](./data/README.md) – Gemeinsame Eingangsdaten (Detailnetz, Radvorrangsnetz, Bezirke, manuelle Listen).

**Virtuelle Knotenpunkte:** Nummern, Anlegen, Löschen und `element_nr` regelt [`data/VIRTUELLE-KNOTENPUNKTE.md`](./data/VIRTUELLE-KNOTENPUNKTE.md). Gilt für alle Repos des Projekts.

## REN+-Netz in einem Befehl

`1_build_ren_netz.sh` baut das REN+-Netz von den Netzquellen bis Schritt 3 und bricht beim ersten Fehler ab (Gesamtbild: [`docs/network-pipeline.md`](./docs/network-pipeline.md)):

```sh
./1_build_ren_netz.sh                       # Einträge der App Netzanpassungen aus der KV-Datenbank, Gebiet berlin
./1_build_ren_netz.sh --export <datei>.json # statt der KV-Datenbank der App-Export „Alle Einträge“
./1_build_ren_netz.sh --gebiet <gebiet>     # anderes Gebiet der App
./1_build_ren_netz.sh --ohne-freigabe       # mit nicht committetem Code bauen: keine Vorprüfung, keine Freigabe, kein Upload
```

| Schritt | Skript | Ergebnis |
|---|---|---|
| 1 | `ren-network/merge_networks.py` | `ren_netz_roh.gpkg`, Knotenvorschläge `virtuelle_knoten_vorschlaege.gpkg` |
| 2 | `netzanpassungen/match_cycle_routes.py` | `ren_netz_auto.gpkg`, `radfernweg_abschnitte.gpkg` |
| – | `netzanpassungen/write_app_input.py` | `netzanpassungen_<gebiet>.json` für die App |
| 3 | `netzanpassungen/apply_app_result.py` | `ren_netz.gpkg` (Kunde), `ren_netz_korrigiert.gpkg` (Matching, Mapping), Kartierung, `virtuelle_knoten.gpkg` |
| – | `data/virtuelle_knotenpunkte.py pruefen` | Prüfung der virtuellen Knoten |

Voraussetzungen: `.env` mit dem Zugang zum S3-Bucket, siehe `.env.example`; `tilda-static-data` als Schwesterordner (Lieferung 2025); für die Freigabe außerdem `infravelo-apps` als Schwesterordner und `bun`.

### Gemeinsame Daten in S3

Was mehrere brauchen und nicht ins Repo gehört, liegt in einem privaten, versionierten S3-Bucket ([`data/s3_store.py`](./data/s3_store.py)). Die Skripte laden und speichern alles selbst.

| Ordner im Bucket | Inhalt | Welche Version gilt | Wer schreibt |
|---|---|---|---|
| `statisch/` | Eingangsdaten ([data/README.md](./data/README.md#eingangsdaten-aus-s3)) | `data/inputs.json` in Git | `data/download_inputs.py --upload` |
| `generiert/<gebiet>/` | freigegebener Stand: Eingabedatei der App Netzanpassungen, Knotendatei der Knotenpunkt-App, Konfliktliste | `manifest.json` daneben | nur die Freigabe am Ende von `1_build_ren_netz.sh` |

In `generiert/` liegt immer genau ein vollständiger, freigegebener Stand. Zwischenstände bleiben auf dem eigenen Rechner. Frühere Stände hebt die Versionierung des Buckets auf. Vor der Freigabe nennt das Skript, was noch offen ist, und fragt nach ([docs/network-pipeline.md](./docs/network-pipeline.md#open-points-before-a-release)).

### Ausgaben für TILDA und die Mapper: nur von Hand

Maske, Zuteilung (Gebiete und Kanten je Mapper) und die Kartierungs-Tracks baut `1_build_ren_netz.sh` nicht. Sie laufen nur auf Anweisung, mit einem eigenen Skript auf dem Ergebnis von Schritt 3:

```sh
./build_mapper_outputs.sh
```

| Skript | Ergebnis |
|---|---|
| `ren-network/create_mask.py` | Maske |
| `mapping-zuteilung/update_assignment.py` | Zuteilung |
| `ren-kartierung-tracks/build_kartierung_tracks.py` | Kartierungs-Tracks (Radwege an der Mittellinie) |

Voraussetzungen: ein Lauf von `1_build_ren_netz.sh` und der TILDA-Export der Prozessierung (`data/download_tilda.sh processing`, für die Kartierungs-Tracks). Der Befahrungsbedarf gehört nicht hierher: Er braucht Datensatz B und läuft als Schritt 8 von `processing/2_process_tilda.sh` ([befahrungsbedarf/README.md](./befahrungsbedarf/README.md#turnus)). Ändert die Zuteilung `mapping-zuteilung/assignment.csv`, die Datei committen. Das Skript schreibt nur in dieses Repo. Das Hochladen nach tilda-static-data und TILDA bleibt ein eigener Schritt von Hand (`bearbeitungsstand/4_publish_bearbeitungsstand.sh`, `processing/3_publish_ergebnisse_tilda.sh`).

## Setup

Python-Abhängigkeiten werden in einem gemeinsamen virtuellen Environment im Projekt-Root installiert:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Für das Map-Matching wird zusätzlich Rust (`cargo`) benötigt.

## Schnellstart

```sh
# Komplette Verarbeitung mit den neusten TILDA-Daten, nach 1_build_ren_netz.sh (Details in processing/README.md)
processing/2_process_tilda.sh

# Nur die TILDA-Exporte laden (Region infravelo, für Prozessierung, Befahrungsbedarf und Kartierungs-Tracks)
data/download_tilda.sh processing

# Eingangsdaten aus dem gemeinsamen S3-Bucket (Zugang in .env, siehe .env.example; läuft auch zu Beginn von merge_networks.py)
python data/download_inputs.py

# Freigegebenen Stand für die Apps laden (nach netzanpassungen/output/released/)
python netzanpassungen/shared_release.py

# REN+-Netz: Schritt 1 Rohnetz, Schritt 2 Radfernwege zuordnen, App-Eingabe, Schritt 3 App-Ergebnis (docs/network-pipeline.md)
python ren-network/merge_networks.py
python netzanpassungen/match_cycle_routes.py
python netzanpassungen/write_app_input.py   # Datei für die App Netzanpassungen hochladen

# Bearbeitungsstand der Mapper nach TILDA (Zuteilung und Mittellinien-Radwege, Upload nach production)
bearbeitungsstand/4_publish_bearbeitungsstand.sh

# Export der App Netzanpassungen einlesen: ren_netz.gpkg (Kunde), ren_netz_korrigiert.gpkg (Matching, Mapping) und die virtuellen Knoten (netzanpassungen/output/virtuelle_knoten.gpkg); vor processing/ und knotenpunkte/
python netzanpassungen/apply_app_result.py <export-alle-eintraege>.json   # oder --ohne-export

# Knotenpunkte erzeugen
python knotenpunkte/download_lsa.py && python knotenpunkte/build_knotenpunkte.py
```

## Stand 2025 (Radvorrangnetz)

Die Verarbeitung von 2025 mit dem Python-Matching und -Snapping ist im Tag `rvn-final-state` archiviert:

```sh
git worktree add ../radnetz-rvn-2025 rvn-final-state
```

## Lizenzen

Der Quellcode der Verarbeitungsskripte steht unter der AGPL-3.0-Lizenz. Details findest du in der Datei [LICENSE](./LICENSE).

Die verwendeten Roh-Geodaten sind pro Datei lizenziert, siehe [data/LIZENZEN.md](./data/LIZENZEN.md) (Deutsch).

Die durch die Skripte erzeugten Geodaten sind in [processing/output/LIZENZEN.md](./processing/output/LIZENZEN.md) (Deutsch) beschrieben. Die erzeugten Dateien sind nicht im Repository enthalten, lassen sich aber aus den Rohdaten reproduzieren.
