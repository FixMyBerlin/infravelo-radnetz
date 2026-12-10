# Netzanpassungen

Die Skripte hier gehören zur App „Netzanpassungen“ (Repo [infravelo-apps](https://github.com/FixMyBerlin/infravelo-apps), Ordner `netzanpassungen/`) und bilden **Schritt 2, die App-Eingabe und Schritt 3** der Pipeline. Gesamtbild und Regeln: [`docs/network-pipeline.md`](../docs/network-pipeline.md), das Format der App-Einträge (Korrekturen, Zuordnungen) und der Exporte: [README der App](https://github.com/FixMyBerlin/infravelo-apps/blob/main/netzanpassungen/README.md#storage) im Repo infravelo-apps. Alles in einem Befehl: `./1_build_ren_netz.sh` im Repo-Root.

**Grundsatz:** Die Eingabe der App enthält nur Rohdaten und das, was automatisch berechnet wird. Alle Handarbeit (Zuordnungen der Radfernwege, neue Kanten, virtuelle Knoten, Lagekorrekturen, Richtung, Fahrbahn, Ausschluss) liegt ausschließlich in der KV-Datenbank der App und wird dort auf diese Eingabe gelegt. Deshalb darf die Eingabedatei jederzeit neu erzeugt und hochgeladen werden. Schritt 3 schreibt das Ergebnis nur nach `output/`, nie nach `data/`.

```bash
python ren-network/merge_networks.py                  # Schritt 1 (nur bei geänderten Quellen): ren_netz_roh.gpkg
python netzanpassungen/match_cycle_routes.py              # Schritt 2: ren_netz_auto.gpkg, radfernweg_abschnitte.gpkg
python netzanpassungen/write_app_input.py             # App-Eingabe, ganz Berlin
python netzanpassungen/write_app_input.py --bezirk Neukölln
python netzanpassungen/apply_app_result.py                # Schritt 3: Einträge direkt aus der KV-Datenbank (Gebiet berlin)
python netzanpassungen/apply_app_result.py --gebiet neukoelln
python netzanpassungen/apply_app_result.py --export <export-alle-eintraege>.json   # Rückfall: Export der App
python netzanpassungen/apply_app_result.py --ohne-export                  # Schritt 3 ohne Handarbeit
python netzanpassungen/kv_entries.py berlin --out eintraege.json         # nur lesen, wie der App-Export speichern
python netzanpassungen/check_parallel_edges.py         # warns about edges lying on each other: ren-network/output/parallele_kanten.csv
python netzanpassungen/test_match_cycle_routes.py         # Selbsttests
python netzanpassungen/test_apply_app_result.py
python netzanpassungen/test_kv_entries.py
python netzanpassungen/test_write_app_input.py
python netzanpassungen/test_check_parallel_edges.py
```

| Skript (bisher) | Aufgabe |
|---|---|
| `match_cycle_routes.py` (neu) | Schritt 2: Radfernwege automatisch auf Rohnetz und Detailnetz legen, in Abschnitte zerlegen |
| `write_app_input.py` (`export_app_daten.py`) | schreibt `netzanpassungen_<gebiet>.json` für die App |
| `apply_app_result.py` (`import_app_export.py`) | Schritt 3: Einträge der App auf `ren_netz_auto.gpkg` anwenden, Ergebnisnetze, Kartierung und `virtuelle_knoten.gpkg` schreiben |
| `check_parallel_edges.py` (neu) | warns about pairs of edges in `ren_netz.gpkg` that lie on each other, with a likely cause per pair (`parallele_kanten.csv`); last step of `1_build_ren_netz.sh`, never stops it |
| `kv_entries.py` (neu) | liest alle Einträge eines Gebiets aus der KV-Datenbank der App (nur lesend, Zugang aus `.env`: `VITE_KV_BASE_URL`, `VITE_KV_PROJECT`, `VITE_KV_API_KEY`, siehe `.env.example`) |

## Schritt 2: Radfernwege zuordnen

`match_cycle_routes.py` liest `ren-network/output/ren_netz_roh.gpkg`, das Detailnetz und `data/netzquellen/touristisches_radnetz.gpkg` (GPS-Linien von 8 Routen). Eine Kante gehört zur Route, wenn mindestens **60 %** ihrer Länge höchstens **20 m** von der Route entfernt liegen **und** die Route dort **unter 45°** parallel läuft (Stützpunkte alle 5 m, Richtung über ±8 m). Der Winkel hält Querstraßen an Kreuzungen draußen. Kanten ab 40 % sind Kandidaten für die App. Hausdorff und das 95. Perzentil sind Kennzahlen je Abschnitt, kein Kriterium. Begründung der Werte: Abschnitt „Assignment rule“ in [`docs/network-pipeline.md`](../docs/network-pipeline.md). Die Werte stehen oben in `match_cycle_routes.py`.

- REN+-Kanten bekommen `routen_fernradweg` und `routen_quelle = auto`.
- Detailnetzkanten, die noch nicht im REN+ sind (z. B. Markgrafenstraße), kommen als Zeilen ins Netz (`quelle = detailnetz_radfernweg`, `grund_aufnahme = radfernweg`), wenn nicht schon eine zugeordnete REN+-Kante dieselbe Strecke trägt (höchstens die Hälfte der Strecke darf schon von REN+ abgedeckt sein). Autobahnen und Zubringer (`AUBA`/`AUTO`) bleiben draußen.
- Jede Route wird **lückenlos** in Abschnitte zerlegt: `auf_ren` (auf REN+-Kanten), `aufgenommen` (auf aufgenommenen Detailnetzkanten) oder `luecke` (keine eindeutige Kante). Abschnitte enden, wo die Kantenmenge wechselt; Stücke unter 25 m gleichen Zustands, Lücken unter 20 m und Stücke unter 5 m gehen im Nachbarn auf. Die Id ist fest: `<route-slug>@<von_m>-<bis_m>` (ganze Meter entlang der Route), bei gleichen Eingangsdaten in jedem Lauf gleich.

Ausgabe in `netzanpassungen/output/` (nicht versioniert):

- `ren_netz_auto.gpkg` (Layer `ren_netz`): das Rohnetz plus `verkehrsrichtung` (B/R/G per `element_nr` aus dem Detailnetz), `quelle` (`radnetz` | `detailnetz_radfernweg`), `grund_aufnahme`, `routen_fernradweg` (mehrere Routen mit `; `), `routen_quelle` und die aufgenommenen Detailnetzkanten
- `radfernweg_abschnitte.gpkg` (Layer `radfernweg_abschnitte`): `id`, `radfernweg`, `station_von_m`, `station_bis_m`, `laenge_m`, `zustand`, `kanten` und `kandidaten` (Kanten-Schlüssel der App mit `|` getrennt: `ren:<ref>`, `detailnetz:<ref>`), `hausdorff_m` und `p95_m` (Abstand vom Abschnitt zu seinen Kanten, einseitig; bei `luecke` leer)

Der Schlüssel `ref` ist der der App (`line_refs` in `write_app_input.py`, entspricht `lineRefs` in `model.ts`): die `element_nr`, ab der zweiten Linie derselben Nummer `#2`, ...; gezählt wird in der Reihenfolge der Datei (REN+: `ren_netz_auto.gpkg`, Detailnetz: jüngste `.fgb`). Mit `--bezirk` kann sich diese Zählung für Nummern mit mehreren Linien gegenüber ganz Berlin verschieben.

## App-Eingabe

`write_app_input.py` schreibt die Eingabedatei der App. Die Datei enthält nur Rohdaten und das Ergebnis von Schritt 2. Der Kopf `ren_netz_stand` hält `datei`, `datum` und `sha256` von `ren_netz_auto.gpkg`, auf dem die Korrekturen der App beruhen.

| Datei | Inhalt |
|---|---|
| `data/Berlin Straßenabschnitte Detailnetz*.fgb` | Detailnetzkanten, jüngster Stand wie in `merge_networks.py` |
| `netzanpassungen/output/ren_netz_auto.gpkg`, `radfernweg_abschnitte.gpkg` | Ergebnis von Schritt 2 |
| KV-Datenbank der App (`read_registry()`, `VITE_KV_*` in `.env`) | die 53 virtuellen Knoten von 2025: nur um an ihnen keinen Knotenvorschlag zu machen; sie stehen nicht in der Datei |
| `ren-network/output/virtuelle_knoten_vorschlaege.gpkg` | Knotenvorschläge von Schritt 1 |
| `data/netzquellen/touristisches_radnetz.gpkg` | Radfernwege, aus dem Drive (`data/download_inputs.py`, läuft zu Beginn) |
| `data/netzquellen/radverkehrsnetz_<Stand>.gpkg` (`RADVERKEHRSNETZ_STAND`), `hauptstrassennetz.gpkg`, `radschnellverbindungen.gpkg`, `data/Berlin Verbindungspunkte Detailnetz.fgb` | Quellnetze für `quellnetze`, gelesen wie in Schritt 1 (`merge_networks.py`) |
| `data/Berlin Bezirke.gpkg` | nur mit `--bezirk` |

Ausgabe in `netzanpassungen/output/`:

- `netzanpassungen_<gebiet>.json`: Schema `netzanpassungen-app/v1`, WGS84 mit 7 Nachkommastellen, FeatureCollections:
  - `detailnetz`: `element_nr`, `beginnt_bei_vp`, `endet_bei_vp`, `strassenname`, `verkehrsebene`, `okstra_id`
  - `knoten`: Detailnetzknoten (`id`, `ist_virtuell` = 0) aus den Kantenenden; die Knotenvorschläge von Schritt 1 (`ist_virtuell` = 1, `id` = `P<x>-<y>`, `vorschlag` = true, `art` = `on_edge` | `junction` | `dead_end`, `traeger_element_nr` und `station_m`: eine Kante, die dort endet). Virtuelle Knoten stehen sonst nicht in der Datei: Die App ist ihre Quelle und gibt ihre Nummern, auch den 53 von 2025, die sie einmalig als Einträge übernommen hat (`herkunft: rvn_2025`, siehe [`one_time_import/`](./one_time_import/README.md); die 53 als `knoten` mit `id_rvn_2025` gibt es nicht mehr; `alte_id`, `app_eintrag` und `virtuelle_knoten_geloescht` gibt es nicht mehr).
  - `ren_netz`: `element_nr`, `von_knoten`, `bis_knoten` (als Text; an den 53 von 2025 deren Nummer, an Knotenvorschlägen die Vorschlags-Id), `radverkehrsnetz`, `strassenname`, `verkehrsrichtung` (B beide Richtungen, R nur in Linienrichtung, G nur dagegen), und die optionalen Felder `routen_fernradweg`, `routen_quelle` (`auto` oder leer), `quelle` (`radnetz` | `detailnetz_radfernweg`). MultiLineStrings sind in Teile zerlegt. Die Datei ist das ganze Netz aus Schritt 2, nicht nur die Kartierung.
  - `radfernwege`: `name`
  - `radfernweg_abschnitte`: die Abschnitte von Schritt 2 mit Listen in `kanten` und `kandidaten`
  - `luecken`: die Abschnitte mit `zustand = luecke` ab 20 m Länge (Arbeitsliste der App), mit `id` (= Abschnitts-Id), `name` und `laenge_m`. Der Abgleich ist nicht mehr „10 m um irgendeine Kante“ (bisher `find_gaps`), sondern die Zuordnungsregel von Schritt 2.
  - `quellnetze` (optional, ältere Dateien haben die Ebene nicht): die Linien der drei Quellnetze, so wie Schritt 1 sie zusammenführt: nach dem Autobahn-Filter und den berechneten `element_nr`, vor dem Zusammenlegen (`load_sources`, `remove_motorways`, `assign_missing_element_nr` aus `merge_networks.py`). Felder: `netz` (`radverkehrsnetz` | `hauptstrassennetz` | `radschnellverbindungen`), `element_nr` (leer, wo Schritt 1 keine berechnen kann), `radverkehrsnetz` (nur im Radverkehrsnetz), `strassenname` (nur im Hauptstraßennetz). Ein LineString je Feature, auf 0,5 m vereinfacht. Die App zeigt sie auf Wunsch, um zu sehen, aus welchen Linien eine REN+-Kante entstanden ist. Berlin 2026-12-09: 24.504 Linien, 7,0 MB (gzip 1,0 MB).
  - `knoten_vorschlaege` (Test): Punkte, an denen ein Radfernweg eine Detailnetzkante kreuzt, mindestens 15 m von jedem Knoten entfernt (Kreuzungen auf derselben Kante unter 10 m werden zusammengelegt). Felder: `element_nr`, `strassenname`, `verkehrsebene`, `routen`, `winkel_grad`, `steil` (Schnittwinkel ab 30°), `luecke_nah` (Anfang oder Ende einer Lücke innerhalb 25 m), `station_m`, `abstand_ende_m`.
- `pruefliste_<gebiet>.csv`: Kantenenden, die mehr als 0,5 m neben ihrem Knoten liegen (Stand 2026-11-11: eins)

Mit `--bezirk` bleiben Kanten, Knoten und Radfernwege bis 200 m über die Bezirksgrenze hinaus enthalten; Zuordnung und Abschnitte werden vorher für ganz Berlin berechnet.

## Schritt 3: App-Ergebnis anwenden

`apply_app_result.py` liest alle Einträge eines Gebiets direkt aus der KV-Datenbank der App (`kv_entries.py`: `GET …/v1/projects/{VITE_KV_PROJECT}/entries?tag=<gebiet>`, seitenweise, nur lesend, ohne OSM-Login; Zugang aus `.env`). Ersatzweise nimmt `--export` eine JSON-Datei des App-Exports „Alle Einträge“ (`{gebiet, exported_at, entries}`). Gelöschte Einträge (`geloescht`) zählen nicht, außer gelöschte virtuelle Knoten, die mit `status = geloescht` in `virtuelle_knoten.gpkg` bleiben. Dazu liest es `ren_netz_auto.gpkg`, die 53 Knoten von 2025 und die Knotenvorschläge von Schritt 1 und schreibt:

- `ren-network/output/ren_netz.gpkg` (**Kunde**: Originallage, mit Radfernwegen, Richtung, Fahrbahn, Ausschluss, alles markiert) und `ren_netz_korrigiert.gpkg` (**Matching und Mapping**: zusätzlich die Lagekorrekturen mit `lage_korrigiert` und Kennzahlen), jeweils mit `.geojson` und der Kartierung (`ren_netz_kartierung.gpkg`, `ren_netz_kartierung_korrigiert.gpkg`: ohne `bearbeitet_2025 = ja` und ohne ausgeschlossene Kanten). Spalten, Prüfungen (5 cm gegen `original_coordinates`, Wiederholung des Protokolls) und die Verwendung: [`ren-network/README.md`](../ren-network/README.md#ergebnisnetze-schritt-3).
- `ren-network/output/korrekturen_konflikte.csv` und `radfernweg_zuordnungen.csv`
- `netzanpassungen/output/virtuelle_knoten.gpkg` (Layer `Virtuelle-Knotenpunkte`, EPSG:25833): jeder nummerierte Knoten der App, aktiv und gelöscht, darunter die 53 von 2025 (aus ihren Einträgen, `herkunft = 2025`, mit `id_rvn_2025`), in den Spalten des Verzeichnisses (`Knotenpunkt-ID`, `ist_virtuell`, `status`, `angelegt_am`, `geloescht_am`, `grund`, `id_rvn_2025`, `quelle`, `kommentar`) plus `herkunft` (`2025` | `gezeichnet` | `luecke` | `teilung` | `vorschlag`), `app_eintrag`, `vorschlag_id`, `traeger_netz`, `traeger_element_nr`, `station_m`. Das ist die Datei, die `processing/` und `knotenpunkte/` über `read_active()` aus `data/virtuelle_knotenpunkte.py` lesen; fehlt sie, brechen sie mit dem Hinweis ab, erst Schritt 3 laufen zu lassen. Gezeichnete Kanten stehen außerdem in `netzanpassungen/output/touristische_kanten.gpkg` (Layer `touristische_kanten`: `entry_id`, `element_nr`, `von_knoten`, `bis_knoten` als Text, `quelle`, `strassenname`, `routen_fernradweg`, `kommentar`). Beide Dateien entstehen bei jedem Lauf neu aus den Einträgen (mit `--ohne-export` bleiben sie unangetastet; fehlt `virtuelle_knoten.gpkg`, entsteht sie mit den 53).

**Virtuelle Knoten** ([Regeln](../data/VIRTUELLE-KNOTENPUNKTE.md)). Die App ist der einzige Ort, an dem virtuelle Knoten entstehen, verschoben oder gelöscht werden, und sie gibt ihre Nummern (`nummer`, vier Ziffern, Zähler `zaehler:virtuelle-knoten` in der KV-Datenbank). Schritt 3:

- Die 53 von 2025 sind Einträge der App (`herkunft: rvn_2025`): Ihre Zeilen in `virtuelle_knoten.gpkg` kommen aus den Einträgen (`read_registry(entries=…)`, nicht aus der Archivdatei), geteilt hat sie schon Schritt 1, und ein Eintrag von ihnen löst als Kantenende auf seine Nummer auf. Ein gelöschter behält seine Nummer. Sind nicht alle 53 in der App (Gebiet `berlin` noch nie angemeldet geöffnet), bricht der Schritt mit einem Hinweis ab.
- Ein Knoten der App teilt seine Trägerkante (REN+-Kante oder gezeichnete Kante), siehe unten. Ein Knoten **ohne Nummer** (alte Einträge mit vorläufigem Namen `neu-<n>`, bevor die App sie einmalig nummeriert) zählt nicht: Hinweis in `korrekturen_konflikte.csv`, er teilt nichts, und Kanten, die an ihm enden, fehlen. Eine Nummer, die schon vergeben ist (auch an die 53), gilt nur einmal.
- **Übernommene Knotenvorschläge** (`herkunft = vorschlag`, `vorschlag_id = P<x>-<y>`): Die Eingabe ist dort schon geteilt; Schritt 3 ersetzt die Vorschlags-Id durch die Nummer in `von_knoten`, `bis_knoten`, `knoten_anfang`, `knoten_ende` und `element_nr`. Wo sich die `element_nr` ändert, steht die der Eingabe in `element_nr_eingabe`; wäre die neue schon vergeben, bekommt sie das nächste freie `nn` des Knotenpaars.
- **Offene Knotenvorschläge** bleiben mit ihrer `P…`-Id als Kantenende stehen und stehen in `korrekturen_konflikte.csv` als „Knotenvorschlag noch nicht übernommen“ (`ref` = Vorschlags-Id). Ein übernommener Vorschlag, den Schritt 1 nicht mehr kennt (Netz dort geändert), ist ebenfalls ein Hinweis.
- Kantenenden der App: `k:<id>` sind Knoten der Eingabe (alte Kennungen von 2025 wie `k:V1112` lösen über `id_rvn_2025` auf), `v:<Eintrag>` Knoten der App; ein Eintrag der 53 von 2025 löst dabei auf seine Nummer auf (die App nennt Einträge mit dem letzten Teil ihrer KV-Id).

Berlin, 2026-11-19 (KV-Datenbank, Gebiet berlin): 39 Knoten in der App, keiner hat schon eine Nummer, deshalb 0 Knoten der App in `virtuelle_knoten.gpkg` (nur die 53), 13 von 40 gezeichneten Kanten im Netz, 340 offene Vorschläge. Probelauf mit Nummern wie bei der einmaligen Nummerierung der App (älteste zuerst, ab `0054`): 36 aktive Knoten der App, 7 Kanten in 14 Teilkanten geteilt, alle 40 gezeichneten Kanten im Netz, 92 Knoten in `virtuelle_knoten.gpkg` (53 + 39, davon 3 gelöscht).

**Prüfung „Brücken und Tunnel“** (`bridge_check`, Tag `bauwerk`): entfernt am 2026-12-10. Das gelieferte Netz wird nicht mehr an Brücken und Tunneln getrennt, es bleibt wie geliefert (keine Ebene `bauwerk_knoten` in der Eingabedatei, keine Knoten `<Knoten-ID>-unten`, keine Spalten `bauwerk` und `bauwerk_lage`). Alte `bridge_check`-Einträge bleiben in der KV-Datenbank; Schritt 1 und Schritt 3 ignorieren sie ohne Konflikt.

**Prüfung „Sackgassen“** (`dead_end_check`, Tag `sackgasse`, KV-Id `{gebiet}:sackgasse:se-<Knotenschlüssel, wie `correctionEntryId` kodiert>`; Schritt 1 ignoriert sie). Die App listet Kantenenden, an denen keine andere Kante endet und die höchstens 3 m neben einer anderen Kante liegen (zwei REN+-Kanten erst ab 1,5 m, darunter teilt Schritt 3 selbst), siehe [README der App](https://github.com/FixMyBerlin/infravelo-apps/blob/main/netzanpassungen/README.md#sackgassen). Ein Eintrag je bestätigtem Knoten: `knoten` (`k:<Knoten-ID>` oder `v:<Eintrag>`), `kante`, `neben`, `ergebnis` (`sackgasse`), optional `kommentar`, `geloescht`. Schritt 3 (`mark_dead_ends`, nach den Brücken und Tunneln) markiert jede Kante, die an einem Knoten endet, an dem keine andere nicht ausgeschlossene Kante endet, mit `sackgasse = ja` und `sackgasse_quelle`: `pruefung` (bestätigt, mit Satz in `aenderung` und der Eintrags-Id in `eintrag_ids`), `gezeichnet` (in der App als Sackgasse gezeichnet: freies Ende einer gezeichneten Kante), `detailnetz` (im Detailnetz endet dort auch nur eine Kante). Ein bestätigter Knoten, an dem inzwischen mehrere Kanten enden, ändert nichts (Zähler im Log).

**Zuordnungen** (`section_assignment`, ein Eintrag je Abschnitt aus `radfernweg_abschnitte.gpkg`):

- `zugeordnet`: die gewählten Kanten (`ren:<ref>` oder `detailnetz:<ref>`) bekommen die Route in `routen_fernradweg`; `routen_quelle` wird `manuell`, bei einer Kante mit automatischer Route `auto; manuell`. Eine Detailnetzkante, die noch nicht im Netz liegt, wird als Zeile aufgenommen (`quelle = detailnetz_manuell`, `grund_aufnahme = radfernweg_manuell`); liegt sie als REN+-Kante schon im Netz, bekommt nur diese die Route. Eine in der App gezeichnete Kante (`neu:<Eintrag>`) bekommt die Route zusätzlich zu ihrer eigenen, z. B. wenn zwei Radfernwege auf derselben neuen Kante liegen.
- **Teile einer Kante:** Ein Schlüssel `<Kante>@<von>-<bis>` (ganze Meter ab dem Anfang der Kante entlang ihrer Linie; die App hat Teile an virtuellen Knoten und bei einer Detailnetzkante auch dort, wo eine REN+-Kante auf ihr endet) nennt nur ein Stück der Kante. Die Meter gelten auf der Linie in EPSG:25833, werden auf ihre Länge begrenzt und rasten an einem REN+-Ende oder virtuellen Knoten innerhalb von 2 m ein.
  - `detailnetz:<ref>@a-b` nimmt nur dieses Stück der Detailnetzlinie als neue Zeile ins Netz (`quelle = detailnetz_manuell`) und gibt die Route nie an REN+-Zeilen mit derselben `element_nr`. Die `element_nr` des Stücks entsteht aus den Knoten an seinen Enden (`<von>_<bis>.<nn>`: Knoten des REN+-Endes, Nummer des virtuellen Knotens, Ende der Kante), `ursprung_element_nr` ist die der Detailnetzkante, `aenderung` nennt das Stück („Stück 265–390 m der Detailnetzkante …“). Mehrere Zuordnungen zum selben Stück nehmen es einmal auf, mit allen Routen.
  - `ren:<ref>@a-b` und `neu:<Eintrag>@a-b`: erst nach der Teilung an den virtuellen Knoten bekommen die Teilkanten die Route, die ganz in a-b liegen (2 m Spielraum, mindestens 1 % der Länge).
  - Fehlende Kante, leerer Bereich, kein Knoten an einer Grenze (Detailnetz) oder keine Teilkante im Bereich (REN+, gezeichnete Kante): Konflikt, bei den ersten drei gilt der Eintrag nicht.
  - Für die Umlegung nennt ein Teil seine ganze Kante: Eine automatische Route der Kante bleibt auf der ganzen Kante, auch wenn der Eintrag nur ein Stück davon nennt.
- Ohne Eintrag: Führt eine gezeichnete Kante höchstens 10 m an der Mitte eines Lücken-Abschnitts vorbei (in der App „gezeichnet“), bekommt sie auch dessen Route, mit einem Satz in `aenderung`. So trägt eine Kante, auf der zwei Routen liegen, beide, ohne dass jemand zuordnen muss.
- **Umlegung:** Ersetzt der Eintrag die automatische Zuordnung des Abschnitts (andere Kanten als die in `kanten` von Schritt 2), verlieren die bisherigen Kanten diese Route, außer eine andere nicht ersetzte Zuordnung derselben Route trägt sie noch. Eine in Schritt 2 aufgenommene Detailnetzkante, die danach keine Route mehr hat, entfällt.
- `keine_aktion`: ändert nichts am Netz, steht nur in `radfernweg_zuordnungen.csv`.
- Unbekannter Abschnitt, falscher Radfernweg zum Abschnitt, unbekannte Kante oder mehrere Einträge zum selben Abschnitt: Eintrag gilt nicht, Zeile in `korrekturen_konflikte.csv` (bei mehreren gilt der jüngste).

Achtung Kartierung: Der TILDA-Datensatz `infravelo-ren-netz-kartierung` (Symlink in `tilda-static-data`, außerhalb dieses Repos) muss auf `ren_netz_kartierung_korrigiert.geojson` zeigen.

**Gezeichnete Kanten und virtuelle Knoten in den Ergebnisnetzen.** `ren_netz.gpkg` und `ren_netz_korrigiert.gpkg` enthalten die in der App gezeichneten Kanten (`new_edge`, nicht gelöscht): `quelle = neu_gezeichnet`, `routen_fernradweg` aus dem Eintrag mit `routen_quelle = manuell`, `grund_aufnahme = radfernweg_manuell` bei Herkunft `radfernweg`, `eintrag_ids`, `element_nr` wie in der App (`<von>_<bis>.<nn>`, `nn` zählt je Knotenpaar nach den vorhandenen Kanten, in der Reihenfolge des Zeichnens). Die virtuellen Knoten der App (nummeriert, nicht gelöscht, keine übernommenen Vorschläge) teilen ihre Trägerkante (REN+-Kante oder gezeichnete Kante) wie `splitEdges` in der App (REN+-Kanten teilt außerdem jedes Ende einer anderen REN+-Kante, das im Inneren liegt: T-Kreuzung der Quelle, bis 1,5 m Abstand, mehr als 2 m von den Kantenenden und von anderen Schnitten; die Teile enden am vorhandenen Knoten, es entsteht kein neuer): Jede Teilkante hat eine neue `element_nr` (zuerst die Teile gezeichneter Kanten) und `ursprung_element_nr`, die Ursprungszeile entfällt. Die Station ergibt sich aus der Lage des Knotens auf der Kante (im Arbeitsnetz auf der korrigierten Linie, im Kundennetz beim gleichen Anteil der Länge); ein Knoten mehr als 1 m neben seiner Kante oder an einer Kante mit mehreren Linien oder ohne Knoten teilt nicht (Hinweis in `korrekturen_konflikte.csv`). **Träger `detailnetz`:** Hat die App den Knoten auf die Detailnetzebene gesetzt (`traeger.art = detailnetz`), teilt er die Zeile des Netzes, auf der er im Inneren liegt (mehr als 0,5 m von den Enden, höchstens 1 m neben der Linie): eine REN+-Kante oder ein in diesem Schritt aufgenommenes Detailnetzstück, zuerst die mit der `element_nr` des Trägers. Die Nummer allein genügt nicht, denn REN+ trägt oft nur ein Stück der Detailnetzkante. Liegt dort keine Zeile (nicht aufgenommene Detailnetzkante), teilt er nichts. Ohne das bleibt der Knoten mitten auf einer Kante, und `process_radnetz.sh` bricht ab (13 Fälle am 2026-11-30). `von_knoten`/`bis_knoten` sind Text (vierstellige Nummern mit führenden Nullen, Vorschlags-Ids). Jede geänderte Kante beschreibt `aenderung` in deutschen Sätzen (siehe [`ren-network/README.md`](../ren-network/README.md#ergebnisnetze-schritt-3)); die Dokumentations-Exporte der App (`netz-aenderungen`, `aenderungsliste`, `aenderungsprotokoll`) entfallen dafür, „Alle Einträge“ bleibt als Sicherung.

## Altlisten

[`one_time_import/`](./one_time_import/README.md) enthält die Dateien für die einmalige Übernahme in die App und ist ein Archiv (die 53 virtuellen Knoten von 2025 hat die App selbst übernommen, `2025/Virtuelle-Knotenpunkte.gpkg`; die Pipeline liest sie aus der App). `altlisten_korrekturen.json` enthält die Altlisten als `edge_correction`-Einträge (`von_nutzer: "Altliste"`) zum Einspielen in der App („Korrekturen einspielen“): `verkehrsrichtung` aus `rvn_korrekturen.csv` und `opposite_edge_overwrite_element_nr.txt` (Modus `remove`, nur Kanten mit Detailnetz-`verkehrsrichtung` B, neu R) sowie die Ausschlüsse aus `ausschluss_element_nr.csv`. Die drei Listen liegen als Archiv in `one_time_import/2025/`; die Auswertung von `processing/map-matching` liest `opposite_edge_overwrite_element_nr.txt` von dort. Erzeugt hat die Datei ein einmaliges Skript, das nicht im Repo liegt (Stand 2026-11-10).

## QGIS-Stil

Nur für ältere Dateien: Den GeoJSON-Export `netz-aenderungen` gibt es in der App nicht mehr (ersetzt durch die Spalte `aenderung`). `netz-aenderungen.qml` stylt den GeoJSON-Export `netz-aenderungen` der App nach `darstellung`: `alt` grau gestrichelt, `neu` blau, `differenz` rot halbtransparent, `vektor` roter Pfeil von alt nach neu mit `abstand_m` als Beschriftung, `attribut` orange, `gruppe` grün dünn gestrichelt. Der Export enthält Linien und Flächen; QGIS legt dafür zwei Layer an, auf beide den Stil laden (Layer-Eigenschaften, Symbolisierung, Stil, Stil laden).
