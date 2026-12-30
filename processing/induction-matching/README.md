# RVN-Matching (Wegsuche längs θ: Ringe, Ketten, Kreuzungen)

Bildet das Radvorrangnetz (RVN) auf den TILDA-Graphen ab: je RVN-Kante und Fahrtrichtung ein durchgehender Weg, der
Radinfrastruktur nutzt, wo es sie gibt, dazu Alternativen (was dort sonst in Frage käme) und die Stellen, an denen die
Wege aufeinanderfolgender Richtungen nicht zusammenpassen (Brüche, Kandidaten für Lückenschlüsse). Das HMM/Viterbi in
`../map-matching` bleibt die Pipeline für Datensatz B und C; dieses Matching wird damit verglichen.

Entstanden aus dem Induktions-Matching (Strom auf dem Leiternetz, daher die Namen der Programme und Schalter). Gerechnet
wird ohne Strom: je Ring und Kette eine lineare Lösung für die Lage θ, dann eine Wegsuche. Feste Parameter stehen in `src/main.rs` (`ind_par`), die
Schalter unten unter „Schalter“.

## Verfahren

- **Flächen:** Das RVN zerlegt die Ebene in Flächen (von RVN-Halbkanten umschlossen, Topologie aus dem RVN, Knoten 1 cm).
  Leiternetz einer Fläche = alle Kanten des TILDA-Graphen im Band (60 m) um ihren Rand. Dazu die Stütze längs der RVN-Linie: alle 10 m
  geteilt, echte Kreuzungen im Band per Stich angeschlossen, Seitenenden ohne Bandknoten mit eigenem Ringknoten (geschlossener Ring); der Weg nimmt sie nur, wo kein realer Weg passt.
- **Lage θ (`harmonisch.rs`):** harmonisch auf dem Leiternetz (Leitwert 1/Länge) mit der RVN-Linie als Rand, eine lineare Lösung.
  Flächen: θ = Ringmeter / Umfang, Naht am Strahl vom Profilpunkt; Ketten und Kreuzungen: θ = Station / Länge auf einer eigenen Kette längs der
  Linie mit Stichen von den Kreuzungen. Knoten bis 1 m von der Linie sind fest.
- **Abstand (`geometrie.rs`):** je Leiter das Mittel von d², d = Abstand zum Punkt der RVN-Linie am gleichen θ.
- **Weg (`suche.rs`, `dag.rs`):** je Fläche der günstigste Kreis mit Umlaufzahl 1, je Kette der günstigste Weg zwischen ihren Enden.
  Kosten je Leiter: **Länge + m · (Stufe + d² / 2σ²)**, m = Fortschritt längs der RVN-Linie, d = Abstand zu ihr, σ 15 m (`--ind_geo_sigma`).
  Querstücke ohne Fortschritt zahlen nur ihre Länge.
  - **Stufen** (`--ind_klassen`): Radinfrastruktur 0, Straße 1, Verbindungsstück 1,5, Wege mit Radzugang 2, Wege ohne Radzugang (`use_sidepath`,
    `bicycle=no`, `dismount`, `private`, Gehwege ohne Angabe), gegen die Einbahn und OSM außerhalb von TILDA routing 3, Stütze (Lücke) 4 ohne d².
  - **Bester Typ** (`--ind_bonus`): Wer am selben θ neben einem besseren Typ liegt (höchstens 30 m vom RVN), zahlt 1 je Meter Fortschritt extra. Ein gemeinsamer Geh- und Radweg ohne Schild (`traffic_sign=none`) heißt in der Ausgabe „Sonstige Wege“, zählt aber wie im HMM als Radinfrastruktur, Busspuren gehen ihm vor. Besser = kleinere Stufe, in der Radinfrastruktur die Vorrangregeln von main (Geschützter vor Busspur, Busspur vor Radweg ohne Schild).
  - Ein Meter eine Stufe besser ist einen Meter Umweg wert, oder rund 21 m (σ · √2) mehr Abstand; mit dem besten Typ daneben zwei Meter oder 30 m.
  - Danach wird nur aufgeräumt: Wegränder an der Stütze, die kaum vorankommen, werden Lücke (`--ind_trimm`).
- **Querstücke:** Projiziert sich eine Netzkante des Wegs am Ende einer RVN-Kante auf weniger als die Hälfte ihrer Länge, läuft sie quer und bekommt dort keine Meter, wenn höchstens 8 m frei werden (`--ind_plausibel`). Sie behält sie, wenn ein Teil von ihr mindestens 3 m längs läuft (`--ind_plausibel_teil`).
- **Alternativen:** jeder Weg aus TILDA routing neben dem fertigen Weg, der mit höchstens 25 m Umweg befahrbar ist (`--ind_alt_umweg`, `umwege.rs`). Gewicht = exp(−Umweg / 25 m). Alternativen ab Gewicht 0,05.
- **Ketten (`kette.rs`, Reihenfolge in `plan.rs`):** alles, was kein Ring löst: Sackgassen (Brücken), Ringe mit einer Kante gegen eine Einbahn und
  der Außenrand mit mehreren Sackgassen. Geschnitten, wo man nicht weiterkommt: gesperrte Kante, Spitze (Wende), Fuß. Jedes Ende ist
  - **frei**, wenn im RVN dort nichts ankommt (Anfang) bzw. abgeht (Ende), die Gegenkante nicht gezählt,
  - **bereit**, wenn die Nachbarn gelöst sind: Anschluss an die Netzknoten ihrer Wege bis 40 m um das Ende,
  - **wartend**, solange ein Nachbar selbst in einer ungelösten Kette liegt.

  Zuerst alle Ketten ohne wartendes Ende. Warten alle, dann die mit den wenigsten wartenden Enden (bei Gleichstand die kürzeste); ihr
  wartendes Ende gilt als frei, der Nachbar schließt danach an sie an.
- **Verteilen (`lesart.rs`):** jeder Punkt eines Wegs gehört zu der Stelle der RVN-Linie mit seinem θ; Leiter werden an den θ der RVN-Knoten geteilt, jede Kante bekommt ihr Teilstück. Auch die Abschnitte der Form lesen θ und wechseln genau dort, wo der Weg wechselt.
  Stützstücke des Wegs werden Lückenstücke (`pfad.regel` `luecke`).
- **Kreuzungen (`kreuzung.rs`):** je RVN-Knoten mit mehr als zwei Armen und Armpaar A -> C eine kurze Kette mit zwei festen Enden: vom Weg der
  ankommenden Richtung A zum Weg der abgehenden Richtung C (Netzknoten bis 40 m um den Arm). Haben die Wege dort einen Knoten gemeinsam, sind
  sie verbunden. Sonst dieselbe Wegsuche ohne Stütze, Linie = RVN 25 m vor bis 25 m hinter dem Knoten (`--ind_knoten_delta`). Klasse und
  Abstand zählen hier je Meter Weg statt je Meter RVN-Linie, sonst zahlt ein kurzes Stück für die ganze Linie.
- **Ausgabe:** Form je Richtung und Abschnitte aus den Metern des Wegs, Grenzen = Wechsel des Wegs, ohne Raster (Geschützter vor Bus, Rang, dann Meter), TILDA-Objekt vom
  längsten Leiter dieser Form; ohne Weg aus der Alternative mit dem größten Anteil. Wegstücke gegen ihre Einbahn zählen als „Keine
  Radinfrastruktur vorhanden“. Datensatz B/C über `datensaetze_abc.sh` mit der Knotenpunkt-Konvertierung von main.
- Tempolimit aus TILDA: Straße, sonst das eigene `maxspeed` (Fahrradstraße, Busspur, Fußgängerzone), `parent_maxspeed`,
  `adjoining_maxspeed`. Nur mit `TEMPO_PARALLEL=an` (Vorgabe aus): Fehlt es an einem Radweg oder Weg, gilt das
  der Straße an derselben Stelle der RVN-Linie (höchstens 20 m von ihr, höchstens 30° gedreht), mit
  `tilda_maxspeed_source = rvn_parallel_road`. Nicht für Fahrradstraßen, Fußgängerzonen und Spuren im Mischverkehr.

## Schalter

Alle mit Vorgabe; ohne Angabe gilt die Vorgabe. Gebiet und Schemas: `--schema` (neu angelegt), `--ref_schema`,
`--graph_schema`, `--hmm_tab` (leer = kein Vergleich), `--radius_m` (0 = ganzes RVN) um `--lon`/`--lat`.

| Schalter | Vorgabe | Inhalt |
|---|---|---|
| `--ind_geo_sigma` | 15 | σ des Abstands zur RVN-Linie (m) |
| `--ind_ablesen` | 30 | Station des Wegs = nächste Stelle der RVN-Linie bis so viel m um die Station nach θ, längs des Wegs nie zurück; setzt auch die Grenze am RVN-Knoten. 0 = nach θ |
| `--ind_trimm` | 0,5 | ineffiziente Wegränder an der Stütze samt Stich werden Lücke, wenn sie unter q θ-Metern je realem Meter bleiben; 0 = aus |
| `--ind_bonus` | 1 | Bonus je Meter für den besten Typ an jeder Stelle θ, samt Vorrangregeln von main; gerechnet als Aufpreis für alle anderen (0 = aus) |
| `--ind_bonus_bis` | 30 | dabei verglichen mit Wegen bis so viele Meter vom RVN |
| `--ind_plausibel` | 0,5 | Plausibilität der Projektion: Stücke am Ende einer RVN-Kante, die sich auf weniger als diesen Anteil ihrer Länge projizieren, bekommen dort keine Meter; main füllt mit dem Nachbarn (höchstens 8 m). Der Weg bleibt gleich (`lesart.rs`; 0 = aus) |
| `--ind_plausibel_teil` | 3 | Netzkante für `--ind_plausibel` jeden Meter teilen: sie behält ihre Meter, wenn ein zusammenhängender Teil auf mindestens x Meter längs projiziert (0 = nur Anfang und Ende) |
| `--ind_alt_umweg` | 25 | Alternativen als Umwege vom fertigen Weg: alle Wege aus TILDA routing mit höchstens x zusätzlichen Metern (`umwege.rs`) |
| `--ind_alt_bonus` | leer | Alternativen aus der Wegsuche selbst: dieselbe Suche mit jedem dieser höheren Boni, z. B. `1.1,1.25,1.5,2,3`; wo ein anderer Weg gewinnt, ist er eine Alternative (Gewicht = Bonus der Vorgabe durch diesen Bonus). Leer = Umwege |
| `--ind_rechnung` | false | Tabelle `rechnung`: je Weg neben dem gewählten der günstigste Umweg darüber gegen das ersetzte Stück, beide nach Länge, Abstand, Klasse, Aufpreis (`rechnung.rs`) |
| `--ind_alt_abstand` | 30 | Alternativen höchstens so viele Meter vom RVN entfernt (0 = ohne Grenze) |
| `--ind_stich_m` | 25 | Wege in Stücke bis x m teilen, jeder Teilpunkt bekommt wie eine Kreuzung einen Stich zur Stütze, 0 = aus |
| `--ind_klassen` | 0, 1, 2, 3, 3, 3, 4 | Preis je Klasse in Metern je Meter Fortschritt: Radinfrastruktur, Straße, Weg mit Radzugang, Weg ohne (auch Fahrbahn mit `use_sidepath`), gegen die Einbahn, OSM außerhalb von TILDA routing, Stütze; Verbindungsstück = Mitte aus Straße und Weg mit Radzugang |
| `--ind_knoten_delta` | 25 | Kreuzungen: so weit reicht die Linie in jeden Arm (m) |

## Aufbau (`src/`)

Komponenten mit eigener Verantwortung; Ringe und Ketten bekommen nur den `Kontext` (Parameter, Topologie, Leiternetz,
Diagnose-Sammler).

| Komponente | Datei | Inhalt |
|---|---|---|
| 0 Topologie | `topo.rs` | RVN-Linien, Knoten, Halbkanten, Flächen, Übergänge, Brücken, Kreise, Ketten |
| 1 Leiternetz | `netz.rs` | Grundnetz (Form je Fahrtrichtung, Einbahn, routing), Gitter, Knotensuche |
| 2 Lage | `harmonisch.rs`, `geometrie.rs` | θ, Abstand |
| 3 Wegsuche | `suche.rs`, `dag.rs` | Kosten, Vorrang des besten Typs, Alternativen; kürzester Weg und Kreis |
| 4 Ringe und Ketten | `flaeche.rs`, `kette.rs`, `lesart.rs` | Teilnetz mit Stütze, Suche, Weg nach θ auf die RVN-Kanten verteilt |
| Kreuzungen | `kreuzung.rs` | Verbindung je Armpaar |
| 5 Ablauf | `plan.rs`, `kontext.rs`, `abschnitt.rs`, `formen.rs` | Reihenfolge der Ketten, Form und Abschnitte je Richtung |
| Ausgabe | `ausgabe.rs` | Tabellen anlegen und schreiben, HMM-Vergleich |
| Rechnung je Weg | `rechnung.rs` | warum ein Weg gewählt ist oder nicht (`--ind_rechnung`) |
| Hilfen | `geo.rs`, `db.rs`, `main.rs` | Geometrie, Datenbank (psql), Schalter |

## Ablauf

Ganze Kette in einem Aufruf, eigene Kette neben `processing/2_process_tilda.sh` (main): bikegraph, RVN-Eingänge, Lauf,
Datensätze A/B/C mit assemble, Konvertierung und Aggregation von main aus diesem Repo, Lieferdateien.

Einmal einrichten: in der `.env` im Projekt-Root (Vorlage `.env.example`, nicht im Repo) die Datenbank von tilda-geo eintragen
(`DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_USER`, `DATABASE_NAME`, `DATABASE_PASSWORD`). `induction.sh` bildet daraus
`MATCHING_PG` und `PGPASSWORD` für die Programme von main. Dort steht auch `OSM_PBF`, der volle Pfad zum OSM-Auszug
(`.osm.pbf`) für Schritt 1; es muss der Auszug sein, mit dem tilda-geo die Tabellen gerechnet hat. Dann:

```sh
./processing/induction-matching/induction.sh alles                 # alles neu (nach neuem TILDA-Stand oder RVN)
./processing/induction-matching/induction.sh alles --ab 6          # nur Matching und Dateien, Eingänge vom letzten Mal
./processing/induction-matching/induction.sh alles abgleich_rvn_<name> --ab 6   # eigenes Schema
```

Voraussetzungen (das Skript prüft sie vor dem Start): Datenbank mit den tilda-geo-Tabellen (PostGIS reicht,
pgRouting ist nicht nötig), das vorbereitete REN+
(`processing/process_radnetz.sh`, Schritt 3 von `2_process_tilda.sh`), die Knotenpunkte (`knotenpunkte/merge_bewertungen.py`,
Schritt 4, oder `KNOTENPUNKTE=<gpkg>`) und die Python-Umgebung im Projekt-Root.

Ergebnis in `processing/output/induction-matching/<schema>/`, Namen wie beim RVN-Teilnetz von main, je dazu `.geojson.gz`:

| Datei | Inhalt |
|---|---|
| `matched_tilda_ways.fgb` | Datensatz A: TILDA-Wege mit `hauptweg`, `befahrbar`, `verbindung`, `baustelle` (`datensatz_a`), `umweg_m` (nur Alternativen: zusätzliche Meter gegenüber dem gewählten Weg, unabhängig von Form und Abstand; 0 = gleich lang oder kürzer) und `gewonnen_m` (Meter RVN-Linie, auf denen der Weg das Ergebnis liefert, beide Richtungen zusammen; main schreibt die Meter gleicher Nachbarabschnitte einem Weg davon zu); ohne `gematcht_m`, `intervalle` von main; ohne die Wegstücke gegen die Einbahn (`notes`, `gegen_einbahn`) |
| `snapping_converted_bikelanes.fgb` | Datensatz B, Felder wie main ohne `hmm_konfidenz`, `hmm_regel`, `hmm_kandidaten` (auch in C) |
| `aggregated_rvn_final.gpkg` | Datensatz C |
| `notes.fgb`, `notes.geojson` | Hinweise (`induction.sh notes <schema>`, am Ende von `export`; EPSG:25833 bzw. 4326, Ebene `notes`): je Stelle eine Linie, `art` = `luecke` (Lücken als gerade Linie vom Ende des letzten zum Anfang des nächsten Wegs wie Tabelle `sprung`, auch über mehrere RVN-Kanten: `rvn` = alle Richtungen, `rvn_id` und `ri` = die erste; `nur_luecke`), `fussweg` (Wegstücke auf Fußwegen außerhalb von TILDA routing; `osm_id`, `fuehr`), `baustelle` (Baustellen laut `lifecycle` in TILDA routing), `gesperrt` (gesperrt), `treppe` (Treppen, Aufzüge), `gegen_einbahn` (Wegstücke gegen eine OSM-Einbahn; `fuehr` = Form in der erlaubten Richtung), `anschluss_fehlt` (Verdacht auf fehlenden Anschluss in OSM: ein Radweg endet, und mit einem Anschluss dort wäre er günstiger als der gewählte Weg; `osm_node` = Ende, `osm_id` = Weg des Radwegs, `ersparnis` = geschätzter Vorteil in Kostenmetern zum Sortieren, 0 = wohl keiner, Geometrie = Skizze zum gewählten Weg; nur nach einem Lauf mit `--ind_rechnung true`); dazu `rvn_id`, `ri`, `element_nr`, `strassenname`, `laenge_m` und bei Wegen `tilda_road` (`road` aus TILDA routing), außerhalb davon `osm_highway` |

Nur Radvorrangnetz, auf den Linien des vorbereiteten REN+; Rückmatching auf `ren_netz.gpkg` und Validierung von main
laufen nicht. `in_gruenanlage` in B und C kommt beim Export dazu (`scripts/flag_gruenanlagen.py` von main, braucht `gruenanlagen/output/gruenanlagen.gpkg`). Tabellen dazu: `<schema>.datensatz_a`, `b_main`, `c_main`.

Die Schritte einzeln:

```sh
export MATCHING_PG="host=… port=… dbname=… user=…" PGPASSWORD=… OSM_PBF=<auszug.osm.pbf>   # nur für graph.sh, induction.sh liest .env; sonst auch ABGLEICH_PSQL="docker exec -i db psql -U postgres -d postgres"
# TILDA-Graph (einmal je TILDA-Stand; tilda-geo public.routing, roads, bikelanes in derselben Datenbank)
./graph-interface/bikegraph/graph.sh                     # bikegraph.edges, side_objects, input_edges
# RVN (einmal je RVN-Stand; vorher processing/process_radnetz.sh von main)
./processing/induction-matching/induction.sh rvn         # abgleich_matching_rvn2026
./processing/induction-matching/induction.sh graph       # abgleich_graph_rvn2026 (Leiternetz, rund 2 min)
./processing/induction-matching/induction.sh korrektur   # abgleich_matching_rvn2026_korr
./processing/induction-matching/induction.sh flaechen    # abgleich_rvn_flaechen (auch fehlende Kanten)
./processing/induction-matching/induction.sh hmm         # abgleich_hmm (Vergleich)
# Rechnen (ganz Berlin rund 1 min)
./processing/induction-matching/induction.sh lauf abgleich_rvn_<name>
./processing/induction-matching/induction.sh lauf abgleich_rvn_<name>_gs --radius_m 2500 --lon 13.3501 --lat 52.5145
# Dateien neu schreiben (Schritt 7 von alles muss gelaufen sein)
./processing/induction-matching/induction.sh export abgleich_rvn_<name>
# Datensatz A und Hinweise (notes.fgb / notes.geojson) einzeln
./processing/induction-matching/induction.sh datensatz_a abgleich_rvn_<name>
./processing/induction-matching/induction.sh notes abgleich_rvn_<name>
# Lückensuche je Abschnitt (ganz Berlin rund 1–3 min)
./processing/induction-matching/induction.sh luecken                  # abgleich_rvn_luecken
./processing/induction-matching/induction.sh luecken abgleich_rvn_luecken_gs radius_m=2500 lon=13.3501 lat=52.5145
```

Optionen des Programms (`target/release/induction-matching --help`): `--schema`, `--ref_schema` (Standard
`abgleich_matching_rvn2026_korr`), `--graph_schema` (`abgleich_graph_rvn2026`), `--hmm_tab` (`abgleich_hmm.richtung`,
leer = kein Vergleich), `--radius_m` / `--lon` / `--lat` (Gebiet; 0 = ganzes RVN).

Testorte (`--radius_m 2500`): Großer Stern 13.3501 / 52.5145, Breitscheidplatz 13.3365 / 52.5045, Grünau 13.5666 / 52.4090,
Südostallee 13.48296 / 52.46053.

## Eingänge

| Schema / Tabelle | Schritt | Inhalt |
|---|---|---|
| `abgleich_matching_rvn2026.reference_edges` | `rvn`, `sql/10_rvn.sql` | RVN 2026 aus dem vorbereiteten REN+ (G-Kanten gedreht, ausgeschlossene Kanten entfallen) |
| `abgleich_matching_rvn2026_korr.reference_edges` | `korrektur`, `sql/30`, `sql/31` | RVN mit Korrekturen: Einbahn-Kanten am Rand beidrichtungs Flächen → beidrichtungs (`korrektur`), Einbahn-Kreise geschlossen (`korrektur_einbahn`); Protokolle `korrektur_protokoll`, `korrektur_einbahn_protokoll` |
| `abgleich_graph_rvn2026.g` | `graph`, `sql/20_graph.sql` | Leiternetz: Kanten des Radnetz-Graphen (`bikegraph.*`) bis 200 m um das RVN, offen oder gesperrt und Führungsform je Richtung aus den TILDA-Tabellen (Seitenobjekte aus `routing.side`, nichts gefaltet). Jeder Weg in TILDA routing ist offen, auch Baustellen, `access_bicycle` = `no` oder `use_sidepath`, Treppen und Inseln; `lifecycle` und `zugang` nennen sie. Form, Richtung, `lifecycle`, `zugang` und Wegart (`highway` = `routing.road`) der Wege in routing kommen aus routing; der OSM-Auszug liefert die Knoten und die Verbindungswege ohne routing-Zeile (`highway` = OSM `highway`), ohne Führungsform. Zusatzkanten außerhalb: Treppen, Erschließung |
| `abgleich_hmm.richtung` | `hmm`, `sql/50_hmm.sql` | HMM/Viterbi von main je `element_nr` und `ri` (Datensatz B, tilda-static-data `7cc4a4e`): Form mit den meisten Metern, Kreuzungswege nur ohne andere Form; umgewandelte Schutzstreifen (`Radfahrstreifen (OSM:…)`) zählen als Schutzstreifen, wie im Weg |

## Ausgang (Schema des Laufs)

| Tabelle | Inhalt |
|---|---|
| `richtung` | je RVN-Kante (`rvn_id` = `reference_edges.id`) und `ri` (0 in Linienrichtung, 1 dagegen): Fläche, Führungsform `fuehr`, `flag` |
| `pfad` | Weg je Richtung: Leiter (`kante` = `g.id`, `gegen`), Form, Meter, Geometrie |
| `alternative` | Alternativen je Richtung (`rang`, `gewicht`, `anteil`, `hauptform`) |
| `datensatz_a` | nach `induction.sh datensatz_a <schema>` (`sql/63_datensatz_a.sql`): jeder TILDA-Weg der Lösung einmal, `hauptweg` (irgendwo gewählt, sonst nur Alternative), `befahrbar` (steht in TILDA routing), `baustelle` (Baustelle laut `lifecycle`) und `verbindung` (nur aus einer Knotenroute); Wege mit wechselnder Herkunft eine Zeile je Kombination, Leiter ohne TILDA-Weg mit leerer `tilda_id` und `befahrbar = false` |
| `sprung` | je Lücke eine Gerade vom Ende des letzten zum Anfang des nächsten Wegs (`rvn` = Richtungen `id/ri`, `m_rvn` = RVN-Meter ohne Weg, `m` = Länge der Geraden); `sprung.rs` |
| `knoten_route` | je Armpaar (`knoten`, `rvn_ein`/`ri_ein`, `rvn_aus`/`ri_aus`) die Leiter der Verbindung in Fahrtrichtung (`nr`, `kante`, `fuehr`, `m`, `gegen_einbahn`), `status` route, sonst eine Zeile ohne Leiter: beruehrt (Wege schon verbunden), ohne_weg (ein Arm ohne Weg), kein_weg |
| `alternative_leiter` | Alternativen je Richtung und Leiter (Linie in Fahrtrichtung), `umweg_m` = zusätzliche Meter gegenüber dem gewählten Weg |
| `rechnung` | nur mit `--ind_rechnung true`: je Weg und Richtung die Kosten des gewählten Stücks (`weg`) und des günstigsten Umwegs (`umweg`) nach Posten, `mehr` = Unterschied in Metern, `ohne` = warum es keinen gibt |
| `alternative_rein` | nach `induction.sh datensatz_a <schema>` (`sql/62_alternativen.sql`): Alternativen je Leiter ohne Fußwege und Treppen außerhalb von TILDA routing und ohne Fahrt gegen eine Einbahn; verliert eine Alternative dadurch etwas, bleibt sie nur, wenn mehr als die Hälfte ihres eigenen Stücks übrig ist und im TILDA-Routing liegt. Danach fallen lose Stücke weg (Zusammenhangskomponenten ohne gewählten Weg); Abbruch, wenn noch eine übrig ist. Eingang von Datensatz A |
| `notes` | nach `induction.sh notes <schema>` (`sql/64_notes.sql`, `sql/65_fehlende_anschluesse.sql`): Hinweise wie `notes.fgb` |
| `hmm` | Vergleich mit dem HMM (`hmm`, `gleich`) |
| `abschnitt` | Siegerabschnitte je Richtung (von/bis, Form, TILDA-Objekt, Regel) für Datensatz B/C |
| `flaeche` | Diagnose je Fläche |

Das Programm meldet am Ende `HMM-VERGLEICH`: gleich wie das HMM von N Richtungen.

## Lückensuche je Abschnitt (`luecken`, `sql/70_luecken.sql`)

Wo verbindet das RVN etwas, was das Leiternetz im Band um die RVN-Linie nicht verbindet? Deterministisch, ohne
Wegsuche. Abschnitt = Kette von RVN-Kanten zwischen Knoten mit Grad ≠ 2; je Richtung (0 entlang der Kette, 1 dagegen;
Einbahn-Kanten nur in ihrer Richtung) ein gerichteter Weg im Leiternetz (Kanten von `g` auf das Band 60 m geschnitten)
von der Scheibe um den Anfangsknoten zur Scheibe um den Endknoten. Scheibe 25 m, mindestens 10 m über den nächsten
offenen Leiter hinaus, höchstens 50 m (Großer Stern). Befund je Richtung: `verbunden`; `weich_einbahn` (nur gegen die
Einbahn); `weich_gesperrt` (nur über gesperrte Kanten oder Zusatzkanten außerhalb von TILDA routing: Treppen, Erschließung); `hart`
(auch so nicht). Lage: wie weit die von beiden Enden erreichbaren Leiter die Linie überdecken; dazwischen das Stück
(`lage_art` luecke) oder, wenn beide Seiten aneinander vorbei reichen, das Stück, auf dem sie sich überlappen
(`ueberlappung`).

| Tabelle (`abgleich_rvn_luecken`) | Inhalt |
|---|---|
| `abschnitt` | je Abschnitt: Knoten, `rvn_ids`, `gegen`, `element_nrs`, erlaubte Richtungen `ri0`/`ri1`, Scheibenradien, Geometrie |
| `abschnitt_kante` | Stationen der RVN-Kanten auf dem Abschnitt |
| `richtung` | je Abschnitt und Richtung: `stufe` (1–3, NULL), `befund` |
| `luecke` | je Richtung mit Befund ≠ verbunden: `art` (hart, weich), `von_m`/`bis_m` auf dem Abschnitt, `lage`, Geometrie (mind. 10 m), `punkt_wgs84` |
| `luecke_rvn` | dieselben Stücke je RVN-Kante (`rvn_id`, `ri_kante`, `von_m`/`bis_m` in Digitalisierungsrichtung der Kante) |
| `parameter` | Parameter des Laufs |

## Stand (2026-12-30, ganz Berlin, Netz und TILDA-Daten vom 2026-12-29)

Datensatz C hat in 10 386 von 10 566 Richtungen (98,3 %) dieselbe Führungsform wie das HMM auf denselben Daten.
