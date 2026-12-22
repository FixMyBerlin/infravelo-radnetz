# Scripts Ordner

Diese Scripts sind vorbereitende Schritte vor der Prozessierung, aber teilweise unabhängig von dieser. Die folgende Beschreibung ordnet die Scripts in der korrekten Verarbeitungsreihenfolge und zeigt deren Abhängigkeiten.

Alle Aufrufe erfolgen aus `processing/` heraus, mit aktiviertem `.venv` aus dem Projekt-Root. Pfade wie `data/` und `output/` sind relativ zu `processing/`.

## 📁 Datenvorverarbeitung (Unabhängig)

### TILDA-Daten laden
```bash
../data/download_tilda.sh processing
```
Lädt die TILDA-Exporte nach `data-raw-tilda/` und `data/TILDA Routing Berlin.gpkg`.

### TILDA-Routing-Netz vorbereiten
Das [`prepare_tilda_routing.py`](./prepare_tilda_routing.py) verknüpft `routing` mit den Attributen aus `bikelanes`/`roads`/`roadsPathClasses`, teilt die Wege an gemeinsamen Stützpunkten, behält nur das zusammenhängende Hauptnetz und übersetzt die TILDA-Attribute in RVN-Attribute (`translate_tilda_attributes`, Mapping-Regeln im selben Skript). Siehe [Workdoc](../map-matching/docs/tilda-routing.md).

- **Input**: `data/TILDA Routing Berlin.gpkg`, `data-raw-tilda/*.fgb`
- **Output**: `output/TILDA-routing-ren/` (ganz Berlin)

## 🛤️ Netz-Verarbeitung (REN+)

```bash
./process_radnetz.sh
```

`./process_radnetz.sh` bereitet das Zielnetz für das Map-Matching vor.

### REN+
Ein Schritt: [`prepare_ren_netz.py`](./prepare_ren_netz.py) übernimmt das REN+ direkt aus der Quelle. Geometrie (inkl. der Lagekorrekturen aus der App Netzanpassungen) und `element_nr` bleiben, wie sie sind; es gibt keine Neuvergabe und keine Detailnetz-Anreicherung. Kanten mit `verkehrsrichtung = G` werden gedreht (der Wert bleibt, `ri = 0` ist die Fahrtrichtung), im korrigierten Netz entfallen Kanten mit `ausgeschlossen = ja`, leere Werte der Netzattribute füllt `fuelle_leer`.

An virtuellen Knotenpunkten wird hier **nicht geteilt**: Das macht allein `netzanpassungen/apply_app_result.py`. Das Skript prüft nur, dass kein aktiver Knoten mitten auf einer Kante liegt, die dort nicht endet, und bricht sonst mit der Knotenliste ab (`--knoten-warnung` an `process_radnetz.sh` meldet nur, zum Testen). Danach prüft es das Ergebnis gegen den Netzvertrag [`helpers/netz_vertrag.py`](../helpers/netz_vertrag.py) (Spalten, eindeutige `element_nr`, `verkehrsrichtung`, Netzattribute, Geometrie, EPSG:25833; Tests: `test_prepare_ren_netz.py`).

- **Input**: `../ren-network/output/ren_netz_korrigiert.gpkg` (Layer `ren_netz`; `--quelle original`: `ren_netz.gpkg`), virtuelle Knotenpunkte über `read_active()` aus [`data/virtuelle_knotenpunkte.py`](../../data/virtuelle_knotenpunkte.py)
- **Output**: `output/ren/ren_netz_details_combined.fgb`

### RVN
Das Radvorrangnetz wird nicht separat vorbereitet: Es ist ein Teilnetz des REN+-Ergebnisses, das [`export_rvn_teilnetz.py`](./export_rvn_teilnetz.py) am Ende von `execute_processing.sh` filtert (`radverkehrsnetz = Radvorrangnetz`). Die Funktionen `assign_node_ids_to_points` und `assign_element_numbers`, die `ren-network/merge_networks.py` und `knotenpunkte/build_knotenpunkte.py` brauchen, liegen in [`helpers/knoten_ids.py`](../helpers/knoten_ids.py).

## 🚍 OSM-Daten Integration

### Bushaltestellen am Zielnetz
Das [`prepare_bus_stops.py`](./prepare_bus_stops.py) holt alle `highway=bus_stop`-Knoten in Berlin über die Overpass-API und schneidet sie auf das Zielnetz zu (Abstand höchstens 15 m, `--puffer` ändert das). Beim REN+ ist das Zielnetz `ren_netz.gpkg` aus Schritt 3, also alle Netzquellen gemeinsam. Kommt eine Quelle dazu, genügt ein neuer Lauf von `./1_build_ren_netz.sh`; `execute_processing.sh` ruft das Skript vor der Schutzstreifen-Konvertierung selbst auf.

- **Input**: Overpass-API, danach Cache `data/netzquellen/osm_bushaltestellen.gpkg` (`--neu` lädt erneut), Zielnetz aus `helpers/netz.py`
- **Output**: `output/bus_stops_on_ren.fgb`

## 🌳 Grünanlagen-Flag
[`flag_gruenanlagen.py`](./flag_gruenanlagen.py) ergänzt in Schritt 5 von `execute_processing.sh`, nach dem Rückmatching, die Spalte `in_gruenanlage` („NAME (ID) (WIDMUNG)“ der Grünanlage, sonst leer) an Datensatz B und C des REN+; das RVN-Teilnetz übernimmt sie. Regel in [`helpers/gruenanlagen.py`](../helpers/gruenanlagen.py), Flächen aus `gruenanlagen/build_gruenanlagen.py` (siehe [../README.md](../README.md#grünanlagen-flag-scriptsflag_gruenanlagenpy-in-schritt-5)).

## 📤 Export-Scripts

### GeoJSON-Konvertierung
Das [`convert_to_geojson.py`](./convert_to_geojson.py) konvertiert Geodateien (GeoPackage, FlatGeoBuf) in GeoJSON-Format (WGS84).

## ⚡ Verarbeitungsreihenfolge (Zusammenfassung)

Für die vollständige Verarbeitung sollten die Scripts in dieser Reihenfolge ausgeführt werden:

```bash
# 1. Datenvorverarbeitung
../data/download_tilda.sh processing
../.venv/bin/python scripts/prepare_tilda_routing.py

# 2. Netz vorbereiten (REN+, ein Schritt)
./process_radnetz.sh

# 3. Bewertungen der Knotenpunkt-App übernehmen
../.venv/bin/python ../knotenpunkte/merge_bewertungen.py

# 4. Hauptverarbeitung
./execute_processing.sh

# 5. Export (REN+ und RVN-Teilnetz)
../.venv/bin/python scripts/convert_to_geojson.py

# 6. Validierung
./run_validation.sh

# 7. Befahrungsbedarf
../.venv/bin/python ../befahrungsbedarf/download_pruefliste.py
../.venv/bin/python ../befahrungsbedarf/build.py
```

`2_process_tilda.sh` führt alles in dieser Reihenfolge aus.

## Lieferungen vergleichen

[`diff_deliveries.py`](./diff_deliveries.py) vergleicht zwei GeoJSON-Stände eines Datensatzes geometrisch, ohne Datenbank, und schreibt die Unterschiede als GeoJSON. Läuft nur von Hand, Aufruf im Kopf des Skripts.
