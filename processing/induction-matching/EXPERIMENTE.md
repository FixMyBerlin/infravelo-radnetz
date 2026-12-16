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
