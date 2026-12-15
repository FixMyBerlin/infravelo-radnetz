# Data

## Eingabedaten (manuell gepflegt/updated)

Diese Dateien werden nicht von Skripten generiert und müssen manuell aktualisiert werden:

- `Berlin Radvorrangsnetz.fgb` – Gefilterte Geodaten des Radnetzes Berlin, enthält nur Kanten des Radvorrangsnetzes.
- `Berlin Bezirke.gpkg` – Bezirksgrenzen von Berlin zur räumlichen Filterung und Analyse. Die führende Tabelle der Bezirke: Neben der Geometrie stehen `gem`, `bezirksnummer` (zweistellig wie `Bezirksnummer` in Datensatz B und C), `namgem` (Name) und die Abgabe des Bezirks, `abgabe_nr` (2 oder 3) und `abgabe` (Name, z. B. „Abgabe 2: Süd und West“). Code liest sie über `processing/helpers/bezirke.py` (Python) bzw. `osm-cleanup/qa-tools/lib/districts.ts`; `bearbeitungsstand/tagesstand/tagesstand.py` liest sie mit `sqlite3`, damit es ohne Abhängigkeiten läuft; `processing/test_bezirke.py` meldet eigene Bezirkslisten im Code. Bezirk einer anderen Abgabe zuordnen: Zeile hier ändern (QGIS), dann `data/build_district_extensions.py` laufen lassen. Abgabe 1 ist das Radvorrangnetz, ein Filter auf `radverkehrsnetz`, keine Bezirke.
- `Berlin Straßenabschnitte.gpkg` – Straßenabschnitte aus dem Detailnetz Berlin als GeoPackage.
- `Berlin Straßenabschnitte Detailnetz.fgb` – Straßenabschnitte aus dem Detailnetz Berlin als FlatGeobuf.
- `Berlin_Gebiet_Norden.gpkg` – Gebietsgrenze für die Verarbeitung der nördlichen Bezirke von Berlin.
- `Berlin_Gebiet_Süden.gpkg` – Gebietsgrenze für die Verarbeitung der südlichen Bezirke von Berlin.
- `Bezirk Neukölln Grenze.fgb` – Bezirksgrenze von Neukölln für gezielte Testverarbeitung.
- `Berlin Bezirke Zusatzflächen.gpkg` – erzeugt, siehe [Zusatzflächen der Bezirke](#zusatzflächen-der-bezirke).
- `Verbindungspunkte im RVN.gpkg` – Verbindungspunkte aus dem Radvorrangnetz/Detailnetz zur Netzwerkanalyse.
- Die 53 virtuellen Knotenpunkte der Lieferung 2025 (Nummern `0001`–`0053`) liegen nicht mehr hier: Die App Netzanpassungen hat sie einmalig als Einträge übernommen, die Pipeline liest sie aus ihrer KV-Datenbank (`read_registry()` in `virtuelle_knotenpunkte.py`). Die Lieferung ist Archiv in [`netzanpassungen/one_time_import/2025/Virtuelle-Knotenpunkte.gpkg`](../netzanpassungen/one_time_import/2025/Virtuelle-Knotenpunkte.gpkg). Neue virtuelle Knoten entstehen nur in der App; Schritt 3 schreibt alle zusammen nach `netzanpassungen/output/virtuelle_knoten.gpkg`. Regeln: [VIRTUELLE-KNOTENPUNKTE.md](./VIRTUELLE-KNOTENPUNKTE.md). Die Zuordnung der alten `V…`-Kennungen (Spalte `id_rvn_2025`) steht in `virtuelle_knotenpunkte_alt_neu.csv`.
- `OSM-highway=bus_stop.geojson` – Bushaltestellen aus OpenStreetMap für Konvertierungen von Schutzstreifen.
- `Stop-Positions-Bus-OSM.fgb` – Bushaltestellen-Positionen aus OpenStreetMap als FlatGeobuf.

## Zusatzflächen der Bezirke

`Berlin Bezirke Zusatzflächen.gpkg` (eingecheckt) ist der Ring von 10 km um Berlin, aufgeteilt auf die Bezirke: Jeder Punkt des Rings gehört zu dem Bezirk, dessen Stück der Berliner Grenze am nächsten liegt. Die Datei enthält nur diese Flächen außerhalb Berlins (dieselben Spalten wie `Berlin Bezirke.gpkg`, eine Zeile je Bezirk mit Außengrenze), nicht die Bezirke selbst; innerhalb Berlins gilt `Berlin Bezirke.gpkg`. Zusammen mit den amtlichen Bezirken überlappen sich die Flächen nicht, lassen keine Lücken und bilden je Bezirk eine zusammenhängende Fläche.

Kanten und Knoten außerhalb der amtlichen Bezirksgrenzen (z. B. in der App gezeichnete Kanten am Mauerradweg) bekommen damit trotzdem eine Bezirksnummer. Das Feld `<Bezirksfeld>_hinweis` (`bezirksnummer_hinweis` im REN+, `Bezirksnummer_hinweis` in Knoten, virtuellen Knoten und den Datensätzen B und C) sagt dann, wie weit sie außerhalb liegen: bei Kanten ab 10 % Länge und Anteil, z. B. „außerhalb der Bezirksgrenze (5,1 km, 99 %)“, bei Knoten der Abstand, z. B. „außerhalb der Bezirksgrenze (120 m)“. Umgesetzt in `processing/helpers/district_assignment.py`; Nutzer: `ren-network/merge_networks.py` (auch für Schritt 2 und 3), `netzanpassungen/apply_app_result.py` (`virtuelle_knoten.gpkg`), `processing/start_aggregation.py`, `processing/start_bikelane_conversion.py` (Datensatz B: Abschnitte außerhalb bekommen Bezirk und Hinweis ihrer Kantenrichtung wie in C), `knotenpunkte/build_knotenpunkte.py`.

Neu erzeugen, wenn sich `Berlin Bezirke.gpkg` ändert:

```bash
.venv/bin/python data/build_district_extensions.py
```

## TILDA-Routing-Netz

- `TILDA Routing Berlin.gpkg` – Routingfähiges TILDA-Netz (Tabelle `routing`), Export `https://tilda-geo.de/api/export/infravelo/routing?format=gpkg`. Laden mit `data/download_tilda.sh processing`, zusammen mit `processing/data-raw-tilda/`; die Datenstände stehen in `processing/data-raw-tilda/tilda_export.json`. Details: [Workdoc](../processing/map-matching/docs/tilda-routing.md).

Für Lizenzen, siehe [LIZENZEN.md](./LIZENZEN.md)

# Data Modifiers

Wir verwenden manuell gepflegte Listen von OpenStreetMap-Way-IDs, die das endgültige Datenset verändern.

* `exclude_ways.txt` enthält in jeder Zeile eine OSM-Way-ID, die aus dem finalen Datensatz **entfernt** werden soll.
* `include_ways.txt` enthält in jeder Zeile eine OSM-Way-ID, die dem finalen Datensatz **hinzugefügt** werden soll.
- `override_ways.gpkg` – GeoPackage mit räumlichen Override-Geometrien zur gezielten Überschreibung von Attributen nach dem Snapping.
- `override_ways.txt` – Textdatei mit Text-Overrides im Format `tilda_id|element_nr|ri|attributes_json` für attributbasierte Überschreibungen.

## Eingangsdaten aus S3

Einige Eingangsdaten liegen nicht im Repo und werden auch von keinem Skript aus ihrer Quelle geladen. Damit alle mit denselben Dateien rechnen, liegen sie im gemeinsamen S3-Bucket unter `statisch/`, mit demselben Pfad wie im Repo. Der Zugang steht in der lokalen `.env` (siehe `.env.example`).

```bash
.venv/bin/python data/download_inputs.py
```

- `ren-network/merge_networks.py` und `netzanpassungen/write_app_input.py` rufen das zu Beginn jedes Laufs auf.
- `INPUT_FILES` im Skript nennt die Dateien. `data/netzquellen/knotenpunkte_2025.geojson` (Knoten der Lieferung 2025, für `knotenpunkte/build_knotenpunkte.py`) ist eine Kopie von `knotenpunkte_mit_id_und_bezirken.geojson` aus `tilda-static-data`, `region-infravelo/infravelo-datensatz-knoten-fortlaufend`.
- [`inputs.json`](./inputs.json) (eingecheckt) hält Größe, SHA-256 und S3-Version jeder Datei fest. Geladen wird nur, was lokal fehlt oder davon abweicht; stimmen alle Dateien, läuft das Skript auch ohne Netz und ohne Zugang. So sieht man im Diff, wann sich Eingangsdaten geändert haben, und ein älterer Commit bekommt seine damaligen Dateien.

Eine Eingangsdatei ersetzen oder hinzufügen:

1. Die Datei lokal an ihren Platz legen. Eine neue Datei in `INPUT_FILES` eintragen und ihren Pfad in die `.gitignore` des obersten Ordners schreiben (`data/.gitignore`, `mapping-zuteilung/.gitignore`, `gruenanlagen/.gitignore`). Jede `.gitignore` nennt ihre Dateien einzeln, ohne Muster. So zeigt `git status` jede lokale Datei, die weder eingecheckt noch in S3 noch eine bekannte Ausgabe ist.
2. `.venv/bin/python data/download_inputs.py --upload <pfad>` lädt sie hoch und schreibt `inputs.json`.
3. `inputs.json` committen. Erst damit gilt die neue Datei für die anderen.

`gruenanlagen.gpkg` erzeugt ein Skript aus dem Geoportal (WFS, live) und dem REN+; jeder neue Lauf ändert die Prüfsumme. Damit die Prozessierung bei allen mit denselben Flächen rechnet, liegt das Ergebnis trotzdem in S3. Neu erzeugen heißt: `gruenanlagen/build_gruenanlagen.py`, dann Schritt 2 und 3 oben.

Der Mapillary-Fotostand (`mapillary_sequenzen.fgb`) liegt in S3, obwohl ein Skript ihn erzeugt: Er soll bei allen gleich sein und nur alle 2 Monate neu entstehen. `download_sequences.py` lädt einen neuen Stand selbst hoch. Ihn lädt nur der Befahrungsbedarf (`download_inputs.py --mapillary`), nicht die Netz-Pipeline, siehe [mapillary-abdeckung/README.md](../mapillary-abdeckung/README.md#fotostand-erneuern).

Nicht in S3, weil ein Skript sie lädt: die TILDA-Exporte (`data/download_tilda.sh processing`) und die Ampeln (`knotenpunkte/download_lsa.py`).
