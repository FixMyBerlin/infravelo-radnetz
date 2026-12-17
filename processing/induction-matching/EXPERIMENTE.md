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
| `abgleich_rvn_uf_b_false` (alle Korrekturen vom 2026-12-17, Schalter aus; 10 653 Richtungen) | 9 906 | 31 | 7 461 | 2 640 | 2 255 | 180 | 1 449 |
| `abgleich_rvn_uf_b_true` (Schritt 4: `--ind_umlauf_fenster true`) | 9 909 | 28 | 7 391 | 2 607 | 2 240 | 298 | 1 443 |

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

Nachtrag 2: 49520011_49520012.04 (Oberbaumstraße, 35 m) und 32540042_32540003.01 (Alt-Pichelsdorf,
90 m) sind keine Einbahn-Kanten: in `30_rvn_korrekturen.sql` beidrichtungs (83 Kanten). Einbahn-Kanten 183,
`rvn_fehlende_kanten` 105; `rvn_flaechen` neu gebaut.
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
- Lückensuche (Schritt 3):
  - Harte Lücke, die mit 100 m Band verbunden ist (Potsdamer Platz): als Lücke zählen oder eigene Klasse „Umweg“?
  - Ein Stück je Richtung: Abschnitte mit mehreren Brüchen in mehrere Stücke teilen?
  - Baustellen in `weich_gesperrt` lassen? Sie machen die meisten neuen weichen Lücken aus.
  - 2 Abschnitte mit gegenläufigen Einbahn-Kanten ohne erlaubte Richtung (59430030…/59430035…, Müggelberge) prüfen;
    gleiche Gegend wie die blockierten großen Teile 67 und 18 im Umlauftest.
  - Martin-Ebene für `abgleich_rvn_luecken.luecke` / `luecke_rvn` fehlt.
  - 4 b72l1-Lücken nicht gefunden (0198_0201.01, 36480002_0396.01: Abschnitt hart, Stück woanders;
    48630078_48630040.01, 48570007_0001.01: im Leiternetz verbunden).
- Blockierte Richtungen (Umlauftest `umlauf_blockiert`, Martin `loop_blocked`, Lauf `abgleich_rvn_im_umlauf`):
  - Stand der Definition: Richtung gedeckt, wenn die Fläche rechts im Uhrzeigersinn ganz befahrbar ist (eigener Umlauf)
    oder die Fläche links gegen den Uhrzeigersinn ganz befahrbar ist. Ganz Berlin: 211 ohne eigenen Umlauf, davon 84
    links gedeckt (fast alle Sehnen der Fahrbahnpaare: Südstern, Am Juliusturm, 40520002/40520016, 54530028 …),
    127 offen (6 auf Brücken).
  - Die 127 offenen liegen fast nur an großen Teilen (67, 68, 273, Außenstück 18), deren Nachbarn (20, 73, 69, 305, 274,
    282, 255, 67/18 gegenseitig) durch irgendeine Einbahn-Kante auch gegen den Uhrzeigersinn nicht ganz befahrbar sind.
    „Ganz befahrbar“ ist für große Teile zu streng: Regel für große Teile festlegen (z. B. Umlauf an den sperrenden
    Halbkanten schneiden, Rest als lange Stücke mit Schienen an den Enden).
  - Kleine offene Fälle: 45520012_45520032.01 (Teile 219 / 218), 46630029_46630030.01 (Kastanienallee, 245 / 138),
    Müggelberge Teil 321 (59430029/30/34/35).
  - Punkt 2 gebaut (Schritt 4, `--ind_umlauf_fenster`): Ketten blockierter Richtungen als Fenster; offen dort.
  - Inselring Tegel (39580018/22/23, Teil 50): als Außenfläche gelöst, alle 3 Richtungen ohne Weg; Ursache in der
    Lösung als Außenring suchen.
  - Neuer Lauf mit allen Korrekturen von heute (17 Einbahn-Urteile, 83 beidrichtungs) und `loop_blocked` neu füllen;
    `loop_blocked` und `rvn_oneways` auch in die Martin-Konfiguration des Zweigs (`martin/`, `sql/60_karte.sql`).

## Schritt 3: Lückensuche je Abschnitt (Zusammenhang im Band) (2026-12-16)

`sql/70_luecken.sql`, `induktion.sh luecken` → `abgleich_rvn_luecken`. Deterministisch, ohne Induktion: wo verbindet
das RVN etwas, was das Leiternetz `abgleich_graph_rvn2026.g` im Band um die RVN-Linie nicht verbindet?

Verfahren:

- Abschnitt = Kette von RVN-Kanten (`abgleich_matching_rvn2026_korr`) über Knoten mit genau zwei Linienenden; Ende an
  Knoten mit Grad ≠ 2. Richtung 0 = entlang der Kette ab ihrem Anfangsknoten, 1 = dagegen. Einbahn-Kanten (R, G) nur in
  ihrer Richtung; ein Abschnitt hat die Richtungen, die alle seine Kanten erlauben.
- Leiter: Kanten von `g`, auf das Band (60 m um den Abschnitt) geschnitten (wer das Band verlässt, endet dort; Umwege
  außerhalb zählen nicht) und an den Rändern der Knotenscheiben geteilt. Saat = Leiterknoten in der Scheibe um den
  Anfangs- bzw. Endknoten.
- Scheibe: 25 m, mindestens 10 m über den nächsten offenen Leiter hinaus, höchstens 50 m. Am Großen Stern liegt der
  RVN-Ring auf der gesperrten Fahrbahn, der Radweg 37–45 m von den RVN-Knoten; eine feste Scheibe von 25 m meldet dort
  den ganzen Ring. Eine feste Scheibe von 45 m verdeckt kurze Lücken an Abschnittsenden (b72l1: 4198, 8).
- Stufen (Breitensuche aller Abschnitte zugleich, rekursives SQL): 1 gerichtet nur über offene Richtungen
  (faktor0/faktor1), 2 offene Kanten auch gegen die Einbahn, 3 auch gesperrte Kanten und Zusatzkanten (Treppen,
  Erschließung, Baustellen) in beide Richtungen. Befund: verbunden (1), weich_einbahn (2), weich_gesperrt (3), hart.
- Lage (Stufe 1 bei weich, Stufe 3 bei hart): die von der Anfangsseite erreichbaren Leiterstücke (Richtung 1: die die
  Anfangsscheibe erreichen) auf die Linie projiziert, ab 0 so weit lückenlos (Sprünge bis 5 m) überdeckt = `von_m`;
  ebenso von der Endseite = `bis_m`. Reichen beide Seiten aneinander vorbei, ist das Stück die Überlappung
  (`lage_art` ueberlappung: parallele Leiter ohne Verbindung). Je Richtung ein Stück; mehrere Brüche in einem Abschnitt
  liegen alle darin.

Scheibenradius, ganz Berlin (Richtungen; b72l1 gefunden = gleiche RVN-Kante, Stück ≤ 30 m entfernt; Großer Stern /
Ernst-Reuter-Platz = Lückenstücke ≤ 200 m um 13.3501/52.5145 bzw. 13.3220/52.5125):

| Scheibe | hart | weich_einbahn | weich_gesperrt | b72l1 gefunden (von 40) | Großer Stern | Ernst-Reuter-Platz |
|---|---|---|---|---|---|---|
| 25 m fest | 64 | 20 | 35 | 37 | 9 | 2 |
| 45 m fest | 59 | 15 | 25 | 34 | 0 | 0 |
| 25 m, bis 10 m über den offenen Leiter, ≤ 50 m (gewählt) | 64 | 16 | 26 | 36 | 0 | 0 |

Ergebnis (gewählt; rund 1 min, bei voller Datenbank 3,5 min):

| Abschnitte | Richtungen | verbunden | weich_einbahn | weich_gesperrt | hart | Stücke hart | Stücke weich |
|---|---|---|---|---|---|---|---|
| 921 (894 km, 107 mit Einbahn, 2 ohne Richtung) | 1 733 | 1 627 | 16 (16 Abschnitte) | 26 (15) | 64 (33) | 33, 4,87 km | 34, 2,86 km |

Stücke je Abschnitt und Art (die beiden Richtungen einer harten Lücke sind ein Stück); 92 RVN-Kanten berührt.

Vergleich mit `abgleich_rvn_b72l1.rvn_luecken` (40 Lücken, 4 285 m, RVN unkorrigiert): 34 hart gefunden (4 057 m),
2 weich_gesperrt (140 m: 0010_39580019.01, 39580018_39580019.01, Abschnitt 5), 4 nicht (88 m):

- 0198_0201.01 865–890 m (Ende) und 36480002_0396.01 20–35 m: Abschnitt hart, das Stück liegt aber anderswo im
  Abschnitt (je Richtung nur ein Stück).
- 48630078_48630040.01 (32 m) und 48570007_0001.01 (16 m), lage ganz: im Leiternetz verbunden; b72l1 sah dort kein
  Feld, der Graph hat aber den Weg.

Frühere Fehlalarme: RVN-Kanten 2523, 928, 2077 ohne Lücke; Großer Stern und Ernst-Reuter-Platz ohne Lücke.

Neu gegenüber b72l1: 7 harte Stücke (594 m), 28 weiche (2 185 m). Stichprobe (Leiter in 15 m um das Stück):

| element_nr | Ort | Befund | Stück | Urteil |
|---|---|---|---|---|
| 51620002_0221.01 | 13.46722 / 52.58536 | hart, luecke 341 m | nur ein gesperrter Feldweg (track), nächster offener Leiter 18 m | echt: RVN ohne Leiter |
| 0019_44530064.01 u. a. (Linkstraße / Reichpietschufer) | 13.37379 / 52.50379 | hart, ueberlappung 125 m | Radweg einbahn, gesperrte Fahrbahn | Umweg: mit Band 100 m verbunden |
| 44540014_44530033.01 | 13.37557 / 52.50986 | hart, ueberlappung 0 m | Gehwege, Treppe | Umweg: mit Band 100 m verbunden |
| 55570005_55570007.01, 0701_55570008.01 (Landsberger / Märkische Allee) | 13.53911 / 52.53974 | hart, 55 m und 38 m | Baustelle | echt (Baustelle, auch über sie nicht durchgehend) |
| 55560016_55570016.01 | 13.53720 / 52.53918 | weich_gesperrt, 233 m | Baustelle 359 m | echt (Baustelle) |
| 44550019_44550017.02 (Friedrich-List-Ufer) | 13.37069 / 52.52539 | weich_gesperrt, 88 m | Baustelle 149 m | echt (Baustelle) |
| 48570013_48570014.02 (Dunckerbrücke) | 13.42375 / 52.54582 | weich_gesperrt, 38 m | Baustelle 155 m | echt (Baustelle) |
| 43600018_43600032.02 (Mariabrunner Weg) | 13.35537 / 52.56641 | weich_einbahn ri 0, 245 m | Wohnstraße einbahn 266 m | echt: Einbahn ohne Freigabe |
| 41570002_41570018.02 (Seestraße) | 13.32838 / 52.53902 | weich_einbahn ri 1, 89 m | Einrichtungsradweg 113 m | echt nach Leiternetz |

Befund: die Suche findet 36 der 40 b72l1-Lücken ohne Induktion und ohne Fehlalarm an den bekannten Stellen. Neue
weiche Lücken sind meist Baustellen (`highway=construction`) und Einbahnen (Einrichtungsradwege, Einbahnstraßen), also
Stellen, an denen das Leiternetz in einer Richtung wirklich nicht durchgeht. Harte Überlappungen sind zum Teil Umwege
knapp außerhalb von 60 m (Potsdamer Platz). Stücke unter 2 m (`lage_art` luecke, z. B. 44520003_0016.01) sind echte
Trennungen, deren Lage aber nur der Punkt ist, an dem sich die Überdeckungen beider Seiten treffen.

## Schritt 4: Ketten blockierter Richtungen als Fenster (`--ind_umlauf_fenster`, 2026-12-17)

Test je Richtung: die Fläche rechts (ihr Umlauf, Teil ohne Brücken) ist im Uhrzeigersinn ganz befahrbar; sonst bekommt die
Richtung aus dem eigenen Umlauf keinen Weg (`umlauf_blockiert`). Neu mit Schalter (Standard aus): in jedem blockierten
Teil bilden aufeinanderfolgende erlaubte Halbkanten zwischen zwei sperrenden Halbkanten eine Kette (Sehnen und
Schlussstraßen der Fahrbahnpaare kurz, große einmal blockierte Teile lang). Je Kette Fenster (bis `fenster_max_m`) im
zweiten Fensterlauf nach den Flächenlösungen; Schienen nur an den Kettenenden = Netzknoten der Wege aller Richtungen an
diesem Knoten, die nicht in einer Kette liegen und nicht aus einem blockierten Umlauf stammen, bis 40 m; innen Schiene
nach Station. Der Weg aus dem eigenen (blockierten) Umlauf entfällt; ohne Schiene an einem Ende kein Fensterweg (Wege aus
dem ersten Fensterlauf bleiben).

Test lokal (2 500 m): Großer Stern und Südostallee ohne Ketten, gleich; Breitscheidplatz 4 Ketten: gleich HMM 635 → 639,
ohne Weg 3 → 0 (Sehnen 40520002_40520068.01 und 40520016_40520069.01 je beide Richtungen: Mischverkehr wie HMM);
Grünau 2 Ketten ohne Schiene (Müggelberge 59430029/30/34/35), Wege aus dem ersten Fensterlauf, gleich.

Ganz Berlin: 45 blockierte Teile, 175 Richtungen in 21 Ketten → 39 Fenster, 7 Ketten ohne Weg in 40 m an einem Ende.
11 Labels anders: 6 zum HMM (Breitscheidplatz 4, 55570018_55570007.01 ri 1, 40460013_40460014.01 ri 1,
54560004_55560016.01 ri 0), 3 weg (Südstern 46510033_46510032.01 beide Richtungen Kreuzungsweg → Mischverkehr bzw.
Sonstige Wege, 54560007_54560008.01 ri 0 Radweg → Mischverkehr), 1 neu ohne Weg (55570018_0700.01 ri 0, Kette ohne
Schiene). Getrennte Übergänge 1 449 → 1 443.

Offen: Übergänge `ohne` 180 → 298 (direkt −70): der Verbinder zwischen aufeinanderfolgenden Richtungen findet bei
Fensterwegen der Ketten offenbar keinen Strom; prüfen. Südstern-Sehne prüfen (HMM Kreuzungsweg).

Nachtrag (2026-12-17): `--ind_umlauf_fenster` ist jetzt Standard. Eine Kette ohne Schiene an einem Ende behält den Weg
aus dem eigenen (blockierten) Umlauf; vorher blieb sie ohne Weg, und die große Fläche 67 (Müggelheim, 96 Richtungen in
einer Kette) verlor alle Wege. Ganz Berlin (`abgleich_rvn_np2`): gleich HMM 9 909, ohne Label 28, Richtungen ohne Weg
81 (vorher 85). Martin `induction_no_path` (Flächen, Fenster, Brücken mit Richtungen ohne Weg) aus diesem Lauf.

## Schritt 5: Profilweg je Fläche (`--ind_pfad_profil`, `--ind_profil_strafe`, 2026-12-17)

Das Label kommt aus dem Strom (je 5-m-Bin die Siegerform, Summe aller parallelen Leiter), der Weg bisher aus dem
schwersten Kreis der Zerlegung; beide passen oft nicht zusammen (Weg auf dem Gehweg neben der Straße). Neu mit Schalter
(Standard aus): je Fläche zusätzlich der günstigste Kreis mit Umlaufzahl 1 auf dem vollen Strom (dieselbe Suche wie die
Zerlegung: gehobener Graph mit Windungszahl über einen Strahl, Dijkstra von den Nahtleitern), Kosten Länge·Imax/|I| +
Strafe je Meter, auf dem die Form des Leiters nicht der Siegerform des Bins entspricht, auf den er projiziert
(Sonderleiter `#…` zählen als abweichend). Der Kreis wird wie die anderen an den Sektorgrenzen geschnitten; sein Stück
ist der gewählte Weg der Richtung, die Alternativen bleiben aus der Zerlegung. Das Label bleibt unverändert. Fenster
(Stummel, Spitze–Spitze, Ketten) noch ohne Profilweg.

Ganz Berlin, Stand aller Korrekturen vom 2026-12-17 (Weg-Lesart = Form mit den meisten Metern auf dem Weg, ohne
Kreuzungswege außer es gibt nur diese):

| Strafe | gleich HMM (Label) | Weg-Lesart = Label | Weg-Lesart = HMM | ohne Wegzeilen | getrennt | Weg km |
|---|---|---|---|---|---|---|
| ohne Profilweg (`abgleich_rvn_uf_b_false`) | 9 906 | 10 092 | 9 621 | 126 | 1 449 | 1 880 |
| 2 | 9 906 | 10 148 | 9 667 | 126 | 1 352 | 1 879 |
| 10 | 9 906 | 10 186 | 9 684 | 117 | 1 328 | 1 881 |
| 30 (Standard des Schalters) | 9 906 | 10 207 | 9 692 | 112 | 1 315 | 1 882 |
| 100 | 9 906 | 10 211 | 9 695 | 110 | 1 323 | 1 882 |
| 30, auch Fenster (`abgleich_rvn_prof_f30`) | 9 906 | 10 228 | 9 714 | 112 | 1 296 | 1 883 |

Befund: der Weg folgt dem Label deutlich öfter (+115 Richtungen), und die Wege aufeinanderfolgender Richtungen treffen
sich öfter (−134 getrennte Übergänge), ohne Umwege (Weg-km gleich). Profilweg auch für die Fenster (Stummel, Spitze–Spitze, Ketten): je Fenster die Siegerform je 5-m-Bin längs der
Fensterlinie aus dem Fensterstrom, günstigster Weg von Schiene zu Schiene mit derselben Strafe; bei Halbkanten in
mehreren Fenstern der häufigste Profilweg. Die Verteilung eines Wegs auf die Abschnitte ist dafür eine eigene Funktion
(`verteile`); ohne Schalter bleibt der Lauf in allen Tabellen gleich (geprüft). Mit Fenstern: Weg = Label +21,
getrennt −19. Offen: Rest-Abstand Weg ↔ Label (425 Richtungen, davon 112 ohne Wegzeilen; Lesregel Meter auf dem Weg
gegen Siegerform je Bin).

## Schritt 6: Stützleiter auch in Fenstern, Brückenschleifen und (wahlweise) im Knotenring (2026-12-17)

Bisher hatten nur Flächen einen virtuellen Stützleiter längs der RVN-Linie (Widerstand Länge·stuetz = 10·Länge); in
Fenstern, Brückenschleifen und im Knotenring scheiterte die Lösung an einer Lücke. Neu (gleicher Widerstand, nie Teil
eines Wegs):
- Fenster (`--ind_fenster_stuetz`, Standard an): je Halbkante des Fensters ein Stützleiter zwischen den nächsten
  Netzknoten an ihren Enden.
- Brückenschleifen (`--ind_bruecke_stuetz`, Standard an): Stützleiter längs der Linie Start -> Ende.
- Knotenring (`--ind_ring_stuetz`, Standard aus): Schiene 0 -> Knotenpunkt -> Schiene 1.
- Strom über die Stützleiter aller Lösungen in `<schema>.stuetz_strom` (Art, Richtung, Anteil am Gesamtstrom bzw.
  Höchststrom der Fläche, Länge) als Lückensignal.

Ganz Berlin (alle drei aus = Stand vorher, gleich bis auf Gleichstand-Rauschen):

| Lauf | gleich HMM | ohne Label | ohne Weg | Fenster ohne Weg | Schleife kein Weg | Brüche im Umlauf | Knotenring offen |
|---|---|---|---|---|---|---|---|
| aus (`abgleich_rvn_st_aus`) | 9 909 | 28 | 81 | 7 | 19 | 351 | 104 |
| Standard: Fenster + Brücken (`abgleich_rvn_st_std`) | 9 916 | 28 | 79 | 1 | 17 | 362 | 108 |
| zusätzlich Knotenring (`abgleich_rvn_st_ring`) | 9 916 | 28 | 79 | 1 | 17 | 362 | 110 |

Die Fenster der Außenfläche (Spitze–Spitze, 104 km) scheiterten bisher alle bis auf eines (11 km) an Lücken; jetzt
bekommen 245 Richtungen ihren Weg aus einem Fenster statt aus der Fläche und 197 statt aus einer Brückenschleife. Von den
24 Richtungen dieser Fenster ohne Weg liegen 15 auf harten oder weichen Lücken der Lückensuche (Stützanteil meist
0,88–1,00), 3 ohne Abschnitt (Spreetunnel Friedrichshagen 0,90 / 1,00: der Tunnelweg fehlt im Leiternetz, weil er nur
über Treppen angebunden ist und als Insel entfernt wird), 6 auf verbundenen Abschnitten (kurze Kanten in schwachen
Flächen, Brückenschleifen „Start = Ende“ / „kein Weg“).

Stützanteil >= 20 %: Flächen 50, Brücken 38, Fenster 4 (Richtungen), Knotenring 126 von 1 221 Abbiegungen. Offen:
Stützstrom als Lückenerkennung mit der Lückensuche vergleichen; Brüche im Umlauf +11 und Knotenring +4 prüfen.

## Refaktor: Komponenten (2026-12-17)

Ohne Verhaltensänderung: `induktion.rs` (rund 4 200 Zeilen) in Komponenten geteilt (Tabelle in README, „Aufbau“):
Topologie, Leiternetz, Induktions-Löser (Kern, Flächen, Brückenschleifen), Zweipol-Löser (Kern, Fenster, Knotenring),
Lesart, Ablauf, Ausgabe. Jeder Teilschritt ganz Berlin gegen die Referenzläufe `abgleich_rvn_st_std` (Standard),
`abgleich_rvn_st_ring` (`--ind_ring_stuetz`) und `abgleich_rvn_gold_prof` (`--ind_pfad_profil`), alle Tabellen
zeilengleich; Abweichungen nur an bekannten Gleichständen (Richtung/Alternativen rvn 2656, 2643; Pfad rvn 3405–3410
mit gleich langen Zwillingsleitern), die auch zwischen zwei Läufen desselben Programms wechseln. Der letzte Stand ist in
allen drei Läufen ohne jede Abweichung.


## Schritt 7: Brücken nur als Zweipol, Sehnen der Außenfläche aufgelöst (`--ind_bruecke_zweipol`, `--ind_aussen_sehnen`, 2026-12-17)

Anlass: 38530026_38530040.02 ri 1 (Halensee) las „Keine Radinfrastruktur“ (HMM: Radweg). Die Linie liegt in Fläche 49 auf
einer Sehne: Trabener Steg und Halenseestraße kreuzen sich ohne Knoten (Brücke), die Face-Suche (rechteste Abbiegung an
Knoten) kann dort nicht abbiegen und läuft beide Seiten der Sehne in derselben Fläche. Fläche 49 hat damit ≥ 2 Stummel
(Fenster Spitze–Spitze über 15,5 km, der Strom nimmt den kurzen Weg), die virtuelle Brückenschleife fand den Radweg nicht
(nur nächster Knoten an den Enden, Leiter nur 10 m über die Enden).

Klassen allein aus Topologie und Winkelordnung (ohne Kreuzungsgeometrie):
- Linie im Inneren einer Fläche: beide Halbkanten im selben Umlauf (bisheriges „Brücke“).
- davon Graph-Brücke (kein Weg außen herum, Tarjan): Stummel / Sackgassenbaum (Berlin 527 Linien: 525 Sackgassenbäume +
  2 Linien Zufahrt Flughafen Tegel); keine Graph-Brücke: Sehne (liegt auf einem Kreis, Kreuzung ohne Knoten; 201 Linien).
- Von 12 RVN-Kreuzungen ohne Knoten sind nach Urteil nur 2 fehlende Knoten (44610041_45610001.01 x 44610044_45610002.01,
  41510040_41500035.01 x 0165_41510035.01), die übrigen höhenfrei oder Planungsrouten.

`--ind_bruecke_zweipol` (Vorgabe aus): keine virtuellen Brückenschleifen; jede innere Fläche per Induktion (auch mit
mehreren Stummeln), Stummel und Sehnen danach als Zweipol mit Schienen aus den Flächenwegen; ohne Zweipol-Weg kein Weg.
`--ind_aussen_sehnen` (Vorgabe aus): Sehnen der Außenfläche (beide Seiten außen, keine Graph-Brücke) an ihren Kreuzungen
ohne Knoten auflösen: von den zwei Abschnitten (über Knoten vom Grad 2 bis zum nächsten Knotenpunkt) der kürzere raus aus
den Flächen; er bekommt einen eigenen Umlauf hin und zurück (Fenster Fuß -> Fuß). Aufgelöst: Spandau (raus Spekteweg /
Galenstraße, 18 Linien, 3,8 km; bleibt Falkenseer Chaussee 5,3 km), Marzahn (raus 0031_0022.01, 2 Linien, 1,1 km).

| Lauf (ganz Berlin) | gleich HMM | ohne Pfad |
|---|---|---|
| Standard (`abgleich_rvn_st_std`) | 9 916 | 28 |
| `--ind_stummel_wie_einer` | 9 917 | 29 |
| `--ind_bruecke_zweipol` (`abgleich_rvn_bz_zp`) | 9 817 | 148 |
| `--ind_bruecke_zweipol --ind_aussen_sehnen` (`abgleich_rvn_as_zpas`) | 9 881 | 83 |

Rest ohne Pfad mit beiden Schaltern (83): 25 auch im Standard ohne Pfad; 28 Sehnen innen (Esplanade / Dolomitenstraße /
Norwegerstraße in Fläche 17, Kynaststraße, Märkische Allee), 16 Stummel innen und 14 echte Stummel der Außenfläche
(Advokatensteig, Alt-Pichelsdorf, Bucher Chaussee, Wassersportallee …). Innen fehlt meist die Schiene: die Fläche ist schwach
und hat am Fuß keinen Flächenweg in 40 m. Standard unverändert (bis auf die Zwillingsleiter rvn 3405–3410).
Offen: Fuß ohne Schiene (Sammelschiene am Fuß als Rückfall?), Stummel der Außenfläche ohne Fenster-Weg.

### Schritt 7b: Schiene am Fuß aus allen Richtungen, Sammelschiene als Rückfall (unter `--ind_bruecke_zweipol`, 2026-12-17)

Bisher kam die Schiene eines wartenden Stummel-/Sehnen-Stücks nur aus den Wegen der eigenen Fläche; ohne Flächenweg in 40 m
fiel das Stück weg (6 Stücke, 37 Richtungen). Beispiel Spindlersfelder Straße 57470008_57470005.01: am Fuß treffen die große
Fläche 264 (ohne Weg am Fuß) und eine kleine Fläche 275 (Weg 15 m vom Fuß); die Face-Suche legt den Stummel in 264.
Neue Reihenfolge je Fuß: 1. Wege der eigenen Fläche, 2. Wege aller Richtungen am Fußknoten (wie `schiene_nb` der Sehnen-
Ketten), 3. Sammelschiene nach Station (Netzknoten bis `fenster_bus` um das Ende). Ganz Berlin (`abgleich_rvn_fs_zpas`, mit
`--ind_aussen_sehnen`): Füße 116 / 2 / 4; ohne Pfad 83 -> 50, gleich HMM 9 881 -> 9 908 (Standard 9 916 / 28). Von den 37
Richtungen haben 33 jetzt einen Weg (27 gleich HMM, Standard 28); Spindlersfelder Straße beide Richtungen Radweg wie HMM.
Ohne Weg bleiben 0050_0021.01 und 47590033_0050.01 (Pankow, Fläche 18, beide Richtungen): Stück gelöst, Weg trifft sie nicht.
Standard unverändert (bis auf die Gleichstand-Zeilen rvn 2656/2643).

Vorgabe ab 2026-12-17: `--ind_bruecke_zweipol` und `--ind_aussen_sehnen` an (mit der Fuß-Schiene aus Schritt 7b). Lauf ohne
Schalter (`abgleich_rvn_std2`) zeilengleich mit `abgleich_rvn_fs_zpas`: ohne Pfad 50, gleich HMM 9 908 / 10 653. Neue
Referenz für Vergleiche: `abgleich_rvn_std2`; der alte Standard bleibt mit `--ind_bruecke_zweipol false
--ind_aussen_sehnen false` erreichbar (`abgleich_rvn_st_std`).
