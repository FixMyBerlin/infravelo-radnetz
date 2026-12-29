# REN-Kartierung: Radwege an der Mittellinie

`build_kartierung_tracks.py` erzeugt die Liste der Radwege im Seitenraum entlang des REN+-Netzes, die in OSM nur an der Straßen-Mittellinie erfasst sind (z. B. `cycleway:right=track`) und im Editor separat nachgezeichnet werden. Die Liste ist die Quelle des TILDA-Datensatzes `infravelo-ren-kartierung-tracks` („Radwege an der Mittellinie“, `tilda-static-data`) und der Bearbeitungsstand je Weg kommt aus dem Editor zurück ([Bearbeitungsstand](../bearbeitungsstand/README.md)).

```bash
python ren-kartierung-tracks/build_kartierung_tracks.py
```

Optionen: `--buffer` (Puffer um das Netz, Standard 25 m), `--min-share` (Mindestanteil der Weglänge im Puffer, Standard 0.5), `--simplify` (Toleranz der Vereinfachung, Standard 1 m). Im Ablauf von `./build_mapper_outputs.sh` ist es Schritt 3.

## Eingangsdaten

Den TILDA-Export teilt sich das Skript mit der Prozessierung und dem Befahrungsbedarf; ihn lädt `data/download_tilda.sh processing` (Schritt 1 von `processing/2_process_tilda.sh`). Das Netz kommt aus der Netz-Pipeline:

| Datei | Inhalt |
|---|---|
| `../processing/data-raw-tilda/bikelanes.fgb` | TILDA-Export `bikelanes` der Region infravelo |
| `../ren-network/output/ren_netz_korrigiert.gpkg` | REN+-Netz mit den Lagekorrekturen (Layer `ren_netz`, Schritt 3 `netzanpassungen/apply_app_result.py`); verwendet wird nur das Kartierungs-Netz (`bearbeitet_2025` und `ausgeschlossen` nicht `ja`) |

## Ablauf

1. **Filter auf transformierte Geometrien.** TILDA leitet für an der Straße erfasste Radwege eine eigene Geometrie ab (Hinweis „Transformierte Geometrie“ im Inspektor), erkennbar am Attribut `prefix`.
   - `prefix = cycleway` mit Kategorie `cycleway_adjoining`, `footAndCyclewaySegregated_adjoining` oder `footAndCyclewayShared_adjoining`
   - `prefix = sidewalk` mit Kategorie `footwayBicycleYes_adjoining` oder `footAndCyclewayShared_adjoining`, nur wenn ein Verkehrszeichen erfasst ist
   - Nicht enthalten: Führungen auf der Fahrbahn, geschützte Radfahrstreifen, Kreuzungsstücke
   - Nicht enthalten: unbeschilderte Radwege (ohne Z 237, 240, 241, auch nicht in `traffic_sign:forward` oder `traffic_sign:backward`), wenn auf derselben Seite desselben OSM-Wegs eine Busspur mit Radfreigabe erfasst ist. Wie im Abgleich 2025 gewinnt dann die Busspur. Das trifft nur selten zu, weil Busspur und Radweg an der Mittellinie meist nicht gleichzeitig erfasst sind.
2. **Filter auf das Netz.** Wege, die zum Mindestanteil im Puffer um das Netz liegen.
3. **Gruppierung.** Wege mit gleichem Straßennamen, die über gemeinsame Endpunkte zusammenhängen, bilden eine Gruppe. Linke und rechte Seite einer Straße liegen in derselben Gruppe.
4. **Versatz.** Die Geometrie wird um `offset` (halbe Straßenbreite, + links / − rechts) von der Mittellinie zur Seite versetzt und vereinfacht. Linke Seiten laufen danach gegen die OSM-Richtung, also in Fahrtrichtung.

## Ausgabe

Jeder Lauf überschreibt die Dateien in `output/`; sie sind nicht versioniert.

| Datei | Inhalt |
|---|---|
| `kartierung_tracks.geojson` | Alle Wege mit den TILDA-Attributen, `side`, `group`, dem [Bearbeitungsstand](../bearbeitungsstand/README.md) aus dem Editor und `editor_markdown` (Link in den Editor mit ausgewähltem Weg), zur Vorschau |
| `kartierung_tracks_pruefliste.geojson` | Dieselben Wege mit wenigen Attributen und `editor_markdown`. Quelle des TILDA-Datensatzes `infravelo-ren-kartierung-tracks` (`tilda-static-data`, Symlink) und Datei für die TILDA-Prüfliste „Mapping-Vorbereitung `track`“: `id` ist der Schlüssel, ein erneuter Upload legt nur neue Wege an |
| `kartierung_tracks_stats.json` | Anzahl und Länge je Kategorie, Kennzahlen zu den Gruppen |

Liegen auf einer Seite eines OSM-Wegs Radweg und Gehweg an der Mittellinie, gibt es dafür nur eine Linie.

## Veröffentlichen

Nach TILDA geht der Stand mit `bearbeitungsstand/4_publish_bearbeitungsstand.sh`: Es setzt den Bearbeitungsstand in der eingecheckten Liste in `tilda-static-data` neu und lädt den Datensatz `infravelo-ren-kartierung-tracks` hoch. Eine neu gebaute Liste kommt mit `--neu-bauen` dorthin.
