# Befahrungsbedarf

Ermittelt die OSM-Wege (TILDA) entlang des REN+-Netzes, für die es keine ausreichend aktuellen Fotos gibt und die deshalb neu befahren werden müssen. Das Ergebnis wird im [befahrungs-tracker](https://github.com/FixMyBerlin/befahrungs-tracker) weiterverwendet.

Der TILDA-Export in `befahrungsbedarf/data/` ist eigener Stand für die Mapper-Daten: Ihn lesen auch [`mapillary-abdeckung/`](../mapillary-abdeckung/README.md) und [`ren-kartierung-tracks/`](../ren-kartierung-tracks/README.md). `processing/data-raw-tilda/` der Prozessierung bleibt davon unberührt.

## Turnus (etwa alle 2 Monate)

Die Prüfliste „Foto-Befahrung“ ist der Arbeitsstand. Ein Lauf ersetzt sie nicht, er findet nur die Strecken, die ihr fehlen.

1. **TILDA-Export laden**: `data/download_tilda.sh befahrungsbedarf`
2. **Mapillary-Abdeckung rechnen**: `MAPILLARY_TOKEN=... python mapillary-abdeckung/build_coverage.py` (Fotos ab 2024-01-01)
3. **Prüfliste speichern** nach `data/pruefliste_<datum>.geojson` und in `.gitignore` eintragen (siehe [Abgleich mit der Prüfliste](#abgleich-mit-der-prüfliste)).
4. **Befahrungsbedarf rechnen**: `python befahrungsbedarf/build.py` oder `./build_mapper_outputs.sh --befahrung`. Die README (Abschnitt „Stand des letzten Laufs“) mit committen.
5. **Kandidaten ansehen**: `output/kandidaten_strecken.geojson`, dazu `output/kandidaten_ignoriert.geojson`.
6. **Nachtragen**, nur auf Anweisung: je Strecke ein Eintrag in der Prüfliste, dann die Tabelle [Stand der Nachträge](#stand-der-nachträge) ergänzen.
7. **Aufheben**: `output/wege_alle.geojson` als `data/pruefliste_wege_<datum>.geojson` kopieren und in `.gitignore` eintragen. Der nächste Lauf erkennt damit umgezeichnete Mittellinien-Radwege. Danach die Prüfliste neu speichern.

`build_mapper_outputs.sh` ruft `build.py` nur mit `--befahrung` auf, nicht bei jedem neuen Netz.

## Stand des letzten Laufs

`build.py` aktualisiert diesen Abschnitt bei jedem Lauf. Nach einem neuen Lauf die README mit committen.

<!-- stand:start -->
| | |
|---|---|
| Lauf | 2026-12-10 |
| Mapillary-Fotos berücksichtigt | **2024-01-01** bis 2026-12-08 |
| Mapillary-Abgleich gerechnet | 2026-12-10 |
| TILDA-Export | deutschland_bikelanes_2026-12-10.fgb |
| Netz | 2034.7 km |
| Wege am Netz | 39498 Wege, 3599.6 km |
| Befahrungsbedarf | 5425 Wege, 742.5 km |
| davon Priorität 1 / 2 / 3 | 134.6 / 259.6 / 348.4 km |
| Wegen Busspur mit Radfreigabe entfallen | 39 Wege, 6.3 km |
| Zwischen zwei Richtungsfahrbahnen entfallen | 117 Wege, 11.9 km |
| Strecken zum Befahren | 1504 Strecken, 727.2 km, Median 289 m |
| davon über Wege ohne Bedarf verbunden | 79 Strecken, 3.4 km ohne Bedarf |
| Strecken unter 30 m entfernt | 538 Strecken, 13.0 km |
| Strecken ohne Radinfrastruktur unter 100 m entfernt | 446 Strecken, 22.8 km |
| Strecken quer zum Netz entfernt | 18 Strecken, 1.0 km |
<!-- stand:end -->

Fotos zählen ab dem festen Stichtag der Leistungsbeschreibung (siehe [Fotos](#fotos)).

## Eingangsdaten (`data/`, nicht versioniert)

| Datei | Inhalt | Herkunft |
|---|---|---|
| `../ren-network/output/ren_netz_korrigiert.gpkg` | REN+-Netz mit den Lagekorrekturen, auf dem die Mapper arbeiten; verwendet wird nur das Kartierungs-Netz (`bearbeitet_2025` nicht `ja`). Wird direkt aus `ren-network/output/` gelesen, nicht aus `data/` | Schritt 3, [`netzanpassungen/apply_app_result.py`](../ren-network/README.md#ergebnisnetze-schritt-3) |
| `bikelanes.fgb`, `roads.fgb`, `roadsPathClasses.fgb` | TILDA-Wege für die Berlin-Bounding-Box | TILDA-Export, `data/download_tilda.sh befahrungsbedarf` |
| `tilda_export.json` | Datenstände der Exporte | `data/download_tilda.sh befahrungsbedarf` |
| `pruefliste_<datum>.geojson` | gespeicherte Prüfliste „Foto-Befahrung“ | TILDA, siehe [Abgleich mit der Prüfliste](#abgleich-mit-der-prüfliste) |
| `pruefliste_wege_<datum>.geojson` | Wege eines Uploads in die Prüfliste (Kopie von `wege_alle.geojson`) | Turnus, Schritt 7 |
| `../mapillary-abdeckung/output/mapillary_abdeckung.csv`, `.json` | Mapillary-Abdeckung je OSM-Weg mit Fotos ab dem Stichtag | [`mapillary-abdeckung/build_coverage.py`](../mapillary-abdeckung/README.md) |

`data/download_tilda.sh` braucht den TILDA-API-Key: Umgebungsvariable `ATLAS_API_KEY` oder `ATLAS_API_KEY_PRODUCTION` aus der `.env` des tilda-geo Repos (`TILDA_GEO_REPO`, Standard `../tilda-geo`). Dasselbe Skript lädt mit `processing` die Exporte der Prozessierung (Region `infravelo`) in andere Ordner; die Daten hier bleiben davon unberührt.

## Fotos

- **Mapillary**: `mapillary_coverage` (`pano`, `regular` oder leer) aus [`mapillary-abdeckung/`](../mapillary-abdeckung/README.md). Gezählt werden alle Fotos ab dem 2024-01-01. Das Verfahren ist das des [Mapillary-Abgleichs von vizsim](https://github.com/vizsim/mapillary_coverage), aus dem das gleichnamige TILDA-Attribut stammt. vizsim zählt aber nur die letzten 30 Monate, deshalb wird das TILDA-Attribut hier nicht verwendet. Ein Weg gilt als abgedeckt, wenn mindestens 60 % seiner Länge im 10-m-Puffer einer Sequenz liegen. Ein Aufnahmedatum je Weg gibt es nicht.
- **Kfz-Befahrung 2025**: Fotos aller öffentlichen Straßen aus einer anderen Quelle. Dazu gibt es keinen Datensatz; die Sichtbarkeit wird aus den TILDA-Attributen abgeleitet (siehe Regeln).

## Ablauf

1. **Laden** der drei TILDA-Layer. Wege, die in mehreren Layern stehen, werden einmal übernommen (bikelanes vor roads vor roadsPathClasses). Jeder Weg bekommt `mapillary_coverage` über seine `osm_id` aus `mapillary-abdeckung`.
2. **Wege am Netz**: Ein Weg bleibt, wenn mindestens 50 % seiner Länge im Puffer um die Netzkanten liegen (Pufferbreiten siehe unten). Wege unter 20 m entfallen. Die Richtung wird hier nicht geprüft; Strecken quer zum Netz entfallen erst nach dem Verbinden (siehe [Strecken](#strecken)).
3. **Netzattribute** der Kante, die dem Wegmittelpunkt am nächsten liegt.
4. **Klassifizierung** nach den Regeln unten, danach die Busspur-Regel und die Regel für Wege zwischen zwei Richtungsfahrbahnen.
5. **Strecken**: Wege mit Bedarf werden zu möglichst langen, geraden Strecken verbunden, kurze Reste entfallen (siehe [Strecken](#strecken)).
6. **Abgleich mit der Prüfliste**, wenn eine gespeichert ist: Kandidaten für neue Einträge (siehe [Abgleich mit der Prüfliste](#abgleich-mit-der-prüfliste)).
7. **Ausgabe** als GeoJSON (WGS84), Geometrie mit 1 m Toleranz vereinfacht.

Die Stellschrauben (`BUFFER_M_BY_CLASS`, `MIN_SHARE`, `MIN_LENGTH_M`, `SIMPLIFY_M`) und die Regel-Listen stehen oben in `build.py`.

### Pufferbreite je Straßenklasse

| `strassenklasse` der Netzkante | Puffer |
|---|---|
| I (und 0) | 22 m |
| II | 20 m |
| III | 15 m |
| IV | 12 m |
| V | 10 m |
| ohne Klasse (nicht im Detailnetz, meist eigenständige Wege) | 10 m |

Die Breiten sind gemessen: Sie decken je Klasse rund 95 % der TILDA-Radwege im Seitenraum ab (Abstand zur Netzkante). Ein einheitlicher 25-m-Puffer hatte an kleinen Straßen zu viele Wege erfasst, die nur in der Nähe liegen.

## Regeln

### `kfz_bild`: Sichtbarkeit auf den Kfz-Befahrungsfotos

| Wert | Wege |
|---|---|
| `ja` | Öffentliche Straßen (roads), Führungen auf der Fahrbahn (`cyclewayOnHighway*`, `sharedBusLane*`, `sharedMotorVehicleLane`, `bicycleRoad*`), Querungen |
| `unsicher` | Führungen im Seitenraum (`*_adjoining`, `*_adjoiningOrIsolated`, `cyclewayLink`, `needsClarification`): Sicht hängt von parkenden Fahrzeugen ab |
| `nein` | Privatstraßen und -wege (`operator_type=private`), `service_*`, `pedestrian`, `track`, eigenständige Führungen (`*_isolated`, `pedestrianAreaBicycleYes`), alle übrigen Wege aus roadsPathClasses |

### `bedarf` und `prioritaet`

| `bedarf` | `prioritaet` | Bedingung |
|---|---|---|
| `nein` | – | `kfz_bild=ja` oder `mapillary_coverage=pano` |
| `ja` | 1 | `kfz_bild=nein` und keine Mapillary-Fotos |
| `ja` | 2 | `kfz_bild=unsicher` und keine Mapillary-Fotos |
| `ja` | 3 | nur Mapillary-Fotos ohne Panorama (`regular`) |

### Busspur mit Radfreigabe

Wie im Abgleich 2025 gewinnt eine Busspur mit Radfreigabe (`sharedBusLane*`) gegen einen unbeschilderten Radweg daneben: Die Busspur wird erfasst, der Radweg muss nicht befahren werden (`bedarf = nein`, `grund = Busspur mit Radfreigabe`).

- **Radweg**: `cycleway_adjoining*`, `cycleway_isolated`, `footAndCyclewayShared*`, `footAndCyclewaySegregated*` ohne Z 237, 240 oder 241 in `traffic_sign`.
- **An der Mittellinie erfasst**: dieselbe Seite desselben OSM-Wegs wie die Busspur.
- **Separat erfasst**: mindestens 80 % des Radwegs liegen in Fahrtrichtung rechts der Busspur, höchstens 20 m von der Straßen-Mittellinie entfernt und höchstens 30° dazu gedreht. Der Straßenname wird nicht verglichen, weil separate Wege oft keinen tragen.

Wird später mehr Beschilderung erfasst, entfallen weniger Wege.

### Zwischen zwei Richtungsfahrbahnen

Bei getrennten Richtungsfahrbahnen liegt die Radinfrastruktur außen. Ein Weg ohne Radinfrastruktur auf dem Mittelstreifen muss deshalb nicht befahren werden (`bedarf = nein`, `grund = zwischen Richtungsfahrbahnen`). Beispiel: der Gehweg [way/1228388287](https://www.openstreetmap.org/way/1228388287) zwischen Engeldamm und Bethaniendamm.

Ein Weg entfällt, wenn alles zutrifft:

- Er hat keine Radinfrastruktur-Kategorie (Gehweg, Pfad, Zufahrt; Radwege auf dem Mittelstreifen bleiben).
- Mindestens 80 % seiner Länge liegen links einer Einbahn-Fahrbahn in seiner Richtung und links einer Einbahn-Fahrbahn in Gegenrichtung, jeweils höchstens 50 m entfernt und höchstens 30° dazu gedreht.
- Beide Fahrbahnen geben für ihre linke Seite ausdrücklich keine Radinfrastruktur an (TILDA `bikelane_left = data_no`).

Die Regel trifft auch Uferwege zwischen zwei Uferstraßen (z. B. am Landwehrkanal zwischen Schöneberger Ufer und Reichpietschufer).

## Strecken

`merge_lines.py` verbindet die Wege mit Bedarf, damit beim Befahren zusammenhängende Strecken statt vieler kurzer Stücke entstehen. Die Schwellen stehen oben im Skript.

1. **Auf die Straßenseite versetzen**: An der Mittellinie erfasste Radwege (`way/123/cycleway/left`) liegen in TILDA auf der Mittellinie, links und rechts also aufeinander. Sie werden um `offset` (halbe Straßenbreite) zur Seite versetzt, damit sichtbar ist, ob eine oder beide Seiten befahren werden müssen. Linke Seiten laufen danach in Fahrtrichtung.
1. **Fortsetzung suchen**: Zwei Wegenden werden verbunden, wenn das zweite in Verlängerung des ersten liegt: höchstens 40 m entfernt, höchstens 30° abgeknickt und höchstens 5 m seitlich versetzt (damit die Straßenseite nicht wechselt). 40 m reichen über eine Einmündung hinweg; mit 20 m blieb z. B. die Pallasstraße an jeder Einmündung getrennt. Die Richtung wird doppelt bestimmt, aus den letzten 10 m und aus den letzten 50 m des Wegs; es reicht, wenn eine von beiden passt. Wege schwenken an Einmündungen oft auf den letzten Metern aus, laufen dahinter aber gerade weiter.
2. **Eindeutig**: Jedes Ende wird nur einmal verbunden. Bei mehreren Kandidaten gewinnt die nächste und geradeste Fortsetzung.
2. **Brücken**: Kurze Wege ohne Bedarf (z. B. Querungen an Einmündungen) schließen eine Lücke zwischen zwei Wegen mit Bedarf, wenn sie zusammen höchstens 50 m lang sind. Eine direkte Fortsetzung mit Bedarf geht immer vor. `prioritaet_stats` nennt diese Kilometer als „ohne Bedarf“.
3. **Prioritäten**: Wege aller Prioritäten werden verbunden. Ausnahme: Ein zusammenhängendes Stück mit Priorität 3 ab 1 km oder mit Priorität 2 ab 2 km bleibt eine eigene Strecke. `prioritaet_stats` nennt die Kilometer je Priorität.
4. **Lücken** werden mit einer geraden Linie geschlossen, die Strecke wird danach vereinfacht.
5. **Kurze Reste**: Strecken unter 30 m entfallen, unabhängig von der Priorität.
6. **Quer zum Netz**: Strecken, die das Netz nur queren, entfallen. Eine Strecke läuft an einer Stelle entlang des Netzes, wenn sie dort höchstens 60° von der Richtung einer nahen Netzkante abweicht; liegt weniger als die Hälfte der Strecke entlang des Netzes, entfällt sie (`ALONG_*` in `build.py`).
7. **Ohne Radinfrastruktur**: Strecken, in denen kein Weg mit Bedarf eine Radinfrastruktur-Kategorie hat (reine Gehwege, Pfade, Treppen, Zufahrten), bleiben erst ab 100 m. Kürzere sind meist Verbindungsstücke, auf denen keine Radinfrastruktur zu erwarten ist.

Entfallene Strecken stehen mit dem Attribut `grund` in `strecken_entfernt.geojson`.

Attribute je Strecke:

| Attribut | Inhalt |
|---|---|
| `id` | Schlüssel aus erster und letzter OSM-ID und der Anzahl der Wege (`w123-w456-n7`). Linke und rechte Seite derselben Straße teilen sich die OSM-IDs; die zweite Strecke bekommt dann `-2` angehängt |
| `osm_ids` | OSM-IDs der Wege in Reihenfolge entlang der Strecke, durch Semikolon getrennt |
| `name` | Straßenname mit dem größten Längenanteil |
| `prioritaet` | Dringlichste Priorität der Wege (kleinste Zahl) |
| `prioritaet_stats` | Aufteilung, z. B. `3,05 km, davon 1,00 km Prio 1, 2,00 km Prio 2, 0,05 km ohne Bedarf` |
| `laenge_m`, `anzahl_teile` | Länge inkl. geschlossener Lücken, Anzahl der Wege |
| `befahrung_links_markdown` | Markdown-Links zur Mapillary-Abdeckung (Kartenmitte = Streckenmitte) und zum Routing (Streckenanfang bis -ende). Beide Karten zeigen den vizsim-Abgleich der letzten 30 Monate, nicht den Stichtag 2024-01-01 |

Die übrigen Attribute je Weg stehen in `wege_alle.geojson`.

## Ausgabe (`output/`, nicht versioniert)

| Datei | Inhalt |
|---|---|
| `strecken.geojson` | Strecken zum Befahren: Wege mit `bedarf=ja`, verbunden |
| `strecken_entfernt.geojson` | Strecken, die nach dem Verbinden entfallen, mit `grund` (kürzer als 30 m, quer zum Netz, ohne Radinfrastruktur und kürzer als 100 m) |
| `wege_mit_bedarf.geojson` | Einzelne Wege mit `bedarf=ja` |
| `wege_alle.geojson` | alle Wege am Netz inkl. Klassifizierung |
| `statistik.json` | Kilometer je Klasse, Parameter und Datenstände |
| `kandidaten_*.geojson` | nur mit gespeicherter Prüfliste, siehe [Abgleich mit der Prüfliste](#abgleich-mit-der-prüfliste) |

Attribute je Weg:

| Attribut | Inhalt |
|---|---|
| `id`, `osm_id` | TILDA-ID (`way/123` oder `way/123/cycleway/left`) und OSM-ID |
| `quelle` | TILDA-Layer |
| `road`, `category`, `name`, `lifecycle`, `operator_type` | aus TILDA |
| `mapillary_coverage` | `pano`, `regular` oder leer |
| `anteil_am_netz` | Längenanteil im Netzpuffer (0.5–1) |
| `element_nr`, `radverkehrsnetz`, `strassenklasse`, `bezirksnummer`, `strassenname` | nächste Netzkante |
| `laenge_m` | Länge |
| `kfz_bild`, `bedarf`, `prioritaet`, `grund` | Klassifizierung |

`id` ist der eindeutige Schlüssel. `osm_id` ist es nicht: Eine Straße (`way/123`) und ihre Radwege links und rechts (`way/123/cycleway/left`, `way/123/cycleway/right`) teilen sich dieselbe OSM-ID.

## Abgleich mit der Prüfliste

Die TILDA-Prüfliste „Foto-Befahrung“ (Region infravelo, Production, Liste 1) ist der Stand, mit dem gearbeitet wird: Die Einträge haben einen Prüfstatus und Kommentare, ein neuer Lauf von `build.py` ersetzt sie deshalb nicht. Stattdessen vergleicht jeder Lauf alle Wege mit Bedarf mit der Liste und schreibt die Strecken, die ihr fehlen, als Kandidaten für neue Einträge.

1. **Prüfliste speichern** nach `data/pruefliste_<datum>.geojson` (nicht versioniert, in `.gitignore` eintragen; die Wege eines Uploads als `data/pruefliste_wege_<datum>.geojson` ebenfalls aufheben): in TILDA als GeoJSON herunterladen oder mit dem MCP-Tool `review_entries_list` (TILDA-Admin, Production, `regionSlug` infravelo, `listId` 1) abrufen. `pruefliste.py` liest beide Formate. `build.py` nimmt die neueste Datei, `--pruefliste` eine andere.
2. **`build.py` laufen lassen.** Ein Weg gilt als bekannt, wenn mindestens 50 % seiner Länge im 5-m-Puffer um einen Eintrag liegen, egal mit welchem Status („Ungeprüft“, „Zu befahren“, „Erledigt / Obsolet“): Auch erledigte und verworfene Stellen kommen nicht wieder. Verglichen wird auf der Straßenseite (versetzte Wege wie in den Strecken), damit die andere Straßenseite nicht als bekannt zählt. Der Puffer ist schmaler als eine Straße breit ist; am Lauf vom 2026-10-09 gemessen findet er alle hochgeladenen Wege wieder.
3. **Umgezeichnete Mittellinien-Radwege ignorieren.** Radwege, die in OSM an der Straßen-Mittellinie erfasst sind (`cycleway:right=track`), sind in TILDA abgeleitete Wege (`id` wie `way/123/cycleway/right`), die Linie der Prüfliste liegt um die halbe Straßenbreite versetzt. Werden sie als eigener Weg gezeichnet, verschwindet der abgeleitete Weg, und der neue Weg liegt einige Meter neben der Linie der Liste. Er wird ignoriert, wenn alle Bedingungen gelten:
   - Er läuft zu mindestens 50 % im 10-m-Puffer um einen abgeleiteten Weg eines früheren Uploads (`data/pruefliste_wege_<datum>.geojson`), auf dessen Straßenseite versetzt. Die andere Straßenseite zählt nicht.
   - Dieser abgeleitete Weg fehlt im aktuellen TILDA-Export.
   - Die Straße dieses Wegs steht in einem Eintrag der Liste (`osm_ids`).
   - Beide Kategorien gehören zur selben Klasse: „Radweg im Seitenraum“ (`cycleway_adjoining`, `footAndCyclewaySegregated_adjoining`, `footAndCyclewayShared_adjoining`) oder „Gehweg, Rad frei“ (`footwayBicycleYes_adjoining`); andere Kategorien müssen gleich sein. Wege ohne Radinfrastruktur-Kategorie bleiben Kandidaten.

   Die ignorierten Wege stehen mit Grund (`pruefliste_ignoriert`: neue und alte Kategorie, alter Weg, Eintrag mit Status) in `output/kandidaten_ignoriert.geojson`. Fehlen die Upload-Dateien, entfällt dieser Schritt mit Warnung.
4. **Kandidaten**: Die Wege mit Bedarf, die die Liste nicht kennt, werden wie im Hauptlauf zu Strecken verbunden (mit denselben Regeln für kurze Reste, Strecken quer zum Netz und ohne Radinfrastruktur). Die Ausgabe bekommt `nachtrag` (Datum, `--nachtrag`, Standard heute) und `nachtrag_grund` aus der nächsten Netzkante: ihre Herkunft (`Radfernweg/Radroute`, `Radroute, manuell ergänzt`, `Radroute, neu gezeichnet`), sonst was der Netzstand geändert hat (`Neu im Radverkehrsnetz`, `Netzklasse geändert`, aus `netzstaende/kanten.csv`), sonst `bestehendes Netz` (z. B. ein neuer Weg in OSM oder Fotos, die aus dem Zeitfenster gefallen sind).
5. **Ansehen**, z. B. in PlacemarkPlay: `output/kandidaten_strecken.geojson`. Erst danach und nur auf Anweisung kommen sie in die Liste: je Strecke ein Eintrag mit dem MCP-Tool `review_entries_create` (vorher `env_info` prüfen). Die Einträge erscheinen als „Ungeprüft“ und manuell angelegt; vorhandene Einträge bleiben unverändert. Danach die Liste neu speichern, damit der nächste Lauf die neuen Einträge kennt.

Gibt es keine Kandidaten, schreibt `build.py` keine Kandidaten-Dateien. Kandidaten eines früheren Laufs löscht es vorher, damit nichts zweimal in die Liste kommt. `wege_alle.geojson` zeigt je Weg `anteil_pruefliste` und `pruefliste_status` (Status des Eintrags, der ihn kennt). `statistik.json` nennt unter `pruefliste` die Kandidaten je `nachtrag_grund`.

Die Prüfliste bietet Properties mit höchstens 12 Werten, die sich wiederholen, als Filter mit Checkboxen an; eine fehlende Property zählt als leer. `nachtrag` trennt deshalb die Nachträge (Datum) von den Einträgen des ursprünglichen Uploads (leer), `nachtrag_grund` die Herkunft.

| Datei | Inhalt |
|---|---|
| `kandidaten_strecken.geojson` | Strecken, die der Prüfliste fehlen, Attribute wie `strecken.geojson` plus `nachtrag`, `nachtrag_grund` |
| `kandidaten_strecken_entfernt.geojson` | entfallene Kandidaten-Strecken mit `grund` |
| `kandidaten_ignoriert.geojson` | Wege mit Bedarf, die als umgezeichnete Mittellinien-Radwege ignoriert werden, mit `pruefliste_ignoriert` |

### Stand der Nachträge

| `nachtrag` | Prüfliste | Einträge |
|---|---|---|
| – | Production, Liste 1 „Foto-Befahrung“, 1664 Einträge | ursprünglicher Upload aus dem Lauf vom 2026-10-09, 1664 Strecken, 770,6 km |
| 2026-12-04 | Production, Liste 1 (vorher 1730 Einträge inkl. 66 von Hand, danach 1920) | 190 Strecken, 85,7 km an den Kanten, die seit dem 2026-10-09 ins Netz kamen: Radroute, neu gezeichnet 74 (40,3 km); sonstige Netzänderung 71 (26,3 km); Radfernweg/Radroute 36 (16,4 km); Radroute, manuell ergänzt 9 (2,7 km) |

Staging hat keine Liste „Foto-Befahrung“; die Nachträge stehen nur auf Production.

## Entscheidungen

- **Eigener Ordner, eigene Daten**: Die Auswertung hängt fachlich am Projekt, soll aber unabhängig neu laufen können. Der TILDA-Export der Prozessierung bleibt davon unberührt.
- **Fotos ab 2024**: Fester Stichtag 2024-01-01, nachgerechnet in `mapillary-abdeckung/`. Das rollierende 30-Monats-Fenster von vizsim würde Fotos aus 2024 nach und nach verlieren.
- **Panoramen zählen, einfache Fotos nicht**: Nur `pano` gilt als abgedeckt. Wege mit `regular` bleiben mit niedrigster Priorität (3) im Bedarf, damit sie später ebenfalls befahren werden können.
- **Kfz-Befahrung 2025**: Befahren wurden öffentliche Straßen, keine Zufahrten, Wirtschaftswege oder Privatstraßen. Führungen direkt auf der Fahrbahn sind auf den Fotos sichtbar. Im Seitenraum (z. B. Hochbordradweg, gemeinsamer Geh- und Radweg) hängt die Sicht von parkenden Fahrzeugen ab, deshalb `unsicher` und Priorität 2.
- **Querungen** gelten als sichtbar, weil sie auf der Fahrbahn liegen.
- **Kaum Filter nach Wegeart**: Auch Gehwege, Pfade und Treppen bleiben enthalten. Dort kann neue Radinfrastruktur entstehen, z. B. ein neuer Radweg im Park.
- **Nur das Kartierungs-Netz**: Kanten, die 2025 schon bearbeitet wurden (Radvorrangnetz), entfallen. Für sie liegen Fotos und Daten vor.
- **Autobahnen gehören nicht zum Netz**: Das Hauptstraßennetz enthält rund 230 km Autobahn und Zubringer. Sie werden schon in `ren-network/merge_networks.py` entfernt, damit alle Auswertungen dasselbe bereinigte Netz nutzen.
- **Puffer nach Straßenklasse** statt einheitlich 25 m, um Wege zu vermeiden, die nur neben der Straße liegen.
- **Wege unter 20 m entfallen**: Das war die Hälfte der Wege mit Bedarf, aber nur 9 % der Länge (vor allem kurze Gehwegstücke und Treppen).
- **Falsch-Positive sind in Ordnung**: Die Auswahl am Netz ist bewusst großzügig; unpassende Wege werden später gekürzt oder entfernt.
- **Keine Foto-Links im Datensatz**: Links zu Mapillary, Google Street View und Apple Look Around erzeugt der befahrungs-tracker.

## Offen

- Datum der letzten Aufnahme je Weg (bräuchte die Mapillary-API), bewusst zurückgestellt.
- Schwelle für die Auswahl am Netz (50 % im Puffer; eine niedrigere Schwelle bringt vor allem abzweigende Gehwege und Zufahrten).
- Auswahl über Datensatz B statt über den Puffer: B nennt je Netzkante und Richtung die OSM-Wege, die das Matching zugeordnet hat (`tilda_id`, `tilda_ids`). Auf dem Lauf vom 2026-12-10 liegen 641 der 742 km mit Bedarf auf Wegen aus B; die übrigen 102 km sind vor allem Gehwege und Pfade ohne Radinfrastruktur neben dem Netz (60 km) und Gehwege „Rad frei“ (29 km).
