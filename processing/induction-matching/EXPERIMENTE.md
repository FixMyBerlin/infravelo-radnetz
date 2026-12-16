# Experimente (Induktions-Matching)

Fortsetzung des Protokolls von `circuit-fenster3` / `circuit-stummel-schiene`
(`graph-interface/bikegraph/routing_test/circuit/EXPERIMENTE.md`, Schritte 1–80). Ganz Berlin, RVN 2026 korrigiert
(`abgleich_matching_rvn2026_korr`, 10 658 Richtungen), Vergleich mit dem HMM/Viterbi von main (`abgleich_hmm.richtung`).

Spalten: gleich HMM | ohne Weg | Übergänge direkt / Verbinder (strom + strom_virt) / Lücke / ohne | getrennt (Wege
berühren sich nicht, `induction_gaps`).

| Lauf | gleich HMM | ohne Weg | direkt | Verbinder | Lücke | ohne | getrennt |
|---|---|---|---|---|---|---|---|
| `abgleich_rvn_k_induktion` (Ausgang: Stummelschiene, Leiternetz mit Faltung) | 9 909 | 30 | 7 472 | 2 646 | 2 248 | 180 | 1 456 |
| `abgleich_rvn_im_tilda1` (Schritt 1: ohne Faltung) | 9 908 | 30 | 7 462 | 2 644 | 2 258 | 182 | 1 454 |
| `abgleich_rvn_im_korr2` (Schritt 2: 5 weitere Einbahn-Kanten; 10 653 Richtungen) | 9 906 | 31 | 7 459 | 2 639 | 2 257 | 181 | 1 451 |

## Schritt 0: Zweig induction-matching (2026-12-16)

Vom Stand main 1542639: v7-Faltungs-Matching (Datensatz C über die Faltung) und Routing-Matcher (Kreuzungsabschnitte)
entfernt; die Induktion mit Stummelschiene aus `circuit-stummel-schiene` (1f34ef6) nach `processing/induction-matching`,
alle Schalter entfernt, Parameter fest. Ganz Berlin gleich dem Lauf `abgleich_rvn_k_induktion` bis auf zwei Zeilen
in `pfad` (Gleichstand zweier paralleler, gleich langer Kanten).

## Schritt 1: Leiternetz ohne Faltung (2026-12-16)

Das Leiternetz (`sql/20_graph.sql`) nahm drei Dinge aus der Radweg-Faltung (`radweg_faltung.sh`, HMM/Viterbi der
Radwege auf die Straßen):

- Seitenobjekte je Fahrbahnkante und Richtung (`bl_faltung`, durchgang definiert) → jetzt aus TILDA:
  `bikegraph.side_objects` (Elternweg und Seite aus `routing.side`, Richtung aus `oneway`; fwd → ri 0, bwd → ri 1).
- TILDA-Objekt separater Radwege (`bl_input`) und der Wege (`dc_input`, `sql/104`) → jetzt `edges.routing_id`.
  Beide enthielten genau diese ID (59 251 bzw. 245 033 von 245 033 Kanten gleich).

`radweg_faltung.sh`, `sql/100`, `101`, `104` entfernt; der Graph braucht den HMM-Matcher nicht mehr. Der alte Graph
liegt in `abgleich_graph_rvn2026_mit_faltung`.

Graph: 480 775 statt 480 850 Kanten; Führungsform anders auf 64 Kanten (4 km), meist Wege, die jetzt „Sonstige Wege“
tragen statt keiner Form, dazu 3 Kanten mit neuem Radstreifen.

5 Richtungen ändern das Label:

| element_nr | ri | mit Faltung | ohne Faltung | HMM |
|---|---|---|---|---|
| 49600023_49600024.01 | 1 | Gehweg Radverkehr frei | Mischverkehr | Gehweg Radverkehr frei |
| 51620002_0221.01 | 0 | Keine Radinfrastruktur | Mischverkehr | Sonstige Wege |
| 51620002_0221.01 | 1 | Keine Radinfrastruktur | Mischverkehr | Sonstige Wege |
| 51630037_51640010.01 | 0 | Mischverkehr | Gehweg Radverkehr frei | Gehweg Radverkehr frei |
| 53670006_54670001.01 | 0 | Gehweg Radverkehr frei | Mischverkehr | Gehweg Radverkehr frei |

Befund: die Faltung hat das Leiternetz kaum geprägt; ohne sie ist das Ergebnis im Rauschen gleich (−1 gleich HMM,
−2 getrennte Übergänge). Aus dem OSM-Auszug kommen noch die Topologie und die Wege, die TILDA nicht führt, mit ihrer
Klasse aus OSM-Tags (nächster Schritt).

## Schritt 2: fünf weitere Einbahn-Kanten in gemischten Umläufen (2026-12-17)

`sql/31_rvn_einbahn_kreise.sql` mit ausdrücklicher Richtung je Urteil (Spalte `richtung`: entlang | gegen; leer = aus der
Einbahn-Kette wie bisher; Urteil gegen eine eindeutige Kette bricht ab). Geprüft am Umlaufsinn der Einbahn-Kanten der
beiden angrenzenden Flächen (rechts innen = im Uhrzeigersinn):

| element_nr | Richtung | Fläche (Einbahn-Kanten) | Fläche (Einbahn-Kanten) | Kette |
|---|---|---|---|---|
| 40530053_40530037.01 | entlang | 40 (2 im Uhrzeigersinn, Fläche rechts) | 61 (2 gegen, Fläche links) | entlang |
| 44520006_44520007.02 | entlang | 156 (3 im, rechts) | 164 (5 gegen, links) | entlang |
| 44520006_44530065.02 | gegen | 161 (2 im, links) | 164 (5 gegen, rechts) | unklar |
| 44530065_44530061.02 | gegen | 161 (links) | 164 (rechts) | gegen |
| 55570005_55570007.01 | gegen | 305 (2 gegen, rechts) | 287 (keine Einbahn) | unklar |

Alle fünf folgen in beiden Flächen dem vorherrschenden Umlaufsinn; zwei hätte die Kette allein nicht entschieden.

Nachtrag (gleicher Tag): 55560016_55570005.02 (gegen; Fläche 305 gegen den Uhrzeigersinn, 287 im) und
55570007_56570027.01 (gegen; Fläche 310 gegen den Uhrzeigersinn, 311 ohne Einbahn), Kette jeweils gegen; zusammen mit
55570005_55570007.01 der Zug 56570027 → 55570007 → 55570005 → 55560016. 17 Urteile, alle angewandt (7 entlang,
10 gegen); `rvn_fehlende_kanten` 107. `rvn_flaechen` (Martin rvn, rvn_missing) mit 40_rvn_flaechen.sql neu gebaut, gleich
`abgleich_rvn_flaechen`. Noch kein neuer Lauf.
`rvn_fehlende_kanten` 93 → 103 (die fünf Kanten je an zwei beidrichtungs Flächen).

Ganz Berlin: 10 653 Richtungen (−5), gleich HMM 9 906, ohne Weg 31 (neu: 55570008_55570007.01 ri 0, Nachbar von
55570005_55570007.01, HMM Mischverkehr), getrennt 1 451.

Hinweis: bei gedrehten Kanten (Richtung gegen) zählt `ri` nach der Drehung, das HMM nach der Digitalisierung von main
(Datensatz C ri 0 läuft dort entgegen der korrigierten Geometrie, geprüft); der HMM-Vergleich ist für diese Kanten (5 aus den früheren Urteilen, 3 + 2 hier) über Kreuz.

## Auswertung: Herkunft der Leiter gegen Nutzung (2026-12-17)

Lauf `abgleich_rvn_feld1` (Stand Schritt 1, Leiternetz ohne Faltung, gleiche Labels wie `abgleich_rvn_im_tilda1`) mit
Strom je Leiter (`strom`, nur Flächeninduktionen, 321 Flächen; Fensterlösungen der Stummelauflösung fehlen, das Feld
ist eine Untergrenze). Herkunft je Kante von `abgleich_graph_rvn2026.g`: routing (routing_id gesetzt), nur Tabellen
(OSM-Weg in roadsPathClasses, roads oder bikelanes, aber nicht im Routing; „full join“), nur PBF (sonst).
Alternativen = Rang ≥ 2 (Rang 1 ist der gewählte Weg), Kanten über die auf 1 cm gerundete Geometrie zugeordnet (alle
200 172 Teile gefunden). Feld = Kanten mit |Strom| ≥ 5 % bzw. 1 % des Höchststroms ihrer Fläche.

km (Kanten):

| Herkunft | Netz | Weg | Alternativen | Feld ≥ 5 % | Feld ≥ 1 % | Flächennetze |
|---|---|---|---|---|---|---|
| routing | 7 075 (276 079) | 1 203 | 1 220 | 1 591 | 1 939 | 3 172 |
| nur Tabellen | 173 (17 417) | 0,3 | 3,4 | 5,6 | 19,8 | 74 |
| nur PBF | 5 181 (187 279) | 10,3 | 243 | 609 | 1 249 | 2 436 |
| gesamt | 12 428 (480 775) | 1 214 | 1 466 | 2 206 | 3 207 | 5 683 |

Anteil je Nutzung (%):

| Herkunft | Netz | Weg | Alternativen | Alternativen ohne Weg | Feld ≥ 5 % | Feld ≥ 1 % | Flächennetze |
|---|---|---|---|---|---|---|---|
| routing | 56,9 | 99,1 | 83,2 | 66,9 | 72,1 | 60,5 | 55,8 |
| nur Tabellen | 1,4 | 0,0 | 0,2 | 0,4 | 0,3 | 0,6 | 1,3 |
| nur PBF | 41,7 | 0,8 | 16,6 | 32,7 | 27,6 | 38,9 | 42,9 |

Genutzter Anteil je Herkunft (% der Netz-km): routing Weg 17,0, Feld 5 % 22,5; nur Tabellen 0,2 / 3,3; nur PBF 0,2 / 11,8.

Befund: die gewählten Wege sind fast nur Routing; Wege nur aus dem PBF (Gehwege, Zufahrten, Treppen …) tragen aber ein
Viertel bis gut ein Drittel des Feldes und ein Drittel der Alternativen neben dem Weg. Der full join der TILDA-Tabellen
bringt kaum etwas.

Daten dazu: von 5 353 km ohne Routing-Zeile im Leiternetz stehen nur 172 km in einer TILDA-Tabelle (Gehwege 135,
Treppen 11, Zufahrten 11); es fehlen ohne PBF 5 181 km (Gehwege 3 687, Zufahrten 1 317, path 117). Sperrungen von
Routing-Kanten aus PBF-Tags (`bicycle=use_sidepath` 68 km, `bicycle=no` 9 km) stehen 1:1 auch in TILDA
`routing.access_bicycle`; Treppen in `road = footway_steps`; nur Baustellen (`highway=construction`, 12 km) kennt TILDA
nicht.

## Offen (Stand 2026-12-17)

- HMM-Vergleich bei den 10 gedrehten Kanten über Kreuz: `ri` für Kanten mit Richtung gegen tauschen.
- 55570008_55570007.01 ri 0 seit Schritt 2 ohne Weg (Karte prüfen).
- Lauf mit den Urteilen vom Nachtrag (55560016_55570005.02, 55570007_56570027.01) steht aus.
- Nächster Schritt Richtung „Attribute nur aus TILDA“: OSM-Tags im Leiternetz durch `routing.access_bicycle` und `road`
  ersetzen; entscheiden, wie die Wege nur aus dem PBF (Gehwege, Zufahrten, Treppen) eingehen.
