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
`rvn_fehlende_kanten` 93 → 103 (die fünf Kanten je an zwei beidrichtungs Flächen).

Ganz Berlin: 10 653 Richtungen (−5), gleich HMM 9 906, ohne Weg 31 (neu: 55570008_55570007.01 ri 0, Nachbar von
55570005_55570007.01, HMM Mischverkehr), getrennt 1 451.

Hinweis: bei gedrehten Kanten (Richtung gegen) zählt `ri` nach der Drehung, das HMM nach der Digitalisierung von main
(Datensatz C ri 0 läuft dort entgegen der korrigierten Geometrie, geprüft); der HMM-Vergleich ist für diese 8 Kanten
(5 aus den früheren Urteilen, 3 hier) über Kreuz.
