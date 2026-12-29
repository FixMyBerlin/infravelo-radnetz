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
- `str_name` (`strassenname`; Name der Kante aus dem Netz, nicht aus OSM. Leer bei Kanten des Senatsnetzes ohne Namen, z. B. Wegen in Grünanlagen, und bei in der App gezeichneten Kanten. Die Validierung meldet das nicht als NULL.)
- `radverkehrsnetz` (Radvorrangnetz, Radergänzungsnetz, Kein Radverkehrsnetz vorhanden; in C mit `radverkehrsnetz_anteile`, siehe README.md, Netzattribute)
- `routen_fernradweg` (Routennamen aus `data/netzquellen/touristisches_radnetz.gpkg`, mehrere je Kante mit „; “ getrennt, leer = „Kein Radfernweg vorhanden“; zugeordnet in `netzanpassungen/match_cycle_routes.py` und der App Netzanpassungen; beim RVN 2025 leer; Namensabweichungen zur Leistungsbeschreibung im Docstring von `helpers/routen_fernradweg.py`; in C mit `routen_fernradweg_anteile`, siehe README.md, Netzattribute)
- `hauptverkehrsstrasse` (ja, nein; Straßenklasse I bis III aus `data/netzquellen/hauptstrassennetz.gpkg`, bestimmt in `ren-network/merge_networks.py`; beim RVN 2025 leer; in C mit `hauptverkehrsstrasse_anteile`, siehe README.md, Netzattribute)
- `kante_quelle` (nicht in der Leistungsbeschreibung: Herkunft der Kante, Senatsnetz, Detailnetz für Radfernweg (automatisch), Detailnetz für Radfernweg (von Hand), Neu gezeichnet; aus der Netzspalte `quelle`; ohne `_anteile`, siehe README.md, Netzattribute)
- `netz_aenderung` (not in the Leistungsbeschreibung: what the release in use changed for the edge, Neu im Radverkehrsnetz, Netzklasse geändert, Unverändert; from `netzstaende/kanten.csv`; without `_anteile`, see README.md, Netzattribute)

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
  - => bikelanes: `category=footAndCyclewayShared_*,  footAndCyclewaySegregated_*,  cycleway_adjoining*` (OR LIKE)
- `Gemeinsamer Geh- und Radweg mit Z240`
  - => bikelanes: `category="footAndCyclewayShared_* + traffic_sign INCLUDES 240` (AND)
  - Ohne Schild (`traffic_sign=none`) ist ein gemeinsamer Geh- und Radweg „Sonstige Wege“. Mit einem anderen Schild und bei fehlendem Tag ist er „Radweg“. Getrennte Geh- und Radwege sind immer „Radweg“.
  - **Schild nur in einer Richtung (`traffic_sign:forward` oder `traffic_sign:backward` enthält 240):** Nur diese Fahrtrichtung bekommt „Gemeinsamer Geh- und Radweg mit Z240“. Die andere folgt mit ihrem eigenen Schild derselben Regel: `none` ist „Sonstige Wege“, ein anderes Schild oder ein fehlender Tag „Radweg“. Im Einrichtungsverkehr zählt nur die Linienrichtung. Ist `traffic_sign` gesetzt, gilt es für beide Richtungen. Ohne Z240 zählen die Richtungstags nicht für `fuehr`.
    - `scripts/prepare_tilda_routing.py` (`determine_fuehrung_by_direction`) schreibt dafür `fuehr_forward` und `fuehr_backward`, das Matching setzt den Wert der Fahrtrichtung `ri` ein (`fuehr_on` in `map-matching/src/model.rs`). Entscheidung: `docs/decisions/0001-signs-per-direction.md`.
    - Verbindungsstücke (`cycleway=link`) übernehmen von so einem Weg „Gemeinsamer Geh- und Radweg mit Z240“ für beide Richtungen.
  - Im Matching hat der Weg ohne Schild weiter den Rang der Radinfrastruktur und geht vor der Fahrbahn (`map-matching/config/default.toml`, `[[rules.tiers]]`).
  - **Schild fehlt (eine Regel für alle, `processing/helpers/verkehrszeichen.py`):** An gemeinsamen und getrennten Geh- und Radwegen (`footAndCyclewayShared_*`, `footAndCyclewaySegregated_*`, ohne Kreuzungswege) entscheidet das Schild über `fuehr` und `pflicht`. Es fehlt, wenn der OSM-Weg weder `traffic_sign` noch `traffic_sign:forward` oder `:backward` hat; `traffic_sign=none` ist ein Wert. Wege im Bau zählen nicht. Die Validierung (B-VERKEHRSZEICHEN) und die Liste `osm-cleanup/traffic-sign-*` nutzen diese Regel; `processing/test_verkehrszeichen.py` prüft das.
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
  - => bikelanes: `category=footAndCyclewayShared_* + traffic_sign=none` (AND), auch für die Fahrtrichtung mit `none`, wenn Z240 nur in der anderen steht

- `[TODO]Klärung notwendig`
  - => bikelanes: `category=needsClarification`

- **Verbindungsstücke (`cycleway=link`, bikelanes: `category=cyclewayLink`)** sind keine eigene Radinfrastruktur. Sie verbinden meist einen Radweg mit der Fahrbahn und übernehmen `fuehr`, `pflicht`, `breite`, `ofm`, `farbe`, `protek`, `trennstreifen`, Schild, Oberfläche und Zustand des Wegs, von dem sie kommen (`inherit_link_attributes` in `processing/scripts/prepare_tilda_routing.py`).
  - Quelle ist der Weg, der in OSM an einem Ende anschließt: zuerst Radweg, Geh- und Radweg oder Gehweg/Fußgängerzone „Radverkehr frei“, dann ein Weg mit `[TODO]`, Sonstige Wege, Kreuzungsweg, Radinfrastruktur auf der Fahrbahn, zuletzt die Fahrbahn. Bei gleichem Rang der längere. Aneinanderhängende Verbindungsstücke zählen als eines.
  - Eigen bleiben ID, `verkehrsri`, `nutz_beschr` und Tempo. `tilda_category` bleibt `cyclewayLink`.
  - Im Matching gilt ein Verbindungsstück nur, wo weder Fahrbahn, Gehwegquerung noch echte Radinfrastruktur liegt (`map-matching/config/default.toml`, `[[rules.prefer]]`).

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

Das Schild gilt je Fahrtrichtung (Entscheidung: `docs/decisions/0001-signs-per-direction.md`): `traffic_sign` für beide, `traffic_sign:forward` und `traffic_sign:backward` nur für ihre Richtung. Eine Richtung ohne Tag ist „Nein“. Im Einrichtungsverkehr zählt nur die Linienrichtung. Technisch wie bei `fuehr`: `pflicht_forward` und `pflicht_backward` aus `scripts/prepare_tilda_routing.py`, das Matching setzt den Wert der Fahrtrichtung `ri` ein. Verbindungsstücke übernehmen „Ja“ für beide Richtungen.

Es könnte aber sein, dass wir für bestimmte fuehr-Werte stattdessen das Feld leer lassen.

- `Ja`
  - => bikelanes: `traffic_sign` oder das Schild der Fahrtrichtung `INCLUDES 237, 240, 241`
- `Nein`
  - => bikelanes: beide `DOES NOT INCLUDE 237, 240, 241`
  - => roads*: immer "Nein"

### `ofm` (Oberflächenmaterial der RVA)

**Werte + Definition:**

- "Asphalt"
  - => `surface=asphalt`
- "Beton (Platte etc.)"
  - => `surface='concrete', 'concrete:plates', 'concrete:lanes',`
- "Gepflastert (Berliner Platte, Mosaik, Kleinstein...)"
  - => `surface=paving_stones OR mosaic_sett OR small_sett OR bricks`
  - => `surface=large_sett OR sett OR stone`, wenn `description` den Hinweis `TILDA_sett_grinding` enthält (geschliffenes Kopfsteinpflaster)
- "Kopfsteinpflaster / Großstein"
  - => `surface=large_sett OR sett OR stone`
- "Ungebunden"
  - => `surface='unpaved', 'ground', 'grass', 'sand', 'compacted', 'fine_gravel', 'gravel',`

**Werte:** Die Zuordnung kennt nur Werte aus den Topic-Docs von TILDA (`surface` in [`roads.yaml`](https://github.com/FixMyBerlin/tilda-geo/blob/develop/topic-docs/roads_bikelanes/roads.yaml)). Andere OSM-Werte vereinheitlicht TILDA vorher, z. B. `cobblestone` zu `large_sett`.

**Steingröße:** TILDA teilt `surface=sett` nach `sett:length`: bis 8 cm `mosaic_sett`, bis 13 cm `small_sett`, darüber `large_sett`. Ohne lesbare Größe bleibt `sett`; das zählt als Großstein, bis die Größe in OSM erfasst ist. Bis Dezember 2026 stand `large_sett` fälschlich bei „Gepflastert“, auch in der Lieferung 2025 (https://github.com/FixMyBerlin/private-issues/issues/3961). Die Zuordnung steht auch in `graph-interface/bikegraph/sql/04_input.sql`.

**Geschliffenes Kopfsteinpflaster:** In Berlin wird Kopfsteinpflaster an einigen Orten abgeschliffen und ist danach eben. Es zählt als „Gepflastert“, die Nummer `ofm_nr` folgt daraus (131 & 140 statt 132). OSM hat dafür keinen eigenen Tag: Am Weg stehen `surface=sett` und in `description` der Text `Kopfsteinpflaster geschliffen (<Jahr>)`. TILDA macht daraus den Hinweis `TILDA_sett_grinding` in `description`, und `determine_ofm` liest ihn. Bei anderen Oberflächen ändert der Hinweis nichts, z. B. auf einem Asphaltstreifen neben dem Pflaster.
Stand 17.12.2026: Die Regel ist eingebaut, in OSM ist der Text aber noch an keinem Weg eingetragen. Er fehlt an 39 Wegen an sechs Orten (Liste: `osm-cleanup/ground-sett-2026-12/`). Bis sie erfasst sind und TILDA und die Verarbeitung neu gelaufen sind, stehen diese Wege weiter als „Kopfsteinpflaster / Großstein“ in den Datensätzen.

**Fehlt (eine Regel für alle, `processing/helpers/ofm.py`):** `ofm` fehlt, wenn es keine der fünf Klassen ist (NULL, „Sonstige“, „NICHT-GEFUNDEN“, „[TODO] Fehlt“). Pflicht ist es für alle Stücke außer Kreuzungswegen und „Keine Radinfrastruktur vorhanden“. In Datensatz B ist eine Lücke erst ab 50 m je Kantenrichtung zu erfassen (Leistungsbeschreibung 4.3.1). Die Validierung (B-OFM, C-OFM) und die MAID-Liste `osm-cleanup/surface-*` nutzen diese Regel; `processing/test_ofm.py` prüft das.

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

Ist nur bei `Geschützter Radfahrstreifen` (`category=cyclewayOnHighwayProtected`) relevant.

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
  - In Datensatz C gilt der schlechteste Fall über die ganze Kante ohne Kreuzungswege; `nutz_beschr_anteile` zeigt, auf welchem Anteil der Kante die Beschränkung liegt (siehe unten).
  - Mehrere Beschränkungen stehen nebeneinander, getrennt mit `; `.
- "keine"

### Zusatzfelder in Datensatz C: `<attr>_anteile` (Erweiterung 2026-11)

Eine Kante besteht oft aus mehreren Abschnitten mit unterschiedlicher Führungsform. `fuehr` ist die Führungsform mit der größten Länge. Die anderen Attribute außer `verkehrsri` werden über alle Abschnitte ohne Kreuzungswege bestimmt und können deshalb von einer anderen Führungsform stammen, z. B. die Breite von einem Schutzstreifen an einer Kante, die als Gehweg geführt wird.

Für `fuehr`, `verkehrsri`, `pflicht`, `breite`, `ofm`, `farbe`, `protek`, `trennstreifen`, `nutz_beschr`, `zustand_nach_osm` und `tempolimit_nach_osm` zeigt `<attr>_anteile`, woraus der Wert der Kante entsteht. Die Felder ändern keinen Wert.

- Jeder Eintrag: Anteil an der Länge der Abschnitte, die Ausprägung, in Klammern die Führungsform(en) der Abschnitte mit dieser Ausprägung (nicht bei `fuehr`) und ein Zusatz. Getrennt mit `; `. Kreuzungswege (beide Arten) heißen hier „Kreuzungsbereich“.
- Reihenfolge: Der erste Eintrag ist der Wert der Kante, danach die übrigen Ausprägungen, größter Anteil zuerst. Ist das Feld der Kante leer, gibt es keinen solchen Eintrag, und alle stehen nach Anteil.
- Kleinstwerte: Ausprägungen unter 1 % der Länge entfallen, außer dem Wert der Kante (der dann mit 1 % steht). Die Einträge ergeben deshalb nicht immer 100 %.
- Zusatz `nicht gewertet, da Kreuzungsbereich` (ohne Führungsform): Werte von Kreuzungswegen bei allen Attributen außer `fuehr`, außer die Kante besteht nur aus Kreuzungswegen.
- Zusatz `nicht gewertet, da Radfahrstreifen in Mittellage` (ohne Führungsform, nur `breite`): Die Breite dieser Abschnitte zählt nicht (siehe `breite` unten). Er steht auch an Abschnitten `ohne Wert`.

Beispiel `breite_anteile`: `86 % 1,50 m (Radweg); 8 % 0,90 m (Radweg); 6 % 2,00 m (nicht gewertet, da Kreuzungsbereich)`. Die 0,90 m sind kürzer als 50 m und zählen deshalb nicht; die Kante hat 1,50 m.

Bei „Keine Radinfrastruktur vorhanden“ sind die Zusatzfelder leer wie die Felder selbst; `fuehr_anteile` bleibt.

### Aggregation in Datensatz C: geltende Regeln

Datensatz C fasst alle Segmente einer Kante und Richtung (`element_nr`, `ri`) aus Datensatz B zu einer Kante zusammen (`processing/start_aggregation.py`). Die Regeln sind mit infraVelo abgestimmt. Sie folgen Abschnitt 4.3.1 der Leistungsbeschreibung: Sehr kurze Abschnitte bestimmen den schlechtesten Wert einer Kante nicht.

Für alle Attribute außer `fuehr` und Bezirk gilt (Regel 1): Kreuzungswege („Kreuzungsweg“ und „Kreuzungsweg (Konvertiert)“) zählen nicht, außer die Kante besteht nur aus ihnen; dann zählen sie wie jede andere Kante (Ausnahme: `breite`, siehe Besonderheiten). Das gilt für ein einzelnes Segment wie für mehrere. `fuehr` folgt Regel 1 mit eigener Funktion, der Bezirk zählt alle Segmente. „Mindestens 50 m“ (Regel 2) heißt: Alle Segmente mit diesem Wert zusammen sind mindestens 50 m lang, auch wenn sie nicht aneinander liegen (`MIN_SIGNIFICANT_LENGTH`). Erreicht kein Wert 50 m, gilt der Wert mit der größten Länge, bei gleicher Länge der schlechtere.

| Attribut | Regel |
| --- | --- |
| `fuehr` | längster Abschnitt (Summe der Längen je Ausprägung), ohne „Kreuzungsweg“ und „Kreuzungsweg (Konvertiert)“, außer es gibt nur diese |
| `pflicht`, `ofm`, `farbe`, `protek` | längster Abschnitt |
| Bezirk | längster Abschnitt über alle Segmente, auch Kreuzungswege |
| `breite` | kleinste Breite unter den Breiten mit mindestens 50 m. Fehlt die Breite auf zusammen mindestens 50 m, oder hat kein Segment eine Breite und fehlt sie auf einem (auch unter 50 m) einer Kante, deren Führungsform eine Breite braucht (nicht Mischverkehr, nicht „Keine Radinfrastruktur vorhanden“), steht dort „[TODO] Breite fehlt“ (Segmente ohne Kreuzungswege, Mischverkehr und „Keine Radinfrastruktur vorhanden“): Dort könnte die kleinste Breite liegen, und die Lücke ist in OSM nachzutragen. Die Regel, welches Segment eine Breite braucht, steht in `helpers/breite.py`; die Validierung (B-NULL `breite`) und die MAID-Breitenliste (`osm-cleanup/width-*`) nutzen dieselbe. Radfahrstreifen in Mittellage (`tilda_category` `cyclewayOnHighwayBetweenLanes`, `fuehr` bleibt „Radfahrstreifen“) zählen nicht für `breite` und `breite_fuehr`: Eine fehlende Breite ist keine Lücke, eine vorhandene zählt nicht; hat kein anderer Abschnitt eine Breite, bleibt das Feld leer (vorläufig). Ein leeres `breite` in C ist gewollt (nur Kreuzungswege, Mischverkehr, Radfahrstreifen in Mittellage oder keine Radinfrastruktur). |
| `trennstreifen` | schlechteste Ausprägung unter denen mit mindestens 50 m: „nein“ vor „ja“ vor „entfällt“; ohne Wert „entfällt“ |
| `nutz_beschr` | schlechteste Ausprägung, ohne Mindestlänge, weil jede Änderung signifikant ist: „Physische Sperre (…)“ vor „Radverkehr nicht erlaubt (…)“ vor „Schadensschild/StVO Zusatzeichen (…)“ vor „keine“ |
| `verkehrsri` | längster Wert unter den Segmenten mit der Führungsform der Kante (`fuehr`); gibt es dort keinen, der längste Wert unter den Segmenten, die nach Regel 1 zählen; sonst leer |
| `radverkehrsnetz`, `routen_fernradweg`, `hauptverkehrsstrasse` | Netzattribute: je Kante genau ein Wert, weil `element_nr` je Netzkante eindeutig ist (Netzvertrag). Als Absicherung gilt bei mehreren Werten der Wert mit dem größten Längenanteil (bei `routen_fernradweg` die ganze Kombination, z. B. „Berlin-Dresden; Spreeradweg“, als Text), dazu `<attr>_anteile`; ohne Kreuzungsweg-Ausschluss und ohne Führungsformen in Klammern. Ist ein Attribut überall leer (RVN 2025: `routen_fernradweg`, `hauptverkehrsstrasse`), bleiben beide Spalten leer. `kante_quelle` und `netz_aenderung` ebenso, aber ohne `_anteile` (je ein Wert je Kante). |
| `fuehr_nr`, `ofm_nr` | nicht aggregiert: aus dem aggregierten `fuehr`, `verkehrsri` und `ofm` abgeleitet (Zuordnung bei `fuehr` und `ofm`), nach der Leerung bei „Keine Radinfrastruktur vorhanden“; ohne `_anteile` |
| `Länge` | Länge der zusammengefassten Geometrie in Metern, auf 10 cm gerundet (eine Nachkommastelle, laut Leistungsbeschreibung). In Datensatz B ebenso je Segment. |
| übrige `tilda_*` | alle verschiedenen Werte, sortiert, mit `;` verbunden |
| `tempolimit_nach_osm` | Tempolimit nach OSM (im Matching `tilda_maxspeed`): höchstes Tempo unter den Werten mit mindestens 50 m (Werte über 200 zählen nicht). Je Segment ist es das höchste Tempo, das in Fahrtrichtung in der Woche gilt: TILDA `maxspeed` (werktags tagsüber) oder das zweite Tempo zu einer Zeit (nachts, nachts und am Wochenende, am Wochenende, werktags zu bestimmten Zeiten), wenn es höher ist; ein zweites Tempo, das dauerhaft in einer Fahrtrichtung gilt, ersetzt dort `maxspeed`; bei Nässe, für bestimmte Fahrzeuge und unter anderen Bedingungen zählt `maxspeed` (Regel in [README.md](README.md#schritt-1-2-map-matching-map-matching-rust)) |
| `tempolimit_tagsueber_nach_osm` | Tempo werktags tagsüber in Fahrtrichtung (im Matching `tilda_maxspeed_day`): Regel wie `tempolimit_nach_osm`, ohne `_anteile` |
| `tempolimit_zeitweise_nach_osm` | zweites Tempo zu einer Zeit in Fahrtrichtung mit Kategorie, z. B. `30 (night)`, `50 (night_and_weekend)` (im Matching `tilda_maxspeed_timed`): höchstes Tempo unter den Werten mit mindestens 50 m, bei gleichem Tempo der größere Teil der Woche; erreicht keiner 50 m, der längste, wenn er länger ist als die Segmente ohne zweites Tempo; ohne `_anteile` |
| `zustand_nach_osm` | Attribut 23 „Zustand nach OSM“ (im Matching `tilda_smoothness`, TILDA `smoothness`): längster Abschnitt (Summe der Längen je Ausprägung), bei gleicher Länge die schlechtere Fahrqualität. So bewertet auch `infravelo-radnetz-bewertung` (Annahme A17). |
| `zustand_nach_osm_geschaetzt` | „ja“, wenn der gewählte Wert von `zustand_nach_osm` geschätzt ist, „nein“, wenn er in OSM selbst steht (Herkunft `tilda_smoothness_source` `tag` oder `tag_normalized`); leer, wenn `zustand_nach_osm` leer ist. Die Herkunft zählt nur bei den Segmenten mit dem gewählten Wert (ohne Kreuzungswege wie `zustand_nach_osm`), nicht bei anderen Segmenten der Kante, auch wenn dort ein eigener Tag steht. Liegt der gewählte Wert auf Segmenten beider Herkünfte, entscheidet der größere Längenanteil, bei Gleichstand „nein“. Steht hinter `zustand_nach_osm_anteile`, ohne `_anteile`. |
| `breite_fuehr`, `trennstreifen_fuehr`, `ofm_fuehr`, `zustand_nach_osm_fuehr`, `tempolimit_nach_osm_fuehr` | Dieselbe Regel wie bei der Spalte ohne `_fuehr`, aber nur über die Segmente mit der Führungsform der Kante (`fuehr`), ohne Kreuzungswege wie bei den übrigen Attributen (mit infraVelo abgestimmt). Ist die Führungsform auf der Kante zusammen kürzer als 50 m, zählt der Wert mit dem größten Längenanteil. Die Spalten stehen hinter `tempolimit_zeitweise_nach_osm`, ohne `_anteile`. Die Spalten ohne `_fuehr` bleiben unverändert. |

Bei „Keine Radinfrastruktur vorhanden“ sind `ofm`, `protek`, `pflicht`, `breite`, `farbe`, `verkehrsri`, `trennstreifen`, `nutz_beschr`, `breite_fuehr`, `trennstreifen_fuehr`, `ofm_fuehr` und `Kommentar` leer.

**Besonderheiten:**

- **Jedes Attribut für sich.** Jedes Attribut außer `verkehrsri` wird unabhängig über alle Segmente ohne Kreuzungswege bestimmt. Die Werte einer Kante können deshalb aus verschiedenen Segmenten und Führungsformen stammen, z. B. die Breite von einem Schutzstreifen an einer Kante, deren `fuehr` „Sonstige Wege“ ist, wenn er mindestens 50 m lang ist. `<attr>_anteile` zeigt, woher ein Wert kommt. Nur Werte der Führungsform der Kante stehen in den Spalten `<attr>_fuehr`.
- **Kreuzungsbereich.** Kreuzungswege sind Querungen in OSM (`fuehr` „Kreuzungsweg“, `scripts/prepare_tilda_routing.py`): Wege der TILDA-Kategorie `crossing` und Wege, deren TILDA-`road` auf `_crossing` endet (auch Fußgängerüberwege `footway_crossing`, die im Routing als Weg laufen), auch wo kein betrachteter Knotenpunkt liegt (im Matching haben Kreuzungswege aus den Paths den Rang der Sonstigen Wege und verlieren gegen Mischverkehr; sie bleiben nur, wenn sie auf der Kante an einen Sonstigen Weg anschließen, z. B. ein Parkweg über eine Straße, sonst übernehmen sie den Nachbarabschnitt oder werden „Keine Radinfrastruktur vorhanden“, `map-matching/config/default.toml`, `[[rules.needs_anchor]]`; als Kreuzungsweg zählt ihre Breite nach Regel 1 nicht; Herleitung: https://github.com/FixMyBerlin/private-issues/issues/3953), und Abschnitte von Radweg, Radfahrstreifen, Schutzstreifen, Busstreifen oder gemeinsamem Geh- und Radweg unter 50 m, die zu mindestens 60 % im Radius eines betrachteten Knotenpunkts liegen (`fuehr` „Kreuzungsweg (Konvertiert)“, übrige Attribute wie vorher; `helpers/convert_segments_near_intersections.py`).
- **Kanten nur aus Kreuzungswegen.** Bei mehreren Segmenten bleibt `breite` leer, `Kommentar` bekommt „Breite nicht ermittelbar (nur Kreuzungswege vorhanden)“. Bei einem einzelnen Segment gilt das nur für `fuehr` genau „Kreuzungsweg“; ein einzelnes Segment „Kreuzungsweg (Konvertiert)“ behält seine Breite (111 Kanten und Richtungen im Radvorrangnetz, Stand Januar 2026).

### `Bemerkung`

- Wenn temporary=yes => Bemerkung "Weg als temporärer Weg eingetragen; vermutlich Baustellen-Weg"
- OSM-Description mit übernehmen(?) Aber da sind ein paar Hinweise drin, die nicht so relevant sind für diesen Datensatz. Sollten wir also ggf. mit einem Prefix versehen.
