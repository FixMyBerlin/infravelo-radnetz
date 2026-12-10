# Anforderungen für die Properties

**Hinweis: Dieses Dokument ist nicht zwangsläufig noch aktuell!**

## Attribute, die von der Kante übertragen werden

Siehe https://docs.google.com/spreadsheets/d/1GjvJZkBGIGyeYdw9z1yKYb7YLZZsugQgkQmAKlVwc_E/edit?gid=0#gid=0
- `elem_nr`
- `vonNK`
- `bisNK`
- `laenge`
- `ri` (Richtung)
- `bez_nr` (Bezirksnummer)
- `str_name`
- `radverkehrsnetz` (Radvorrangnetz, Radergänzungsnetz, Kein Radverkehrsnetz vorhanden; in C mit `radverkehrsnetz_anteile`, siehe README.md, Netzattribute)
- `routen_fernradweg` (Routennamen aus `data/netzquellen/touristisches_radnetz.gpkg`, mehrere je Kante mit „; “ getrennt, leer = „Kein Radfernweg vorhanden“; zugeordnet in `netzanpassungen/match_cycle_routes.py` und der App Netzanpassungen; beim RVN 2025 leer; Namensabweichungen zur Leistungsbeschreibung im Docstring von `helpers/routen_fernradweg.py`; in C mit `routen_fernradweg_anteile`, siehe README.md, Netzattribute)
- `hauptverkehrsstrasse` (ja, nein; Straßenklasse I bis III aus `data/netzquellen/hauptstrassennetz.gpkg`, bestimmt in `ren-network/merge_networks.py`; beim RVN 2025 leer; in C mit `hauptverkehrsstrasse_anteile`, siehe README.md, Netzattribute)

## Attribute, die von TILDA Daten übertragen werden

### `verkehrsri` (Verkehrsrichtung (Radverkehr))

**Werte:**
- `Einrichtungsverkehr`
- `Zweirichtungsverkehr`

**Definition**
- Datensatz: `bikelanes`:
  - `oneway=yes` => Einrichtungsverkehr
  - `oneway=no` => Zweirichtungsverkehr
  - `oneway=car_not_bike` => Zweirichtungsverkehr
  - `oneway=assumed_no` => (QA)
  - `oneway=implicit_yes` => (QA)

- Datensatz: `roads` und Datensatz: `paths`:
  - `oneway=nil` => Zweirichtungsverkehr
  - `oneway=yes` => Einrichtungsverkehr
  - `oneway=yes_dual_carriageway` => Einrichtungsverkehr
  - `oneway=no` => Zweirichtungsverkehr
  - `oneway_bicycle=no` => Zweirichtungsverkehr


### `fuehr` (Art der Radverkehrsführung)

**Werte + Definition:**

- `Radfahrstreifen`
  - => bikelanes: `category=cyclewayOnHighway_exclusive`
- `Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)`
  - => bikelanes: `category=sharedBusLaneBikeWithBus`
  - QA-Story: Validate traffic_signs for this category
- `Geschützter Radfahrstreifen`
  - => bikelanes: `category=cyclewayOnHighwayProtected`
- `Schutzstreifen`
  - => bikelanes: `category=cyclewayOnHighway_advisory`
- `Fahrradstraße /-zone (Z 244)`
  - => bikelanes: `category=bicycleRoad,  bicycleRoad_vehicleDestination"` (OR)
- `Radweg`
  - => bikelanes: `category=footAndCyclewayShared_*,  footAndCyclewaySegregated_*,  cycleway_adjoining, cyclewaySeparated_*` (OR LIKE)
- `Gemeinsamer Geh- und Radweg mit Z240`
  - => bikelanes: `category="footAndCyclewayShared_* + traffic_sign INCLUDES 240` (AND)
- `Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022-10)`
  - => bikelanes: `category=sharedBusLaneBusWithBike`
  - QA-Story: Validate traffic_signs for this category
- `Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)`
  - => bikelanes: `category=footwayBicycleYes + traffic_sign INCLUDES 239 + traffic_sign INCLUDES 1022-10` (AND)
- `Fußgängerzone "Radverkehr frei" (Z242 mit Z1022-10)`
  - => bikelanes: `category=pedestrianAreaBicycleYes + traffic_sign INCLUDES 242 + traffic_sign INCLUDES 1022-10` (AND)
- `Mischverkehr mit motorisiertem Verkehr`
  - => roads
- `Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)`
  - => roadsPathClasses

- `[TODO]Klärung notwendig`
  - => bikelanes: `category=needsClarification`

**Datenstandardnr. (`fuehr_nr`, Attribut 13 der Leistungsbeschreibung, Text)**, abgeleitet aus dem finalen `fuehr` (bei Radweg aus `verkehrsri`) in `helpers/datenstandard.py`:

| `fuehr` | `fuehr_nr` |
| --- | --- |
| Radfahrstreifen, Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32), Geschützter Radfahrstreifen (in B auch die Varianten „Radfahrstreifen (OSM:Kurzer Schutzstreifen)“ und „(OSM:Schutzstreifen an Haltestelle)“) | 200 |
| Schutzstreifen | 103 |
| Fahrradstraße /-zone (Z 244) | 101 |
| Radweg, `verkehrsri` Einrichtungsverkehr | 301 |
| Radweg, `verkehrsri` Zweirichtungsverkehr | 302 |
| Gemeinsamer Geh- und Radweg mit Z240 (egal welche `verkehrsri`) | 401 |
| Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10) | 402 |
| Mischverkehr mit motorisiertem Verkehr | 100 |
| Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze) | 500 |
| alles andere (Bussonderfahrstreifen, Fußgängerzone, Kreuzungsweg, Kreuzungsweg (Konvertiert), `[TODO]`, Keine Radinfrastruktur vorhanden, Radweg ohne `verkehrsri`) | NULL |

Typografische Bindestriche (U+2010 bis U+2013, z. B. „Z1022‐10“) und „…“ gelten beim Nachschlagen wie „-“ und „...“.

### `pflicht` (Benutzungspflicht der RVA)

**Werte + Definition:**

> Vorliegen einer Benutzungspflicht der RVA (Z237, 240, 241)

Vorgehen im Detail TBD. Wir starten mal mit dieser einfachen Lösung. Es könnte aber sein, dass wir für bestimmte fuehr-Werte stattdessen das Feld leer lassen.

- `Ja`
  - => bikelanes: `traffic_sign INCLUDES 237, 240, 241`
- `Nein`
  - => bikelanes: `traffic_sign DOES NOT INLCUDE 237, 240, 241`
  - => roads*: immer "Nein"

### `ofm` (Oberflächenmaterial der RVA)

**Werte + Definition:**

- "Asphalt"
  - => `surface=asphalt`
- "Beton (Platte etc.)"
  - => `surface='concrete', 'concrete:plates', 'concrete:lanes',`
- "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)"
  - => `surface=paving_stones OR mosaic_sett OR small_sett OR large_sett`
- "Kopfsteinpflaster / Großstein"
  - => `surface=sett OR cobblestone OR bricks OR stone`
- "Ungebunden"
  - => `surface='unpaved', 'ground', 'grass', 'sand', 'compacted', 'fine_gravel', 'gravel',`

NOTE: Andere Begriffe loggen lassen.
In processing/topics/helper/sanitize_tags.lua haben wir noch andere Begriffe, die ggf. vorkommen können.
Wir müssen das entweder nochmal abgleichen, oder loggen wenn neue Begriffe vorkommen.

**Datenstandardnr. (`ofm_nr`, Attribut 18 der Leistungsbeschreibung, Text)**, abgeleitet aus dem finalen `ofm` in `helpers/datenstandard.py`:

| `ofm` | `ofm_nr` |
| --- | --- |
| Asphalt | 110 |
| Beton (Platte etc.) | 120 |
| Gepflastert (Berliner Platte, Mosaik, Kleinstein...) | 131 & 140 |
| Kopfsteinpflaster / Großstein | 132 |
| Ungebunden | 300 |
| Sonstige, NICHT-GEFUNDEN, [TODO] Fehlt, NULL | NULL |

### `farbe` (Durchgehende farbliche Beschichtung)

- "Ja"
  - => `surface_color=red OR green` (OR)
- "Nein"
  - Rest

### `protek` (Art der physischen Protektion)

Ist nur bei `Geschützter Radfahrstreifen` (`category=protectedCyclewayOnHighway`) relevant.

- "Poller (auf Sperrfläche)"
  => `separation:left=bollard + buffer:left=1 (inkl. Linien) + marking:left=barred_area`
    KLÄREN: Was ist, wenn es nicht die Sperrfläche ist? Also bspw. durchgezogene Linie.
    KLÄREN: Was tun bei Poller mit Linie, Poller zwischen zwei Linien
- "Schwellen (auf Sperrfläche)"
  => `separation*=bump`
    SIEHE OBEN
- "Leitboys (flexibel, auf Breitstrich, ohne Sperrfläche)"
  => `separation*=vertical_panel + buffer:left=no`
    `buffer:left=no|0`
    Hinweis: Wir prüfen nicht explizit den Breitstrich
- "Ruhender Verkehr (mit Sperrfläche)"
  => `traffic_mode:left=parking + marking:left=barred_area`
    KLÄREN: Was wenn nur Linie
    HINWEIS: Wenn Poller als Trennung zwischen ruhendem Verkehr und greifen die Poller
      `separation:left=poller + traffc_mode:left=parking`
- "Sonstige (z.B. Pflanzkübel, Leitplanke)"
  => `separation*=planter,guard_rail, TODO`
    KLÄREN: Poller ohne Sperrfläche hier rein?
- "nur Sperrfläche"
  => `markings:left=barred_area + separation:left=no + buffer:left=ZAHL`
    KLÄREN: Doppelte Linien als Sperrfläche oder Sonstiges verstehen? Analog "Ruhender Verkehr (mit Sperrfläche)"
- "Ohne"
  => `separation:left=no|nil`


### `trennstreifen` (Sicherheitstrennstreifen bei rechtsseitig ruhendem Verkehr)

>Das Vorhandensein eines Sicherheitstrennstreifens zum in Fahrtrichtung rechtsseitigen ruhenden Verkehr ist zu erfassen. Vergleiche hierzu die Regelpläne 311 und 312.

   > **❗ Achtung:** Hier muss noch die Betrachtung von Fahrradstraßen rein, da diese beidseitig einen Trennstreifen benötigen.

- "Ja"
  - Wenn `traffic_mode:right=parking + marking:right=dashed_line|solid_line + (cycleway:right:)buffer:right=0.6`
- "Nein"
  - Rest
  - "Es wird darauf hingewiesen, dass Sicherheitstrennstreifen im Regelfall nur bei Schutzstreifen, Radfahrstreifen und Fahrradstraßen auftreten. 	"
- "entfällt"
  - …(kein rechtsseitig ruhender Verkehr) 
  - Das Attribut ist immer zu erheben, wenn kein rechtsseitig ruhender Verkehr vorliegt, ist „entfällt“ anzugeben. 

### `nutz_beschr` (Nutzungsbeschränkung aufgrund baulicher Mängel)

> Ziel ist die Erhebung von angezeigten Nutzungsbeschränkungen von RVA. Es soll hierbei unterschieden werden, ob eine bestehende Radverkehrsinfrastruktur physisch für die Nutzung gesperrt ist (beispielsweise durch eine Absperrschranke (Z 600)), ob die Nutzung eingeschränkt ist (beispielsweise ein Zusatzzeichen „Radwegschäden“), oder ob keine Beeinträchtigung vorliegt. 
> Es wird davon ausgegangen, dass diese Nutzungsbeschränkung meist zu Beginn einer Kante vorliegt. In Einzelfällen kann dies aber auch innerhalb einer Kante geschehen. 

- "Physische Sperre (Absperrschranke (Z600) oder sonstige Zufahrtssperre (z.B. Poller)) "
  - TODO: Orte gesondert vermerken
- "Schadensschild/StVO Zusatzeichen (Straßenschäden, Gehwegschäden, Radwegschäden) "
  - `traffic_sign=Straßenschäden`, `traffic_sign=Gehwegschäden`, `traffic_sign=Radwegschäden`
  - UND `source:traffic_sign:mapillary=ID`
- "Radverkehr nicht erlaubt (access_bicycle=<Wert>)" (Erweiterung 2026-11, mit infraVelo abzustimmen)
  - aus TILDA `routing.access_bicycle`: `no`, `destination`, `private`, `customers`, `delivery`, `permit`, `agricultural_or_forestry`
  - Solche Wege bleiben im Ergebnis und werden im Matching wie andere Wege behandelt, damit sichtbar wird, wo ein Weg für den Radverkehr geöffnet werden könnte.
  - In Datensatz C gilt die Regel für den schlechtesten Fall über die ganze Kante; `nutz_beschr_anteile` zeigt, auf welchem Anteil der Kante die Beschränkung liegt (siehe unten).
  - Mehrere Beschränkungen stehen nebeneinander, getrennt mit `; `.
- "keine"

### Zusatzfelder in Datensatz C: `<attr>_anteile` (Erweiterung 2026-11)

Eine Kante besteht oft aus mehreren Abschnitten mit unterschiedlicher Führungsform. `fuehr` ist die Führungsform mit der größten Länge. Die anderen Attribute werden über alle Abschnitte bestimmt und können deshalb von einer anderen Führungsform stammen, z. B. die kleinste Breite von einem Schutzstreifen an einer Kante, die als Gehweg geführt wird.

Für `fuehr`, `verkehrsri`, `pflicht`, `breite`, `ofm`, `farbe`, `protek`, `trennstreifen`, `nutz_beschr`, `zustand_nach_osm` und `tempolimit_nach_osm` zeigt `<attr>_anteile`, woraus der Wert der Kante entsteht. Die Felder ändern keinen Wert.

- Jeder Eintrag: Anteil an der Länge der Abschnitte, die Ausprägung, in Klammern die Führungsform(en) der Abschnitte mit dieser Ausprägung (nicht bei `fuehr`) und ein Zusatz. Getrennt mit `; `. Kreuzungswege (beide Arten) heißen hier „Kreuzungsbereich“.
- Reihenfolge: Der erste Eintrag ist der Wert der Kante, danach die übrigen Ausprägungen, größter Anteil zuerst. Ist das Feld der Kante leer, gibt es keinen solchen Eintrag, und alle stehen nach Anteil.
- Kleinstwerte: Ausprägungen unter 1 % der Länge entfallen, außer dem Wert der Kante (der dann mit 1 % steht, z. B. eine kleinste Breite auf wenigen Metern). Die Einträge ergeben deshalb nicht immer 100 %.
- Zusatz `nicht gewertet, da Kreuzungsbereich` (ohne Führungsform): Werte von Kreuzungswegen bei `breite`, `tempolimit_nach_osm` und `zustand_nach_osm`, außer die Kante besteht nur aus Kreuzungswegen.

Beispiel `breite_anteile` (Warschauer Straße, Hinrichtung): `8 % 0,90 m (Radweg); 86 % 1,50 m (Radweg); 6 % 2,00 m (nicht gewertet, da Kreuzungsbereich)`. Alle drei Breiten liegen an Radweg-Abschnitten; die kleinste, 0,90 m, gilt für die Kante, obwohl sie nur 8 % der Länge ausmacht.

Bei „Keine Radinfrastruktur vorhanden“ sind die Zusatzfelder leer wie die Felder selbst; `fuehr_anteile` bleibt.

### Aggregation in Datensatz C: geltende Regeln

Datensatz C fasst alle Segmente einer Kante und Richtung (`element_nr`, `ri`) aus Datensatz B zu einer Kante zusammen (`processing/start_aggregation.py`). Diese Regeln gelten seit der Lieferung 2025 (die `tilda_*`-Felder kamen 2026-11 dazu). Sie bleiben unverändert, damit sich die gelieferten Daten nicht ändern (2026-11); nur `zustand_nach_osm` (bis 2026-11-30 `tilda_smoothness`) folgt seit 2026-11-24 dem längsten Abschnitt wie die Bewertung. Die Besonderheiten unten sind deshalb gewollt, keine Fehler.

| Attribut | Regel |
| --- | --- |
| `fuehr` | längster Abschnitt (Summe der Längen je Ausprägung), ohne „Kreuzungsweg“ und „Kreuzungsweg (Konvertiert)“, außer es gibt nur diese |
| `pflicht`, `ofm`, `farbe`, `protek`, Bezirk | längster Abschnitt |
| `breite` | kleinste Breite, ohne „Kreuzungsweg“ und „Kreuzungsweg (Konvertiert)“ |
| `trennstreifen` | schlechteste Ausprägung: „nein“ vor „ja“ vor „entfällt“ |
| `nutz_beschr` | schlechteste Ausprägung: „Physische Sperre (…)“ vor „Radverkehr nicht erlaubt (…)“ vor „Schadensschild/StVO Zusatzeichen (…)“ vor „keine“ |
| `verkehrsri` | Wert des ersten Segments |
| `radverkehrsnetz`, `routen_fernradweg`, `hauptverkehrsstrasse` | Netzattribute (seit 2026-11): je Kante genau ein Wert, weil `element_nr` je Netzkante eindeutig ist (Netzvertrag). Als Absicherung gilt bei mehreren Werten der Wert mit dem größten Längenanteil (bei `routen_fernradweg` die ganze Kombination, z. B. „Berlin-Dresden; Spreeradweg“, als Text), dazu `<attr>_anteile`; ohne Kreuzungsweg-Ausschluss und ohne Führungsformen in Klammern. Ist ein Attribut überall leer (RVN 2025: `routen_fernradweg`, `hauptverkehrsstrasse`), bleiben beide Spalten leer. |
| `fuehr_nr`, `ofm_nr` | nicht aggregiert: aus dem aggregierten `fuehr`, `verkehrsri` und `ofm` abgeleitet (Zuordnung bei `fuehr` und `ofm`), nach der Leerung bei „Keine Radinfrastruktur vorhanden“; ohne `_anteile` |
| `Länge` | Länge der zusammengefassten Geometrie in Metern, auf 10 cm gerundet (eine Nachkommastelle, laut Leistungsbeschreibung). In Datensatz B ebenso je Segment. |
| übrige `tilda_*` | alle verschiedenen Werte, sortiert, mit `;` verbunden |
| `tempolimit_nach_osm` | Tempolimit nach OSM (im Matching `tilda_maxspeed`, TILDA `maxspeed`): höchstes Tempo (Werte über 200 zählen nicht), ohne „Kreuzungsweg“ und „Kreuzungsweg (Konvertiert)“, außer es gibt nur diese |
| `zustand_nach_osm` | Attribut 23 „Zustand nach OSM“ (im Matching `tilda_smoothness`, TILDA `smoothness`): längster Abschnitt (Summe der Längen je Ausprägung), bei gleicher Länge die schlechtere Fahrqualität, ohne „Kreuzungsweg“ und „Kreuzungsweg (Konvertiert)“, außer es gibt nur diese. So bewertet auch `infravelo-radnetz-bewertung` (Annahme A17). |

Bei „Keine Radinfrastruktur vorhanden“ sind `ofm`, `protek`, `pflicht`, `breite`, `farbe`, `verkehrsri`, `trennstreifen`, `nutz_beschr` und `Kommentar` leer.

**Gewollte Besonderheiten:**

- **Keine Mindestlänge.** Die Regel für signifikante Änderungen (ab 50 m, Breite ab 30 cm, siehe `start_aggregation.py`) gilt für die Erfassung, nicht für die Auswertung. Auch ein kurzes Stück geht in die Aggregation ein: Ein 10 m schmales Stück an einer Baumscheibe bestimmt die Breite der ganzen Kante, ein kurzes „nein“ den Trennstreifen. Zur Einordnung (Datensatz B des Radvorrangnetzes vom Januar 2026, 10.246 Kanten und Richtungen): Mit einer 50-m-Regel hätten 360 Kanten eine größere Breite (Median +1,0 m) und 219 einen anderen Trennstreifen. Führungsform, Oberfläche und Protektion änderten sich nicht, weil der längste Abschnitt kurze Stücke ohnehin nicht wählt.
- **Jedes Attribut für sich.** Jedes Attribut wird unabhängig über alle Segmente bestimmt. Die Werte einer Kante können deshalb aus verschiedenen Segmenten und Führungsformen stammen, z. B. die kleinste Breite von einem kurzen Schutzstreifen an einer Kante, deren `fuehr` „Sonstige Wege“ ist. `<attr>_anteile` zeigt, woher ein Wert kommt.
- **Kreuzungsbereich.** Kreuzungswege sind Wege der TILDA-Kategorie `crossing` (`fuehr` „Kreuzungsweg“) und Abschnitte von Radweg, Radfahrstreifen, Schutzstreifen, Busstreifen oder gemeinsamem Geh- und Radweg unter 50 m, die zu mindestens 60 % im Radius eines betrachteten Knotenpunkts liegen (`fuehr` „Kreuzungsweg (Konvertiert)“, übrige Attribute wie vorher; `helpers/convert_segments_near_intersections.py`). Nur `fuehr`, `breite`, `tempolimit_nach_osm` und `zustand_nach_osm` behandeln sie gesondert (siehe Tabelle). Bei allen anderen Attributen zählen sie voll mit, auch mit ihrer Länge beim längsten Abschnitt; `verkehrsri` kommt oft von einem Kreuzungsweg, wenn er das erste Segment ist.
- **Kanten nur aus Kreuzungswegen.** Bei mehreren Segmenten bleibt `breite` leer, `Kommentar` bekommt „Breite nicht ermittelbar (nur Kreuzungswege vorhanden)“. Bei einem einzelnen Segment gilt das nur für `fuehr` genau „Kreuzungsweg“; ein einzelnes Segment „Kreuzungsweg (Konvertiert)“ behält seine Breite (111 Kanten und Richtungen im Radvorrangnetz, Stand Januar 2026).

### `Bemerkung`

- Wenn temporary=yes => Bemerkung "Weg als temporärer Weg eingetragen; vermutlich Baustellen-Weg"
- OSM-Description mit übernehmen(?) Aber da sind ein paar Hinweise drin, die nicht so relevant sind für diesen Datensatz. Sollten wir also ggf. mit einem Prefix versehen.
