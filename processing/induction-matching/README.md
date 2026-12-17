# Induktions-Matching (Induktion + Stummelauflösung)

Bildet das Radvorrangnetz (RVN) auf den TILDA-Graphen ab: je RVN-Kante und Fahrtrichtung ein durchgehender Weg, der
Radinfrastruktur nutzt, wo es sie gibt, dazu Alternativen (was dort sonst in Frage käme) und die Stellen, an denen die
Wege aufeinanderfolgender Richtungen nicht zusammenpassen (Brüche, Kandidaten für Lückenschlüsse). Das HMM/Viterbi in
`../map-matching` bleibt die Pipeline für Datensatz B und C; dieses Matching wird damit verglichen.

Entstanden auf den Zweigen `circuit-fenster3` (Schritte 1–79) und `circuit-stummel-schiene` (Schritt 78 Stummelschiene,
RVN-Korrekturen); das Protokoll aller Experimente steht dort in `graph-interface/bikegraph/routing_test/circuit/EXPERIMENTE.md`.
Hier ist nur das gewählte Verfahren, alle Parameter fest (`src/main.rs`).

## Verfahren

- **Flächen:** Das RVN zerlegt die Ebene in Flächen (von RVN-Halbkanten umschlossen, Topologie aus dem RVN, Knoten 1 cm).
  Leiternetz einer Fläche = alle Kanten des TILDA-Graphen im Band (60 m) um ihren Rand.
- **Induktion:** je Fläche eine Lösung mit einer Spannung entlang der RVN-Linie (EMK); Leitwert je Meter 1 für
  Radinfrastruktur, 1/2 für Straßen und Wege, kleiner für unbequeme Kanten (Treppen, Erschließung, Baustellen, gesperrt);
  Bonus für Kanten des TILDA-Routings nahe der RVN-Linie (Kern, σ 10 m). Virtuelle Leiter nur in der Fläche: Stütze
  entlang der RVN-Linie (Widerstand 10 × Länge) und Rahmen; sie tragen nur, wo kein realer Weg da ist.
- **Lesart:** der Flächenstrom wird in Stromschleifen zerlegt und topologisch an den RVN-Knoten geschnitten; je Richtung
  der Weg (Stück mit dem größten Gewicht) und die Alternativen; Führungsform je Richtung aus dem Strom (`fuehr`).
- **Stummelauflösung:** Sackgassen des RVN in einer Fläche (Stummel, Brücken im Flächenrand):
  - Umlauf ohne Brücken in Kreise zerlegt, je Kreis eine Induktion; Inselringe werden eigene Flächen.
  - Umlauf an jeder Spitze (Wende) geschnitten. Stücke von Spitze zu Spitze werden in Fenstern gelöst (nur reale
    Leiter, Stromschienen an den Enden).
  - Stücke mit Ende an einem Stummelfuß werden nach der Fläche gelöst, mit fester Schiene = Netzknoten der Flächenwege
    bis 40 m um den Fuß; so treffen Stummelweg und Flächenweg sich. Ohne Flächenweg in Reichweite: kein Weg.
  - Fenster höchstens 150 m, an Stationen und Knoten geteilt.
- **Knotenring:** an jedem RVN-Knoten die Übergänge zwischen den Wegen der ein- und auslaufenden Richtungen
  (`ring_*`, `verbindung`).

## Aufbau (`src/`)

Komponenten mit eigener Verantwortung; Löser bekommen nur den `Kontext` (Parameter, Topologie, Leiternetz,
Diagnose-Sammler).

| Komponente | Datei | Inhalt |
|---|---|---|
| 0 Topologie | `topo.rs` | RVN-Linien, Knoten, Halbkanten, Flächen, Übergänge, Brücken, Kreise, Teile, Umlauftest, Ketten |
| 1 Leiternetz | `netz.rs` | Grundnetz (Leiter, Leitwerte, Dioden), Gitter, Kern zur RVN-Linie, Leiter einbauen, Knotensuche |
| 2 Induktions-Löser | `induktion.rs`, `flaeche.rs`, `schleife.rs` | Knotenanalyse mit EMK und Dioden; Flächen; Brückenschleifen |
| 3 Zweipol-Löser | `zweipol.rs`, `fenster.rs`, `ring.rs` | ideale Quelle zwischen zwei Polen, Zerlegung in Wege; Fenster; Knotenring |
| 4 Lesart | `lesart.rs`, `formen.rs` | Bin-Sieger und Label, Fensterwege auf Abschnitte, Profilweg, Lesart der Fläche und der Brückenschleife |
| 5 Ablauf | `plan.rs`, `kontext.rs` | Reihenfolge der Löser, Stummelschienen, Wahl des Wegs je Richtung, Verbindungen, Alternativen |
| Ausgabe | `ausgabe.rs` | Tabellen anlegen und schreiben, HMM-Vergleich |
| Hilfen | `geo.rs`, `db.rs`, `main.rs` | Geometrie, Datenbank (psql), Schalter |

## Ablauf

```sh
export MATCHING_PG="host=… port=… dbname=… user=…" PGPASSWORD=…   # oder ABGLEICH_PSQL="docker exec -i db psql -U postgres -d postgres"
# TILDA-Graph (einmal je TILDA-Stand; tilda-geo public.routing, roads, bikelanes in derselben Datenbank)
./graph-interface/bikegraph/graph.sh                     # bikegraph.edges, side_objects, input_edges
# RVN (einmal je RVN-Stand; vorher processing/process_radnetz.sh von main)
./processing/induction-matching/induktion.sh rvn         # abgleich_matching_rvn2026
./processing/induction-matching/induktion.sh graph       # abgleich_graph_rvn2026 (Leiternetz, rund 2 min)
./processing/induction-matching/induktion.sh korrektur   # abgleich_matching_rvn2026_korr
./processing/induction-matching/induktion.sh flaechen    # abgleich_rvn_flaechen (Martin rvn, rvn_missing)
./processing/induction-matching/induktion.sh hmm         # abgleich_hmm (Vergleich, Martin hmm_*)
# Rechnen (ganz Berlin rund 25 s) und Karte
./processing/induction-matching/induktion.sh lauf abgleich_rvn_<name>
./processing/induction-matching/induktion.sh lauf abgleich_rvn_<name>_gs --radius_m 2500 --lon 13.3501 --lat 52.5145
./processing/induction-matching/induktion.sh karte abgleich_rvn_<name>
# Lückensuche je Abschnitt (ohne Induktion, ganz Berlin rund 1–3 min)
./processing/induction-matching/induktion.sh luecken                  # abgleich_rvn_luecken
./processing/induction-matching/induktion.sh luecken abgleich_rvn_luecken_gs radius_m=2500 lon=13.3501 lat=52.5145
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
| `abgleich_graph_rvn2026.g` | `graph`, `sql/20_graph.sql` | Leiternetz: Kanten des Radnetz-Graphen (`bikegraph.*`) bis 200 m um das RVN, Faktor und Führungsform je Richtung aus den TILDA-Tabellen (Seitenobjekte aus `routing.side`, nichts gefaltet), Zusatzkanten (Treppen, Erschließung, Baustellen) |
| `abgleich_hmm.richtung` | `hmm`, `sql/50_hmm.sql` | HMM/Viterbi von main je `element_nr` und `ri` (Datensatz B, tilda-static-data `7cc4a4e`): Form mit den meisten Metern, Kreuzungswege nur ohne andere Form |

## Ausgang (Schema des Laufs)

| Tabelle | Inhalt |
|---|---|
| `richtung` | je RVN-Kante (`rvn_id` = `reference_edges.id`) und `ri` (0 in Linienrichtung, 1 dagegen): Fläche, Führungsform `fuehr`, `flag` |
| `pfad` | Weg je Richtung: Leiter (`kante` = `g.id`, `gegen`), Form, Meter, Geometrie |
| `alternative` | Alternativen je Richtung (`rang`, `gewicht`, `anteil`, `hauptform`) |
| `verbindung` | Übergang zwischen aufeinanderfolgenden Richtungen (`art`: direkt, Verbinder, Lücke; `luecke_m`) |
| `hmm` | Vergleich mit dem HMM (`hmm`, `gleich`) |
| `flaeche`, `ring_knoten`, `ring_abbiegen`, `ring_schritt`, `ring_ecke_ohne_pfad`, `knoten_feld`, `feld_abdeckung` | Diagnose je Fläche und Knoten |

Das Programm meldet am Ende `HMM-VERGLEICH`: gleich wie das HMM von N Richtungen.

## Lückensuche je Abschnitt (`luecken`, `sql/70_luecken.sql`)

Wo verbindet das RVN etwas, was das Leiternetz im Band um die RVN-Linie nicht verbindet? Deterministisch, ohne
Induktion. Abschnitt = Kette von RVN-Kanten zwischen Knoten mit Grad ≠ 2; je Richtung (0 entlang der Kette, 1 dagegen;
Einbahn-Kanten nur in ihrer Richtung) ein gerichteter Weg im Leiternetz (Kanten von `g` auf das Band 60 m geschnitten)
von der Scheibe um den Anfangsknoten zur Scheibe um den Endknoten. Scheibe 25 m, mindestens 10 m über den nächsten
offenen Leiter hinaus, höchstens 50 m (Großer Stern). Befund je Richtung: `verbunden`; `weich_einbahn` (nur gegen die
Einbahn); `weich_gesperrt` (nur über gesperrte Kanten oder Zusatzkanten: Treppen, Erschließung, Baustellen); `hart`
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

## Stand (2026-12-16, ganz Berlin, RVN korrigiert, Leiternetz ohne Faltung)

Verlauf und Vergleich der Schritte: `EXPERIMENTE.md`.

| Richtungen | gleich HMM | ohne Weg | Übergänge getrennt |
|---|---|---|---|
| 10 658 | 9 908 | 30 | 1 454 |

Läufe unterscheiden sich in wenigen Zeilen von `pfad`, `richtung` und `alternative` (Reihenfolge von Hash-Tabellen bei
Gleichstand); rund ±10 Labels über Berlin sind Rauschen.

## Karte (Martin)

`sql/60_karte.sql` (`induktion.sh karte <schema>`) schreibt die Ebenen ins Schema `abgleich_induktion_karte`:
`induction_path`, `induction_alternatives`, `induction_gaps` (Brüche als Punkte: `getrennt` mit `abstand_m`,
`ohne_pfad`; `luecke_key` aus den RVN-Nummern, gleich über Läufe) und das Leiternetz nach Klasse (`osm_roads`,
`osm_bike_infra`, `osm_paths`, `osm_footways`, `osm_service_ways`, `osm_other`). `martin/induktion.yaml` zeigt sie mit
`rvn`, `rvn_missing` und `hmm_c` / `hmm_osm_cuts`; Start im Kopf der Datei, Karte `martin/induktion.html`.
