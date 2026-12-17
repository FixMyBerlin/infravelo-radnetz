# Knotenpunkte

`build_knotenpunkte.py` erstellt den Knotenpunkt-Datensatz für alle Netzknoten des [REN+-Netzes](../ren-network/README.md). Knoten aus der Lieferung 2025 (Radvorrangnetz) bleiben enthalten, samt ihren Bewertungen, und sind mit `bearbeitet_2025 = ja` markiert. Alle Knoten ohne Bewertung von 2025 gehen zur Bewertung an die [Knotenpunkt-App](https://github.com/FixMyBerlin/knotenpunkte) und an [infravelo-ml-knotenpunkte](https://github.com/FixMyBerlin/infravelo-ml-knotenpunkte).

```bash
python ren-network/merge_networks.py      # REN+-Netz, Schritt 1
python netzanpassungen/match_cycle_routes.py   # Schritt 2
python netzanpassungen/apply_app_result.py --ohne-export   # Schritt 3 (oder mit dem Export der App): ren_netz.gpkg
python knotenpunkte/download_lsa.py       # Lichtsignalanlagen (einmalig, --neu lädt erneut)
python knotenpunkte/build_knotenpunkte.py
```

## Kette im Überblick

```bash
# 1. Knoten bauen (infravelo-radnetz)
python ren-network/merge_networks.py                  # nur bei geändertem REN+ (danach Schritte 2 und 3, siehe oben)
python knotenpunkte/build_knotenpunkte.py

# 2. ML-Vorschläge auf Luftbild 2026 (infravelo-ml-knotenpunkte)
cd ../infravelo-ml-knotenpunkte
cp -f ../infravelo-radnetz/knotenpunkte/output/knotenpunkte_bewerten.geojson _input/bewerten.geojson
export DOP_TOKEN=...                                  # für fehlende 2026-Kacheln
uv run python 04_vorhersage.py
uv run python 06_export_knotenpunkte.py               # -> _output/knotenpunkte_vorschlaege.json

# 3. Knotenpunkt-App: knotenpunkte_bewerten.geojson importieren, knotenpunkte_vorschlaege.json hochladen
#    (beides bleibt lokal im Browser); die Bewertungen speichert die App in ihrer KV-Datenbank
# 4. Bewertungen aus der KV-Datenbank übernehmen (infravelo-radnetz)
python knotenpunkte/merge_bewertungen.py
```

Schritt 4 läuft auch in `processing/2_process_tilda.sh` (Schritt 4 dort, mit Rückfrage, wenn sich Bewertungen geändert haben). Schritt 1 und 4 zusammen mit tilda-static-data (Datenstand in den `meta.ts`, Prüfung der Symlinks): `processing/3_publish_ergebnisse_tilda.sh --nur-knoten`, ohne `--nur-knoten` auch Datensatz B und C.

## Eingangsdaten

| Datei | Inhalt |
|---|---|
| `ren-network/output/ren_netz.gpkg` | REN+-Kanten mit `von_knoten`, `bis_knoten`, `radverkehrsnetz`, `hauptverkehrsstrasse` |
| `data/Berlin Verbindungspunkte Detailnetz.fgb`, `data/Berlin Straßenabschnitte Detailnetz*.fgb` | Lage und `okstra_id` der Knoten |
| `netzanpassungen/output/virtuelle_knoten.gpkg` | Virtuelle Knoten, nur `status = aktiv`: alle Knoten der App Netzanpassungen, darunter die 53 von 2025, die die App einmalig als Einträge übernommen hat (`netzanpassungen/apply_app_result.py` schreibt die Datei, `read_active()` aus `data/virtuelle_knotenpunkte.py` liest sie; ohne die Datei bricht das Skript ab). Regeln: [VIRTUELLE-KNOTENPUNKTE.md](../data/VIRTUELLE-KNOTENPUNKTE.md) |
| `data/Berlin Bezirke.gpkg`, `data/Berlin Bezirke Zusatzflächen.gpkg` | Bezirksnummer |
| `data/netzquellen/knotenpunkte_2025.geojson` | Lieferung 2025 aus S3 (`data/download_inputs.py`), Kopie von `knotenpunkte_mit_id_und_bezirken.geojson` aus `tilda-static-data` (`region-infravelo/infravelo-datensatz-knoten-fortlaufend`) |
| `data/netzquellen/lsa.gpkg`, `osm_ampeln.gpkg` | Ampeln aus Open Data (WFS `lsa`) und OSM, von `download_lsa.py` |

## Ablauf

1. **Knoten**: alle `von_knoten`/`bis_knoten` des REN+. Die Lage kommt vom Verbindungspunkt, sonst vom Kantenende im Detailnetz und zuletzt vom Kantenende im REN+.
2. **Virtuelle Knoten** aus `netzanpassungen/output/virtuelle_knoten.gpkg` (nur aktive). Anliegende Kanten werden im Umkreis von 3 m gesucht.
3. **Netzattribute** der anliegenden Kanten: `radverkehrsnetz` nach höchstem Rang (Vorrang > Ergänzung > keins). `KP_HVS` ist 1, wenn eine Kante Hauptverkehrsstraße ist.
4. **Bezirk** aus den Bezirksgrenzen. Liegt ein Punkt außerhalb, gilt der Bezirk aus `data/Berlin Bezirke Zusatzflächen.gpkg` (Ring von 10 km um Berlin, aufgeteilt nach der nächsten Bezirksgrenze), und `Bezirksnummer_hinweis` nennt den Abstand zur Grenze, z. B. „außerhalb der Bezirksgrenze (120 m)“.
5. **LSA**: Ampel aus Open Data und OSM im Umkreis von 25 m. Melden beide eine Ampel, ist `LSA_KP` 1, meldet keine, ist es 0. Melden die Quellen Widersprüchliches, bleibt es leer, und der Grund steht in `LSA_Konflikt`. Der Radius ist gegen die Lieferung 2025 kalibriert.
6. **Lieferung 2025**: Abgleich über die ID, sonst über die Lage (5 m). Für gelieferte Knoten werden die Bewertungen übernommen. `KP_HVS` und `LSA_KP` von 2025 ersetzen dabei die abgeleiteten Werte.

## Ausgabe

In `knotenpunkte/output/`:

| Datei | Inhalt |
|---|---|
| `knotenpunkte_gesamt.gpkg` / `.geojson` | Alle Knoten (GPKG in EPSG:25833, GeoJSON in WGS84). Grundlage von `knotenpunkte_abgabe.gpkg` |
| `knotenpunkte_bewerten.geojson` | Alle Knoten ohne Bewertung von 2025 (`bearbeitet_2025 = nein` und die 43 virtuellen Knoten von 2025 ohne `KP_Nichtbetrachten`), Eingabe für App und ML; in `metadata` der Stand (Hash der Knoten) und `generated_at` |
| `../knotenpunkte_bewerten_stand.json` | Eingecheckt, nicht in `output/`: der Stand der zuletzt freigegebenen Knoten, ihre Zahl und wann es ihn zuerst gab. Nur die Freigabe am Ende von `1_build_ren_netz.sh` schreibt ihn, und nur, wenn sich die Knoten geändert haben. Danach einchecken und pushen: Die Knotenpunkt-App liest die Datei von GitHub (`main`) und zeigt „Neue Knotendaten“, bis die neue Datei importiert ist. Zum Importieren: `netzanpassungen/output/released/knotenpunkte_bewerten.geojson` |
| `knotenpunkte_vorschlaege.json` | ML-Vorschläge je Knoten und Attribut aus `infravelo-ml-knotenpunkte`, hier abgelegt für den Upload in die App |
| `pruefliste.csv` | Auffälligkeiten mit `lon`/`lat`: Lage-Rückfälle, 2025-Knoten ohne Treffer, abweichende Werte 2025, Knoten, die das Netz nicht erreicht, Kanten ohne Knoten |
| `knotenpunkte_abgabe.gpkg` / `.geojson` | Abgabestand nach `merge_bewertungen.py`; daraus liest die Prozessierung die Knoten für die Kreuzungswege (`KP_Nichtbetrachten = 0`, `processing/helpers/knotenpunkte.py`) |
| `knotenpunkte_abgabe_kv.json` | Stand der KV-Datenbank beim letzten `merge_bewertungen.py` (Bereich, Zahl der Einträge, letzte Änderung), für `--pruefen` |
| `knotenpunkte_rvn_check.geojson` | Knoten für das Gebiet `berlin-rvn-check` (`build_rvn_check.py`), siehe [Nachprüfung Radvorrangnetz](#nachprüfung-radvorrangnetz-berlin-rvn-check) |

## Attribute

| Spalte | Inhalt | Herkunft |
|---|---|---|
| `lfd_nr` | Laufende Nummer | |
| `Knotenpunkt‐ID` | Detailnetz-Knotennummer (8 Ziffern), bei virtuellen Knoten 4-stellige Nummer wie `0012`, immer Text (Bindestrich U+2010 wie 2025) | Detailnetz / `virtuelle_knoten.gpkg` |
| `okstra_id` | Referenz im Detailnetz | Verbindungspunkt |
| `Bezirksnummer` | `01`–`12` | abgeleitet |
| `Bezirksnummer_hinweis` | „außerhalb der Bezirksgrenze (120 m)“ für Knoten außerhalb der amtlichen Bezirksgrenze, sonst leer | abgeleitet |
| `radverkehrsnetz` | Radvorrangnetz, Radergänzungsnetz oder Kein Radverkehrsnetz vorhanden | REN+ |
| `KP_HVS` | 0/1, Knotenpunkt an Hauptverkehrsstraße | 2025 / App, sonst REN+ |
| `LSA_KP`, `LSA_Konflikt` | 0/1, Lichtsignalanlage; Konflikt `nur_OSM` oder `nur_OpenData` | 2025 / App, sonst Open Data und OSM |
| `Mar_RVF_KP`, `Furt_rot`, `Fl_Linksab`, `vorgez_Fl`, `RFS_Mitte` | `keine`, `teilweise` oder `gänzlich` | 2025 / App (mit ML-Vorschlägen) |
| `KP_Nichtbetrachten`, `Mapillary-ID`, `Kommentar` | Bewertung | 2025 / App |
| `ist_virtuell` | 1 für virtuelle Knoten, sonst 0; nur aus `virtuelle_knoten.gpkg` (die Knoten der App einschließlich der 53 von 2025, Schritt 3) | `virtuelle_knoten.gpkg` |
| `bearbeitet_2025`, `knotenpunkt_id_2025` | In der Lieferung 2025 enthalten, ID dort | Abgleich |
| `bewertungsstand` | Nur in `knotenpunkte_abgabe`: `2025` (2025 bewertet), `App` (in der Knotenpunkt-App bewertet) oder `offen` (noch nicht bewertet, die Bewertungsfelder sind leer) | `merge_bewertungen.py` |
| `netz_quellen`, `anzahl_kanten` | Netzquellen und Zahl der anliegenden REN+-Kanten | REN+ |

## Virtuelle und fehlende Knoten

Kanten ohne `element_nr` haben noch keine Knoten (siehe Prüfliste). Deckt eine Netzquelle nur einen Teil eines Detailnetz-Elements ab, liegt der Knoten laut `element_nr` abseits des Netzes. Die Prüfliste meldet das mit „Netz erreicht den Knoten nicht“. Die Verzweigung liegt dann mitten auf dem Element. Virtuelle Knoten kommen aus `netzanpassungen/output/virtuelle_knoten.gpkg` (Schritt 3: alle Knoten der App Netzanpassungen, jeweils mit 4-stelliger Nummer; auch die 53 von 2025, die die App einmalig als Einträge übernommen hat). Ein neuer Knoten wird nur in der App gesetzt, siehe [VIRTUELLE-KNOTENPUNKTE.md](../data/VIRTUELLE-KNOTENPUNKTE.md). Danach Schritt 3 und `build_knotenpunkte.py` erneut ausführen. Kantenenden an offenen Knotenvorschlägen von Schritt 1 (Kennung `P<x>-<y>`) sind noch keine Knotenpunkte und werden übersprungen; sie kommen mit ihrer Nummer dazu, sobald die App den Vorschlag übernimmt. Bewertungen mit alter `V…`-Kennung (`id_rvn_2025`) übersetzt `merge_bewertungen.py`.

## Bewertung und Abgabe

Knotendatei, ML-Ergebnis, Knotenpunkt-App und Abgabe nutzen dieselben Attribute und Werte (Ja/Nein als 0/1).

1. **ML:** `knotenpunkte_bewerten.geojson` nach `infravelo-ml-knotenpunkte/_input/bewerten.geojson` kopieren. Dann `04_vorhersage.py` und `06_export_knotenpunkte.py` ausführen, das ergibt `knotenpunkte_vorschlaege.json`.
2. **App, in jedem Browser, der bewertet:** Einen Bereich anlegen, z. B. `infravelo-2026`, und `knotenpunkte_bewerten.geojson` importieren. Unter demselben Bereich die Vorschläge hochladen. Knoten und Vorschläge liegen nur lokal im Browser, die Bewertungen werden geteilt.
3. **Abgabe:** `merge_bewertungen.py` liest die Bewertungen direkt aus der KV-Datenbank der App (`kv_ratings.py`: Projekt `knotenpunkte`, Gebiete `berlin` und `berlin-rvn-check`, nur lesend, ohne Anmeldung; Adresse und öffentlicher Projekt-Schlüssel stehen als Konstanten im Code wie in der App) und legt sie auf `knotenpunkte_gesamt.gpkg`:

   ```bash
   python knotenpunkte/merge_bewertungen.py             # Gebiete berlin und berlin-rvn-check
   python knotenpunkte/merge_bewertungen.py --dataset test-gebiet   # nur dieses Gebiet
   python knotenpunkte/merge_bewertungen.py --pruefen   # nur prüfen, ob sich seit dem letzten Lauf etwas geändert hat
   python knotenpunkte/kv_ratings.py                    # nur zählen, was in der KV-Datenbank liegt
   ```

   Übernommen wird jede vollständige Bewertung (`status = complete`), auch für Knoten von 2025: Eine Bewertung aus der App ersetzt die Werte von 2025. Ist ein Knoten in beiden Gebieten vollständig bewertet, gilt die Bewertung aus `berlin-rvn-check` (das zuletzt genannte Gebiet); das Skript meldet diese Knoten. Einträge, die nicht zum Schema der App passen, meldet das Skript und überspringt sie. Ohne Verbindung zur KV-Datenbank bricht es ab. `knotenpunkte_abgabe_kv.json` hält den Stand je Gebiet.

## Nachprüfung Radvorrangnetz (`berlin-rvn-check`)

Ein Teil der 2025 bewerteten Knoten am Radvorrangnetz wird in der Knotenpunkt-App im eigenen Gebiet `berlin-rvn-check` erneut bewertet. `build_rvn_check.py` stellt die Knoten zusammen:

```bash
python knotenpunkte/build_rvn_check.py    # -> output/knotenpunkte_rvn_check.geojson
```

| Anlass | Quelle |
|---|---|
| ML | Das Modell sieht auf dem Luftbild 2026 eine Änderung gegenüber 2025: `infravelo-ml-knotenpunkte/_output/app_rvn_2026/knoten.geojson` (`07_bestand_differenz.py`, Spalte `ml_aenderungen`), anderer Pfad mit `--ml` |
| LSA | Ampel 2026 neu gebaut oder umgebaut, mit Knoten am Radvorrangnetz: `lsa_inbetriebnahmen_2026_rvn.geojson` aus dem Projektordner (`Datenbereitstellung von infraVelo/2026 LSA Inbetriebnahmen/Auswertung RVN`), anderer Pfad mit `--lsa` |

- Lage und Attribute kommen aus `knotenpunkte_gesamt.geojson`, die Spalten sind dieselben wie in `knotenpunkte_bewerten.geojson`.
- `pruefhinweis` nennt Anlass und Grund als Text, z. B. `Anlass ML: Furt_rot: keine → gänzlich (0.87)` oder `Anlass LSA 002344: Ersatzbau: Bewertung (2025) prüfen, …`, bei beiden Anlässen durch ` | ` getrennt.
- Bei einem LSA-Neubau (Maßnahmenart `Neubau`) bleibt `LSA_KP` leer.
- Knoten, die heute nicht mehr im Netz sind, und Ampeln ohne Knoten fallen weg; das Skript nennt sie.
- ML-Vorschläge gibt es für dieses Gebiet nicht. Ohne Vorschläge zeigt die App alle Attribute.
- Die App zeigt `pruefhinweis` über dem Formular als „Prüfhinweis“, eine Zeile je Anlass.
- `merge_bewertungen.py` liest das Gebiet mit; eine vollständige Bewertung dort ersetzt die aus `berlin` und die von 2025.

## Abgleich der Bewertungen mit OSM (`osm_check/`)

Einmalige Qualitätsprüfung: Passen die Bewertungen von 2025 und 2026 zu OSM und zu den Open Data der Ampeln? Die Skripte lesen nur; sie ändern weder Bewertungen noch OSM. Sie brauchen `osmium` (Luftbilder: `pillow`) und einen aktuellen OSM-Auszug von Berlin.

```bash
python knotenpunkte/osm_check/compare_attributes.py --osm berlin-latest.osm.pbf   # alle Attribute gegen OSM
python knotenpunkte/osm_check/build_lsa_check.py --osm berlin-latest.osm.pbf      # Ampeln: Kontrollliste und App-Dateien
python knotenpunkte/osm_check/aerial_sheet.py <Knoten-ID> …                       # Stichprobe auf dem Luftbild 2026
.venv/bin/python knotenpunkte/osm_check/test_osm_check.py
```

- Ergebnisse liegen in `output/osm_check/` und gehören nicht ins Repo.
- Die Regeln je Attribut und die Gruppen A bis E der Ampelliste stehen im Kopf der Skripte.
- `LSA_KP` wird in `build_knotenpunkte.py` aus denselben zwei Quellen abgeleitet und in der App vorbelegt. Eine Übereinstimmung ist deshalb kein unabhängiger Beleg, ein Widerspruch schon ein Anlass zum Nachsehen.
- **Offen:** Das Gebiet `berlin-lsa-check` liest `merge_bewertungen.py` noch nicht. Erst dort eintragen und die Mapillary-ID der früheren Bewertung erhalten, dann in der App bewerten.
