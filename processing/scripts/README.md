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
- **Output**: `output/TILDA-routing/`, mit `--netz ren` ohne RVN-Zuschnitt nach `output/TILDA-routing-ren/`

## 🛤️ Netz-Verarbeitung (REN+ und RVN)

```bash
./process_radnetz.sh
```

`./process_radnetz.sh` bereitet das Zielnetz für das Map-Matching vor.

### REN+ (`--netz ren`, Standard)
Ein Schritt: [`prepare_ren_netz.py`](./prepare_ren_netz.py) übernimmt das REN+ direkt aus der Quelle. Geometrie (inkl. der Lagekorrekturen aus der App Netzanpassungen) und `element_nr` bleiben, wie sie sind; es gibt keine Neuvergabe und keine Detailnetz-Anreicherung. Kanten mit `verkehrsrichtung = G` werden gedreht (der Wert bleibt, `ri = 0` ist die Fahrtrichtung), im korrigierten Netz entfallen Kanten mit `ausgeschlossen = ja`, leere Werte der Netzattribute füllt `fuelle_leer`.

An virtuellen Knotenpunkten wird hier **nicht geteilt**: Das macht allein `netzanpassungen/apply_app_result.py`. Das Skript prüft nur, dass kein aktiver Knoten mitten auf einer Kante liegt, die dort nicht endet, und bricht sonst mit der Knotenliste ab (`--knoten-warnung` an `process_radnetz.sh` meldet nur, zum Testen). Danach prüft es das Ergebnis gegen den Netzvertrag [`helpers/netz_vertrag.py`](../helpers/netz_vertrag.py) (Spalten, eindeutige `element_nr`, `verkehrsrichtung`, Netzattribute, Geometrie, EPSG:25833; Tests: `test_prepare_ren_netz.py`).

- **Input**: `../ren-network/output/ren_netz_korrigiert.gpkg` (Layer `ren_netz`; `--quelle original`: `ren_netz.gpkg`), virtuelle Knotenpunkte über `read_active()` aus [`data/virtuelle_knotenpunkte.py`](../../data/virtuelle_knotenpunkte.py)
- **Output**: `output/ren/ren_netz_details_combined.fgb`

### RVN (`--netz rvn`): vier Schritte

Diese vier Skripte gehören zum alten Weg und laufen nur noch für `--netz rvn` (Ausgabe in `output/rvn/`); das REN+ geht allein über `prepare_ren_netz.py`. Der Zweig wird nicht mehr genutzt (siehe [processing/README.md](../README.md)). Die Pfade stehen in [`helpers/netz.py`](../helpers/netz.py).

### 1. Knotenpunkt-IDs zuweisen
Das [`assign_node_ids.py`](./assign_node_ids.py) gibt den *Verbindungspunkten* aus dem Detailnetz die `Knotenpunkt‐ID` aus `beginnt_bei_vp`/`endet_bei_vp` der Straßenabschnitte. Die Funktion `assign_node_ids_to_points` nutzen auch `ren-network/merge_networks.py` und `knotenpunkte/build_knotenpunkte.py` (per Import, ohne die Ausgabedatei).

- **Input**: `data/Verbindungspunkte im RVN.gpkg`, `data/Berlin Straßenabschnitte.gpkg`
- **Output**: `output/knotenpunkte/knotenpunkte_mit_id.gpkg`

### 2. Virtuelle Knotenpunkte verarbeiten
Die virtuellen Knotenpunkte kommen aus der App Netzanpassungen: `netzanpassungen/apply_app_result.py` schreibt `netzanpassungen/output/virtuelle_knoten.gpkg` (Pfad und Abbruch bei fehlender Datei zentral in [`helpers/virtuelle_knoten.py`](../helpers/virtuelle_knoten.py)); auch die Validierung (`validation/checks/virtuelle_knotenpunkte.py`) lesen sie von dort.

Das [`split_rvn_at_virtual_nodes.py`](./split_rvn_at_virtual_nodes.py) teilt das Berliner Radvorrangsnetz an virtuellen Knotenpunkten auf. Virtuelle Knotenpunkte liegen mitten auf Linien und erfordern eine Aufteilung der betroffenen Linien.

- **Input**: `data/Berlin Radvorrangsnetz.fgb`, virtuelle Knotenpunkte über `read_active()` aus [`data/virtuelle_knotenpunkte.py`](../../data/virtuelle_knotenpunkte.py) (nur `status = aktiv`, Regeln: [VIRTUELLE-KNOTENPUNKTE.md](../../data/VIRTUELLE-KNOTENPUNKTE.md))
- **Output**: `output/rvn/Berlin Radvorrangsnetz_mit_virtuellen-knotenpunkten.fgb`

### 3. Element-Nummern zuweisen
Das [`assign_element_nr_to_rvn.py`](./assign_element_nr_to_rvn.py) fügt jedem Segment im Radvorrangsnetz eine `element_nr` hinzu, die auf den Verbindungspunkten basiert. Das Script berücksichtigt sowohl normale als auch virtuelle Knotenpunkte für die Zuweisung. Die Funktion `assign_element_numbers` nutzt auch `ren-network/merge_networks.py` (per Import).

- **Input**: `output/rvn/Berlin Radvorrangsnetz_mit_virtuellen-knotenpunkten.fgb`, `output/knotenpunkte/knotenpunkte_mit_id.gpkg`, `netzanpassungen/output/virtuelle_knoten.gpkg`
- **Output**: `output/rvn/Berlin Vorrangnetz_with_element_nr.fgb`

### 4. RVN mit Detailnetz anreichern
Das [`enrich_rvn_with_detailnetz.py`](./enrich_rvn_with_detailnetz.py) fügt fehlende Kanten im Detailnetz aus dem RVN hinzu, sodass für jeden Teil des RVN eine Kante im Knoten-Kanten-Modell existiert. Hat das Zielnetz eine Spalte `verkehrsrichtung` (nur das korrigierte REN+ aus der App Netzanpassungen), gilt sie statt der des Detailnetzes.

- **Input**: `output/rvn/Berlin Vorrangnetz_with_element_nr.fgb`, `data/Berlin Straßenabschnitte Detailnetz.fgb`
- **Output**: `output/rvn/vorrangnetz_details_combined_rvn.fgb`

## 🚍 OSM-Daten Integration

### Bushaltestellen am Zielnetz
Das [`prepare_bus_stops.py`](./prepare_bus_stops.py) holt alle `highway=bus_stop`-Knoten in Berlin über die Overpass-API und schneidet sie auf das Zielnetz zu (Abstand höchstens 15 m, `--puffer` ändert das). Beim REN+ ist das Zielnetz `ren_netz.gpkg` aus Schritt 3, also alle Netzquellen gemeinsam. Kommt eine Quelle dazu, genügt ein neuer Lauf von `./1_build_ren_netz.sh`; `execute_processing.sh` ruft das Skript vor der Schutzstreifen-Konvertierung selbst auf.

- **Input**: Overpass-API, danach Cache `data/netzquellen/osm_bushaltestellen.gpkg` (`--neu` lädt erneut), Zielnetz aus `helpers/netz.py`
- **Output**: `output/bus_stops_on_ren.fgb` bzw. mit `--netz rvn` `output/bus_stops_on_rvn.fgb`

## 📤 Export-Scripts

### GeoJSON-Konvertierung
Das [`convert_to_geojson.py`](./convert_to_geojson.py) konvertiert Geodateien (GeoPackage, FlatGeoBuf) in GeoJSON-Format (WGS84).

## ⚡ Verarbeitungsreihenfolge (Zusammenfassung)

Für die vollständige Verarbeitung sollten die Scripts in dieser Reihenfolge ausgeführt werden:

```bash
# 1. Datenvorverarbeitung
../data/download_tilda.sh processing
../.venv/bin/python scripts/prepare_tilda_routing.py --netz ren

# 2. Netz vorbereiten (REN+: ein Schritt, RVN: --netz rvn mit vier Schritten)
./process_radnetz.sh

# 3. Hauptverarbeitung
./execute_processing.sh

# 4. Nachgelagerte Analysen (optional)
python scripts/prepare_bus_stops.py --netz ren

# 5. Export (optional)
python scripts/convert_to_geojson.py
```