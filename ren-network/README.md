# REN+

`merge_networks.py` ist **Schritt 1** der Pipeline (bisher `unify_networks.py`, Gesamtbild: [`docs/network-pipeline.md`](../docs/network-pipeline.md)): Es führt die Netzquellen zu einem einheitlichen **Rohnetz** für REN+ zusammen (`ren_netz_roh.gpkg`), reine Rohdaten ohne Bezug zur App Netzanpassungen oder zu den Radfernwegen. Danach folgen:

| Schritt | Skript | Ergebnis |
|---|---|---|
| 1 | `ren-network/merge_networks.py` | `ren_netz_roh.gpkg` |
| 2 | `netzanpassungen/match_cycle_routes.py` | `netzanpassungen/output/ren_netz_auto.gpkg`, `radfernweg_abschnitte.gpkg` |
| – | `netzanpassungen/write_app_input.py` | `netzanpassungen/output/nicht_freigegeben/netzanpassungen_<gebiet>.json`, nach der Freigabe in `output/released/` für die App |
| 3 | `netzanpassungen/apply_app_result.py` | `ren_netz.gpkg` (Kunde), `ren_netz_korrigiert.gpkg` (Matching, Mapping), jeweils mit Kartierung |

Das ganze Netz, das der Kunde bekommt, ist `ren_netz.gpkg`; mit Lagekorrekturen daneben `ren_netz_korrigiert.gpkg` (siehe [Ergebnisnetze](#ergebnisnetze-schritt-3)). Die Kartierung (ohne die 2025 schon gelieferten Kanten, siehe [Lieferung 2025](#lieferung-2025)) schreibt Schritt 3 für beide.

```bash
python ren-network/merge_networks.py
python ren-network/test_auto_nodes.py       # Selbsttest Knoten und element_nr
python ren-network/test_parallel_edges.py   # Selbsttest parallele Linien und Kantenenden am Knoten
```

## Eingangsdaten

| Datei | Inhalt |
|---|---|
| `data/netzquellen/radverkehrsnetz_<Stand>.gpkg` | Radvorrang- und Ergänzungsnetz; der Stand, mit dem gerechnet wird, steht in `RADVERKEHRSNETZ_STAND` (`data/download_inputs.py`), alle Stände in [`netzstaende/README.md`](../netzstaende/README.md) |
| `data/netzquellen/radschnellverbindungen.gpkg` | Radschnellverbindungen |
| `data/netzquellen/hauptstrassennetz.gpkg` | Hauptstraßennetz |
| `data/Berlin Straßenabschnitte Detailnetz.fgb` | Straßenname, Straßenklasse, Autobahn-Kennung, Knotenpunkt-IDs |
| `data/Berlin Verbindungspunkte Detailnetz.fgb` | Knotenpunkte für die Berechnung fehlender `element_nr` |
| `data/Berlin Bezirke.gpkg` | Bezirksnummer |
| `data/Berlin Bezirke Zusatzflächen.gpkg` | Bezirksnummer für Kanten außerhalb der Bezirksgrenzen (siehe [data/README.md](../data/README.md#zusatzflächen-der-bezirke)) |
| KV-Datenbank der App Netzanpassungen (Gebiet `berlin`) | die 53 virtuellen Knoten von 2025 (Einträge `virtual_node` mit `herkunft: rvn_2025`); nur die aktiven teilen das Netz. Die Lieferung selbst (`netzanpassungen/one_time_import/2025/Virtuelle-Knotenpunkte.gpkg`) ist Archiv und wird nicht gelesen. Sind nicht alle 53 in der App, bricht der Schritt mit einem Hinweis ab (Gebiet `berlin` einmal angemeldet in der App öffnen) |
| `../tilda-static-data/geojson/region-infravelo/infravelo-datensatz-c-fortlaufend/aggregated_rvn_final.geojson.gz` | Ergebnis der Bearbeitung 2025 (Radvorrangnetz). Lebt nur in `tilda-static-data`, das als Schwesterordner ausgecheckt sein muss |

Die Dateien in `data/netzquellen/` und die Verbindungspunkte sind nicht versioniert. Liegt neben dem versionierten Detailnetz ein neuerer Stand mit Datum im Namen (`Berlin Straßenabschnitte Detailnetz <Datum>.fgb`, ebenfalls nicht versioniert), wird der jüngste verwendet. Beide Detailnetz-Layer kommen aus dem [WFS Detailnetz Berlin](https://daten.berlin.de/datensaetze/detailnetz-berlin-wfs-4f2045ef):

```bash
cd data
ogr2ogr -f FlatGeobuf "Berlin Verbindungspunkte Detailnetz.fgb" "WFS:https://gdi.berlin.de/services/wfs/detailnetz" "detailnetz:a_verbindungspunkte"
ogr2ogr -f FlatGeobuf -nlt MULTILINESTRING "Berlin Straßenabschnitte Detailnetz $(date +%F).fgb" "WFS:https://gdi.berlin.de/services/wfs/detailnetz" "detailnetz:c_strassenabschnitte"
```

Das Touristische Radnetz (Radfernwege) hat weder `element_nr` noch Netzknoten und kommt erst in Schritt 2 dazu (`netzanpassungen/match_cycle_routes.py`); `routen_fernradweg` ist hier noch leer.

## Ablauf

1. **Laden** der drei Netze in ein gemeinsames Schema (EPSG:25833).
2. **Autobahnen entfernen**: Kanten des Hauptstraßennetzes, die im Detailnetz als Autobahn geführt sind (`strassenklasse2` = `AUBA` oder `AUTO`, inkl. Zubringer und Anschlussstellen), entfallen. Gehört dieselbe Kante auch zum Radverkehrsnetz oder zu einer Radschnellverbindung, bleibt sie über diese Quelle erhalten und wird im Log aufgelistet.
3. Einzelne Kanten, die die Autobahn-Regel nicht erfasst (z. B. der Tunnel Tiergarten), bleiben im Rohnetz. Sie werden in der App Netzanpassungen ausgeschlossen, in `ren_netz.gpkg` und `ren_netz_korrigiert.gpkg` sind sie als `ausgeschlossen` markiert, die Kartierung lässt sie weg (bis 2026-11-10 stand dafür die Liste `ausschluss_element_nr.csv`; ihre 19 Kanten wurden in `netzanpassungen/one_time_import/altlisten_korrekturen.json` übertragen; die Liste liegt mit `rvn_korrekturen.csv` und `opposite_edge_overwrite_element_nr.txt` im Archiv `netzanpassungen/one_time_import/2025/`).
4. **Fehlende `element_nr` berechnen** (the functions `assign_element_numbers` and `assign_node_ids_to_points` from `processing/helpers/knoten_ids.py`): Knotenpunkte (Verbindungspunkte mit ID über `assign_node_ids_to_points`) an den Kantenenden suchen, ohne Knotenpunkt entlang verbundener Kanten derselben Quelle weitersuchen. Verbindet das Detailnetz dieselben Knoten, wird dessen `element_nr` übernommen (richtungsunabhängig, bei mehreren die geometrisch nächste), sonst `von_bis.01`. Ohne Knotenpunkt an beiden Enden bleibt die Kante ohne `element_nr`.
5. **Zusammenführen** zu einer Kante pro `element_nr`. Die Geometrie kommt immer aus der Quelle mit höchster Priorität (Radverkehrsnetz > Radschnellverbindungen > Hauptstraßennetz als Plan B), auch wenn sie kürzer ist. Reicht eine nachrangige Quelle mit derselben Nummer an einem Ende weiter (mehr als 15 m neben der vorrangigen Linie, mindestens 10 m lang, z. B. das Hauptstraßennetz über das Ende des Radverkehrsnetzes hinaus), wird dieses Stück eine eigene Zeile ohne `element_nr` mit den Attributen seiner Quelle; ein Stück in der Mitte, das nur eine Weile neben der Linie liegt (Radschnellverbindung auf der Y-Trasse bis 23 m daneben), bleibt Teil der Kante. Die Klasse `radverkehrsnetz` kommt nur aus dem Datensatz Radverkehrsnetz (Spalte `ist_radvorrangnetz`) und wird in Schritt 7a über die Geometrie gesetzt; Radschnellverbindungen und Hauptstraßennetz tragen keine, eine Kante nur aus ihnen ist „Kein Radverkehrsnetz vorhanden“. Kanten ohne `element_nr` bleiben einzeln.
   - **Kantenenden am Knoten ihrer `element_nr`**: Ein Ende, das weiter als 3 m von jedem Knotenpunkt (und weiter als 2 m von jedem Knoten von 2025) liegt, aber höchstens 15 m vor oder hinter dem Knotenpunkt, den seine `element_nr` nennt, endet auf diesem Knoten: Die Linie wird bis zum Knoten verlängert, ein Überstand abgeschnitten. Enden anderer Linien, die dort auf dieses Ende trafen, gehen mit. Sonst entstünde dort ein Knotenvorschlag, oft mitten auf einer anderen Kante, die dann geteilt würde (z. B. `P372939-5822269`: das Radverkehrsnetz endet 10 m vor 27570001 auf dem Brunsbütteler Damm). Toleranz aus den Daten (Berlin, 2026-11-19): Von den Enden ohne Knotenpunkt liegen 95 bis 10 m vor einem genannten Knoten, 126 bis 15 m, 138 bis 20 m, der Rest weiter (bis mehrere km). Treffen sich dort mindestens drei Linien, die alle denselben Knoten nennen, gilt 20 m (z. B. 57420036, Richterstraße: das Radverkehrsnetz trifft sich 16,1 m nördlich des Knotens, Hauptstraßennetz und Detailnetz auf ihm). 20 m für jedes einzelne Ende würde an verworrenen Stellen (57480005/57480022) Linien falsch verlegen. Ein Ende, an dem Linien enden, die einen anderen Knoten nennen, bleibt liegen (sonst risse die Kreuzung auseinander; dort entsteht ein Vorschlag), ebenso ein Ende, dessen Verlängerung die Linie auf sich selbst zurückfalten würde. 129 Enden werden verschoben (Median 5 m).
   - **Parallele Linien verschiedener Quellen**: Linien verschiedener Quellen zwischen denselben zwei Knoten (laut `element_nr`), die höchstens 15 m auseinander liegen (Hausdorff), werden eine Kante, auch wenn die Quellen verschiedene `element_nr` tragen. Das ist der häufige Fall: Das Radverkehrsnetz trägt oft eine ältere Nummer als Detailnetz und Hauptstraßennetz (z. B. Am Zeppelinpark: Radverkehrsnetz `27570001_28560007.01`, Hauptstraßennetz und Detailnetz `27570001_28560007.02`), das Zusammenführen pro `element_nr` fand sie deshalb nicht. Geometrie und Attribute wie oben (Geometrie der vorrangigen Quelle unter den Linien, die beide Knoten erreichen, also höchstens 10 m kürzer als die längste sind: eine Radverkehrsnetz-Linie, die vor dem Knoten endet, würde die Kante von der Linie wegziehen, auf der in der App von Hand gearbeitet wurde, z. B. Am Zeppelinpark; `radverkehrsnetz` aus den Zeilen, deren Radverkehrsnetz-Linie die Zeile ganz abdeckt, bis Schritt 7a sie über die Geometrie setzt; `netz_quellen` alle Quellen; `strassenname`, `strassenklasse` aus der Quelle, die sie hat). Die Kante behält die Nummer, die im Detailnetz steht, sonst die niedrigste; die anderen Nummern entfallen. Alle Linien einer Gruppe liegen paarweise höchstens 15 m auseinander (keine Kette 0, 14, 28 m). Zwei verschiedene Nummern, die beide im Detailnetz stehen, bleiben getrennt (zwei Fahrbahnen). Linien derselben Quelle zwischen denselben Knoten bleiben getrennt (echte Parallelkanten), außer sie liegen höchstens 2 m auseinander: Dann ist es dieselbe Linie doppelt, meist eine Radschnellverbindung ohne `element_nr` auf einer Kante, die sie schon enthält (z. B. `39560026_39560027`). Das nächste Paar derselben Quelle liegt mehr als 15 m auseinander. Nach dem Teilen an Knoten (Schritt 7) gilt dieselbe Regel noch einmal für die Teilkanten zwischen denselben Endknoten (z. B. `0050_0021`: Radverkehrsnetz, an zwei Knoten von 2025 geteilt, und eine Radschnellverbindung ohne `element_nr` dazwischen). Toleranz aus den Daten (Berlin, 2026-11-19): Von 154 solchen Knotenpaaren liegen 149 innerhalb von 15 m (134 innerhalb von 5 m), dann 16,1 m (ein Ende 16 m vor seinem Knoten), 22 m und 35 m. Ergebnis: 152 + 22 Linien weniger; 16.332 Kanten mit `in_detailnetz = ja` (vorher 16.304).
6. **Detailnetz**: Straßenname und -klasse über `element_nr` ergänzen; Abweichungen zum Hauptstraßennetz werden geloggt.
7. **Virtual nodes, node proposals and unique `element_nr`** (`ren-network/auto_nodes.py`, English since this step): every edge gets a unique `element_nr` `<von>_<bis>.<nn>` built from its two end nodes (`nn` counts per unordered node pair above the REN+ and Detailnetz numbers). End nodes are the Detailnetz nodes (end within 3 m), the active ones of the 53 virtual nodes of 2025 (numbers `0001`–`0053`, read from the app's KV database through `read_registry()` in `data/virtuelle_knotenpunkte.py`; they are entries of the app since the one-time takeover) and **node proposals** found by snapping (tolerance 2 m, chosen from the data: 606 of 633 loose ends touch another edge exactly, 621 within 2 m):
   - **on an edge** (`on_edge`): an edge end lies on the interior of another REN+ edge; the other edge is split there. A 2025 node within 2 m of such a point is that node (no proposal); every 2025 node also splits the edges passing through it.
   - **junction**: edge ends that meet with no official node and no edge passing through share one proposal.
   - **dead end** (`dead_end`): an end that touches nothing gets a proposal.
   - **overlapping source networks**: an official node where an edge ends splits another edge whose interior passes within 6 m of it, when the ending edge runs along that edge (at least 80 % of it within 5 m). Two source networks then cut the same street at the same nodes, and the rule for parallel lines makes one edge of each pair of pieces, with both sources in `netz_quellen`. Example: Mönchmühler Straße, Radverkehrsnetz `45640033_45650003.01` over the Hauptstraßennetz edges `45640033_45640175.01` and `45640175_45650003.01`. Only a line of another digitization is split: the ending edge must come from another combination of source networks, and a line whose `element_nr` is in the Detailnetz stays whole (it is the reference cut; two Detailnetz lines side by side are a carriageway and a path). A crossing edge (a bridge over a street that ends below it) does not run along and stays whole; an edge whose `element_nr` an entry of the app names stays whole as well (logged). The 6 m cover an older digitization of the same street beside the Detailnetz (Hauptstraße, Rummelsburg: the Radverkehrsnetz still has the geometry and numbers from before 2021, 4-8 m beside the Detailnetz, and its line 51520045_51520046.01 runs past the newer node 51520406 about 4 m away). Berlin, 2026-12-01: 48 edges split; pairs of the cause `quellnetze_ueberlappend` in `parallele_kanten.csv` 89 -> 2.
   - **pairs merged in the app**: where two REN+ edges are one stretch but the rules above do not catch it (e.g. their ends lie 3 m apart, at a node the app accepted), a person decides „Zusammenlegen“ in the queue „Parallele Kanten“ of the app (`parallel_check`, `ergebnis = zusammenlegen`). Step 1 reads these decisions on every run, after numbering, and makes one edge of each pair with `combine_parallel`: the edge keeps the `element_nr`, end nodes and geometry of the member the person chose to keep („Zusammenlegen, diese behalten“, field `behalten`; for a line that runs on to a wrong node), else of the member in the Detailnetz, else of the one from the higher-ranked source, else of the longer one, so number, nodes and line stay those the pair was decided on; class and Radschnellverbindung are measured afterwards (7a). Pairs that share an edge are applied in a chain. The decision keeps the two `element_nr` stable (they count as app references). A pair whose edges step 1 no longer has is logged and skipped, and so is a pair whose edges no longer lie on each other (the shorter one within 25 m of the other on less than 80 % of its length, the corridor of the queue): one of the numbers now names another piece of the line (Cecilienstraße `58550028_58550039.01` after the cut by class). A kept line that is not the line of the Radverkehrsnetz stays; `radverkehrsnetz_abgleich.csv` lists it as `versatz` (Oberbaumstraße `49520012_49520051.01`, Detailnetz, also as `klasse`: 24 m of it lie on a Radvorrangnetz line). Where exactly one edge is left at a node of the edge that goes, its end is laid onto the survivor (up to 25 m, the corridor of the queue; rule `anschluss_nach_zusammenlegen` in `automatische_aenderungen.geojson`), so it stays connected (Hellersdorf 58550028); two or more ends there still meet each other and stay. Not handled: app entries on the edge that goes (virtual nodes, section assignments, corrections) and node proposals at its far end are not moved onto the survivor; after the merge the pair no longer shows in the queue, the decision stays visible in the Datenbank page of the app.
   Step 1 gives no node names or numbers of its own; numbers are given only in the Netzanpassungen app ([rules](../data/VIRTUELLE-KNOTENPUNKTE.md)). A proposal is named by its position: `P<x>-<y>`, the coordinates in EPSG:25833 rounded to whole metres (e.g. `P391234-5818765`), stable as long as the network does not change there. Its edges carry that id in `von_knoten`/`bis_knoten`/`element_nr` until the app accepts it; step 3 then replaces it by the number. Berlin, 2026-11-19: 286 proposals (112 on an edge, 162 junctions, 12 dead ends), 148 lines split, 17,313 edges, none without `element_nr` (before the two rules of point 5: 340 proposals, 17,518 edges; 57 of those proposals lay at an edge end up to 15 m off the node its `element_nr` names, 2 such remain: 10 m stubs whose both ends are nearest the same named node). An existing `element_nr` is never changed unless it has to be: an edge keeps it if it was not split (even if an end is off its node) and it is the longest line with that number. New numbers only for edges without one, the pieces of split edges (old number in `ursprung_element_nr`) and the extra lines of a duplicated number. Multi-part edges are split into separate edges (one LineString each). The step fails loudly if an `element_nr` is missing or occurs twice. `von_knoten`/`bis_knoten` are text (numbers with leading zeros, proposal ids).
7a. **Class and Radschnellverbindung by geometry** (`ren-network/source_cover.py`): the REN+ maps the Radverkehrsnetz of the customer exactly. Before the numbering of step 7, every edge with the Radverkehrsnetz is cut where the class of the WFS lines on it changes, at the end of the WFS line there; the cut becomes a node proposal, and the pieces get their class. The pieces are numbered as the edge would be without the cut (`auto_nodes.presplit_families`, column `vorab_geteilt`): where step 7 splits the edge put together again anyway (another line ends there, a node of 2025, a split elsewhere), all pieces get new numbers as the pieces of a split edge; else the longest piece keeps the number. The same holds for the line of an `element_nr` and the pieces of a lower source that runs on beyond it (point 5), where that line lies on the lower one. So the cut does not change numbers the app depends on (carriers of virtual nodes, corrections). A stretch at an end of an edge where WFS lines of both classes lie (an Ergänzungsnetz line that runs its last metres along a Radvorrangnetz line to the shared node, `42530041_42530048.01`) takes the class of the rest, unless a line of the other class lies there for at least half of its own length. The WFS uses some numbers for a Radvorrangnetz piece and the Radergänzungsnetz piece after it (Klemkestraße `44610041_45610001.01`: 116 m and 254 m), and computed numbers ran across class changes (Tempelhofer Feld); step 1 used to give such an edge the higher class. The class is measured every 2 m: WFS lines within 3 m running parallel (at most 30°); for an edge whose line a person kept in the app, within 15 m. Runs shorter than 9 m are noise at junctions (the shortest class change of the WFS that is no junction is 10.4 m, Päwesiner Weg). An edge of another source keeps no class even where a WFS line lies over it (Tunnel Tiergarten under the street). The Radschnellverbindung is not set at the cut (two lines that differ only there would not be joined in step 7); after all merges of step 1 (including the pairs merged in the app), class and Radschnellverbindung are measured once more. The Radschnellverbindungen are matched on top: an edge with the Radverkehrsnetz carries `radschnellverbindungen` in `netz_quellen` when a Radschnellverbindung line lies within 15 m on at least half of it (they are often drawn 5 to 23 m beside the street), another edge when one lies within 3 m; they do not cut edges.
8. **Bezirk** nach größtem räumlichen Anteil in den amtlichen Bezirken. Eine Kante ganz außerhalb davon (z. B. eine in der App gezeichnete Kante am Mauerradweg) bekommt den Bezirk aus `data/Berlin Bezirke Zusatzflächen.gpkg`. Liegen mindestens 10 % der Kante außerhalb der amtlichen Bezirksgrenze, nennt `bezirksnummer_hinweis` Länge und Anteil, z. B. „außerhalb der Bezirksgrenze (5,1 km, 99 %)“; sonst bleibt das Feld leer. Neue Kanten aus Schritt 2 und 3 bekommen den Bezirk auf dieselbe Weise.
9. **Abgleich mit der Lieferung 2025** über die Geometrie (siehe [Lieferung 2025](#lieferung-2025)).
10. **Abschluss**: Länge, Hauptverkehrsstraße (nur Hauptstraßennetz mit Klasse I–III), `lfd_nr`.

## Ausgabe

In `ren-network/output/` schreibt Schritt 1:

- `ren_netz_roh.gpkg` (Layer `ren_netz`), bisher `ren_netz_gesamt.gpkg`
- `virtuelle_knoten_vorschlaege.gpkg` (Layer `virtuelle_knoten_vorschlaege`): the node proposals, `id` (`P<x>-<y>`), `art` = `on_edge` | `junction` | `dead_end`, `traeger_element_nr` and `station_m` (an edge of `ren_netz_roh.gpkg` that ends there, station at that end), `geteilte_element_nr` (the edge split there, `on_edge` only) and `kanten` (all edges ending there). The app input carries them as `knoten` with `vorschlag = true` (the only virtual nodes in the file); the app's queue „Knotenvorschläge Netz“ accepts them.
- `ren_netz_roh.geojson`: dasselbe Netz in WGS84, z. B. für [play.placemark.io](https://play.placemark.io)
- `bearbeitet_2025_abweichungen.csv`: Prüfliste zum Abgleich mit der Lieferung 2025
- `radverkehrsnetz_abgleich.csv`: edges and WFS lines where the network does not map the Radverkehrsnetz and the Radschnellverbindungen (`source_cover.source_report`); empty when it does. `art`: `klasse` (more than 10 m of an edge with the Radverkehrsnetz lies on WFS lines of another class or of none, apart from up to 22 m at an end laid onto its node), `versatz` (the class holds only through a WFS line 3 to 15 m beside the edge: a line kept in the app), `radschnellverbindung` (the flag does not fit the lines), `rvn_linie_ohne_kante` (more than 10 m of a WFS line have no edge of its class within 15 m). Columns: metres of Radvorrangnetz, Radergänzungsnetz and none on the edge, `versatz_m`, `rsv_anteil`, a point `x`, `y` (EPSG:25833).
- `element_nr_nicht_im_detailnetz.csv`: Kanten, deren `element_nr` im Detailnetz fehlt
- `automatische_aenderungen.geojson`: what step 1 moved by itself, one point per edge end at its node (`automatik.py`). Rules: `anschluss_nach_zusammenlegen` (see the merged pairs above), `ende_auf_knoten` (an end up to 15 m, at junctions 20 m, beside the node its `element_nr` names) and `ende_genau_auf_knoten` (an end that counts as on a node is put exactly on it). The move never leaves a hook: where the line would turn sharply at the node, it joins the old line further along (`auto_nodes.end_at_straight`). Each point has `flaeche_m2` (the sliver between old and new line) and `pruefen`: only a move from 5 m or a sliver from 10 m² goes into the check list of the app; smaller changes are applied and documented all the same. Each point has the reason in plain German (`begruendung`), the change rows in the words of a position correction of the app (`aenderungen`), the old and new line (`vorher`, `nachher`) and a `fingerprint`. The app input carries them as layer `automatik`; the app shows them like corrections and lists them in the queue „Automatische Änderungen“. `audit_kinks.py` lists sharp kinks the pipeline made that no source has (`knicke.csv`, `knicke.geojson`). `check_regression_spots.py` checks the output of step 1 at the places where it broke hand work before (`regression_spots.json`); `1_build_ren_netz.sh` stops on a failure.

Schritt 3 schreibt dorthin die Ergebnisnetze (siehe unten): `ren_netz.gpkg` / `.geojson`, `ren_netz_kartierung.gpkg` / `.geojson`, `ren_netz_korrigiert.gpkg` / `.geojson`, `ren_netz_kartierung_korrigiert.gpkg` / `.geojson`, `korrekturen_konflikte.csv`, `radfernweg_zuordnungen.csv`. `create_mask.py`, `befahrungsbedarf/`, `ren-kartierung-tracks/` und `mapping-zuteilung/` (alle über `./build_mapper_outputs.sh`) lesen das korrigierte Netz `ren_netz_korrigiert.gpkg` bzw. `ren_netz_kartierung_korrigiert.gpkg` und filtern die Kartierung selbst; `knotenpunkte/` liest `ren_netz.gpkg`.

## Ergebnisnetze (Schritt 3)

In der App Netzanpassungen (Repo [infravelo-apps](https://github.com/FixMyBerlin/infravelo-apps), Ordner `netzanpassungen/`) werden die Radfernwege den Kanten zugeordnet und REN+-Kanten korrigiert: Stützpunkte verschieben oder einfügen, `fahrbahn_typ`, `fahrbahn_gruppe`, `verkehrsrichtung` und `radverkehrsnetz` (Netzklasse, mit Begründung) setzen, Kanten ausschließen. `von_knoten`, `bis_knoten` und `element_nr` einer Kante ändern sich dabei nie. `apply_app_result.py` liest die Einträge der App direkt aus ihrer KV-Datenbank (`netzanpassungen/kv_entries.py`, nur lesend; ersatzweise `--export` mit dem App-Export „Alle Einträge“) und spielt sie auf `netzanpassungen/output/ren_netz_auto.gpkg` (Schritt 2) ab:

```bash
python netzanpassungen/apply_app_result.py                  # Einträge direkt aus der KV-Datenbank der App (Gebiet berlin)
python netzanpassungen/apply_app_result.py --export netzanpassungen-alle-eintraege-berlin-2026-11-12.json
python netzanpassungen/apply_app_result.py --ohne-export    # nur Schritt 2, ohne Handarbeit
python netzanpassungen/test_apply_app_result.py             # Selbsttest
```

| Datei in `ren-network/output/` | Inhalt |
|---|---|
| `ren_netz.gpkg` / `.geojson` | **Kunde.** Rohnetz + Radfernwege (automatisch und von Hand) + aufgenommene Detailnetzkanten + Richtung, Fahrbahn, Ausschluss, alles aus der App markiert. Originallage, **keine** Lagekorrekturen |
| `ren_netz_korrigiert.gpkg` / `.geojson` | **Matching und Mapping.** Dieselben Kanten und Spalten, dazu die Lagekorrekturen: `lage_korrigiert` (ja/nein) und die Kennzahlen `hausdorff_m`, `max_verschiebung_m`, `differenzflaeche_m2`, `laenge_alt_m`, `laenge_neu_m` |
| `ren_netz_kartierung.gpkg`, `ren_netz_kartierung_korrigiert.gpkg` (je `.gpkg` und `.geojson`) | Kartierung der beiden Netze: ohne `bearbeitet_2025 = ja` (teilweise gelieferte Kanten bleiben) und ohne ausgeschlossene Kanten. Darauf bauen die Mapper. Dazu `abgabe` nach der `bezirksnummer` der Kante (`data/Berlin Bezirke.gpkg`), Filter für die Mapper |
| `korrekturen_konflikte.csv` | Korrekturen und Zuordnungen, die nicht angewendet wurden, mit Grund, und Hinweise zu Knoten und Kanten |
| `radfernweg_zuordnungen.csv` | Eine Zeile je Entscheidung zu einem Abschnitt (zugeordnet, keine_aktion, Konflikt) |

Spalten, die beide Netze zusätzlich zu denen von Schritt 1 tragen:

| Spalte | Inhalt |
|---|---|
| `quelle` | `radnetz`, `detailnetz_radfernweg` (in Schritt 2 automatisch aufgenommen), `detailnetz_manuell` (über eine Zuordnung in der App), `neu_gezeichnet` (in der App gezeichnete Kante). Datensatz B und C tragen sie als `kante_quelle` mit deutschem Wert (`processing/helpers/kante_quelle.py`) |
| `ursprung_element_nr` | bei Teilkanten (Teilung an einem virtuellen Knoten) die `element_nr` der geteilten Kante, sonst leer |
| `grund_aufnahme` | `radfernweg`, `radfernweg_manuell` oder leer |
| `routen_fernradweg`, `routen_quelle` | Routennamen (mehrere mit `; `); `auto`, `manuell` oder `auto; manuell` |
| `verkehrsrichtung`, `verkehrsrichtung_original`, `verkehrsrichtung_korrigiert` | B/R/G aus dem Detailnetz bzw. korrigiert; Wert vor der Korrektur; ja/nein. Kanten des Radvorrangnetzes ohne Angabe bekommen B (angenommen, `set_default_direction`): Original leer, korrigiert `ja` |
| `radverkehrsnetz`, `radverkehrsnetz_original`, `radverkehrsnetz_korrigiert` | Netzklasse (aktuell, Schritt 1 bzw. in der App korrigiert); Wert aus Schritt 1; ja/nein. Die Begründung steht in `aenderung` (`Netzklasse: <neu> (vorher: <alt>), Begründung: <Text>`); ohne Begründung gilt die Korrektur nicht |
| `fahrbahn_typ`, `fahrbahn_gruppe` | wie in der App erfasst, sonst leer |
| `ausgeschlossen`, `ausschluss_grund` | ja/nein; Kommentar der Korrektur. Ausgeschlossene Kanten bleiben in beiden Netzen, sind aber markiert |
| `eintrag_ids` | KV-Ids der Einträge, die diese Kante betreffen (`; `-getrennt) |
| `anzahl_vorgaenge`, `letzte_aenderung_am`, `letzte_aenderung_von`, `korrektur_kommentar` | Protokoll der Korrektur |
| `aenderung` | Was an der Kante geändert wurde, ein deutscher Satz je Änderung (`; `-getrennt): Schritte der Korrektur (ihre `beschreibung` aus der App), Ausschlussgrund, Zuordnung und Umlegung von Radfernwegen, von Hand aufgenommene Detailnetzkante, neu gezeichnet, geteilt an einem virtuellen Knoten, übernommener Knotenvorschlag. Lageänderungen nennt nur `ren_netz_korrigiert.gpkg`; `ren_netz.gpkg` sagt dort „Lage korrigiert (nur in ren_netz_korrigiert.gpkg)“. Leer bei unveränderten Kanten |
| `sackgasse`, `sackgasse_quelle` | `ja` an Kanten, die an einer Sackgasse enden (einem Knoten, an dem keine andere nicht ausgeschlossene Kante endet), wenn eine Quelle sie als Sackgasse kennt; `sackgasse_quelle` (mehrere mit `; `): `pruefung` (in der App-Prüfung „Sackgassen“ bestätigt, Satz in `aenderung`), `gezeichnet` (in der App mit „Als Sackgasse speichern“ gezeichnet), `detailnetz` (auch im Detailnetz endet dort nur eine Kante). Ein Netzende ohne eine dieser Quellen bleibt leer |
| `element_nr_eingabe` | `element_nr` der Kante in der App-Eingabe, wo sie sich in Schritt 3 geändert hat (Knotenvorschlag `P…` durch die Nummer ersetzt) |

Eine Korrektur wird nur angewendet, wenn die Kante noch im Eingangsnetz liegt (Schlüssel `kante.ref`: `element_nr`, ab der zweiten Linie derselben Nummer `#2`), ihre `original_coordinates` höchstens 5 cm von der Geometrie dort abweichen und das Protokoll (`original_coordinates` + `aenderungen`) den gespeicherten Stand ergibt. Sonst bleibt die Kante unverändert und steht in `korrekturen_konflikte.csv`. Das passiert, wenn sich `ren_netz_auto.gpkg` seit dem Export an die App geändert hat. Differences only at the ends of the edge do not count: step 1 may hand an edge over with an end moved onto its node or a point added or cut there (up to 3 m, the middle of both lines the same within 5 cm); the corrected line then takes the ends of the input where the correction left them (`apply_app_result.differs_only_at_ends`, the same in the app). Step 1 moves the ends of every edge the same way, with or without a correction of the app, so its geometry does not change from run to run because of the app. Zuordnungen zu Abschnitten der Radfernwege (`section_assignment`) und ihre Regeln: [`netzanpassungen/README.md`](../netzanpassungen/README.md).

Gezeichnete Kanten stehen in beiden Netzen, virtuelle Knoten der App teilen ihre Trägerkante, übernommene Knotenvorschläge bekommen ihre Nummer, offene stehen als „Knotenvorschlag noch nicht übernommen“ in `korrekturen_konflikte.csv` (Details: `netzanpassungen/README.md`). Zusätzlich schreibt Schritt 3 `netzanpassungen/output/virtuelle_knoten.gpkg` (alle Knoten der App, die 53 von 2025 eingeschlossen) und `netzanpassungen/output/touristische_kanten.gpkg` (bei jedem Lauf neu aus den Einträgen, nie nach `data/`).

**Was damit läuft.** Das Matching (`processing/process_radnetz.sh`) nimmt standardmäßig das korrigierte Netz, solange `ren_netz_korrigiert.gpkg` existiert; `--quelle original` nimmt `ren_netz.gpkg`, `--quelle korrigiert` bricht ohne die Datei ab. Ausgeschlossene Kanten entfallen dabei, und die korrigierte `verkehrsrichtung` (`verkehrsrichtung_korrigiert = ja`) gilt statt der des Detailnetzes. Das Ergebnis liegt dann auf den korrigierten Linien.

**Kartierung in TILDA.** Der Datensatz `infravelo-ren-netz-kartierung` kommt per Symlink aus `tilda-static-data` (außerhalb dieses Repos). Der Symlink muss auf `ren_netz_kartierung_korrigiert.geojson` zeigen, sonst sehen die Mapper keine Lagekorrekturen. Der Symlink wird hier nicht geändert.

**Zurück aufs Original (Rückmatching).** `map_back_to_original.py` ist Schritt 5 von `processing/execute_processing.sh`: Es legt Datensatz B und C vom Netz des Matchings (`*_ren_korrigiert*`) auf `ren_netz.gpkg` und schreibt die gelieferten Dateien `snapping_converted_bikelanes_ren.fgb` und `aggregated_rvn_final_ren.gpkg`. Schlüssel ist `element_nr`: Beide Ergebnisnetze haben dieselben Zeilen, `element_nr` und Knoten, deshalb brauchen geteilte, gezeichnete und von Hand aufgenommene Kanten keine eigene Regel. Nur Zeilen auf Kanten mit `lage_korrigiert = ja` werden verschoben (anteilig entlang der Kante, Richtung bleibt); ausgeschlossene Kanten haben keinen Wert. Prüfungen, Bericht (`processing/output/rueckmatching_ren.json`, `rueckmatching_ren_ohne_wert.csv`) und Tabelle der Fälle: [docs/network-pipeline.md](../docs/network-pipeline.md#back-mapping-of-b-and-c-rückmatching).

```bash
.venv/bin/python ren-network/map_back_to_original.py              # sonst über processing/execute_processing.sh
.venv/bin/python ren-network/test_map_back_to_original.py         # Test mit kleinen Netzen
```

## Lieferung 2025

Das Gesamtnetz enthält auch das Radvorrangnetz, das 2025 schon bearbeitet und an die infraVelo geliefert wurde. Kartiert wird 2026 nur, was damals nicht geliefert wurde. Dafür vergleicht `merge_networks.py` jede Kante mit der Lieferung (`bearbeitet_2025`); die Kartierungs-Netze filtert Schritt 3.

### Grundsätze

- **Maßgeblich ist die Lieferung**, also Datensatz C (`infravelo-datensatz-c-fortlaufend`, Stand 29.01.2026), nicht das heutige Radvorrangnetz des Geoportals.
- **Was geliefert wurde, entfällt** aus dem Kartierungs-Netz.
- **Was heute im Netz ist, aber nicht geliefert wurde, bleibt**, auch wenn es zum Radvorrangnetz gehört.
- **Was geliefert wurde, aber heute nicht mehr im Netz ist, fällt weg**: Es steht nicht im Gesamtnetz und wird von der neuen Prozessierung nicht mehr erzeugt.
- **Auch die Kanten von 2025 werden neu prozessiert.** Der Abgleich bestimmt nur, wo kartiert wird, nicht was geliefert wird.

### Warum über die Geometrie und nicht über die `element_nr`

Die erste Fassung (2026-10-07) markierte eine Kante als bearbeitet, wenn ihre `element_nr` in der Lieferung stand, und nur ersatzweise über die Geometrie. Das war an drei Stellen falsch:

1. **Die Stadt hat das Radvorrangnetz seit 2025 geändert.** Rund 4 km sind neu, rund 1 km ist entfallen. Beispiel Neukölln: 2025 lief das Netz über die Niemetzstraße, heute über Schudomastraße und Braunschweiger Straße. [Ansehen](https://tilda-geo.de/regionen/infravelo/hinweise?config=1wy5p9w.5ount0.6cgu&v=3&map=16.4/52.4727/13.4523&data=infravelo-ren-netz-kartierung,infravelo-datensatz-c-fortlaufend): Die Schudomastraße ist im Kartierungs-Netz, die Niemetzstraße nur in Datensatz C.
2. **Nummern liegen heute an anderer Stelle.** Bei 25 Kanten steht die `element_nr` in der Lieferung, die Geometrie von damals deckt die heutige Kante aber gar nicht oder nur zum Teil ab. Über die Nummer wären sie als bearbeitet entfallen, obwohl dort nie kartiert wurde. Beispiel [Clauertstraße](https://tilda-geo.de/regionen/infravelo/hinweise?config=1wy5p9w.5ount0.6cgu&v=3&map=16/52.4259/13.2355&data=infravelo-ren-netz-kartierung,infravelo-datensatz-c-fortlaufend) (`34450008_35440016.01`, 4 % Überdeckung).
3. **2025 waren Kanten an virtuellen Knotenpunkten geteilt** (Nummern mit `V…`), die es im heutigen Netz nicht gibt. Eine heutige Kante entspricht dann mehreren Kanten der Lieferung mit anderen Nummern. Beispiel [Kante 11636](https://tilda-geo.de/regionen/infravelo/hinweise?config=1wy5p9w.5ount0.6cgu&v=3&map=15.5/52.4831/13.4594&data=infravelo-ren-netz,infravelo-datensatz-c-fortlaufend) (`50490012_50510009.01`): 97 % geliefert, aber unter drei `V…`-Nummern.

### Regel

Eine Kante gilt als geliefert, soweit sie im 5-m-Puffer um die Kanten der Lieferung liegt.

| `bearbeitet_2025` | Bedingung | Im Kartierungs-Netz | Kanten (2026-10-08) |
|---|---|---|---|
| `ja` | mindestens 90 % geliefert und höchstens 100 m offen | nein | 5.230, 876 km |
| `teilweise` | mindestens 20 % und 30 m geliefert | ja, als ganze Kante | 44, 29 km |
| `nein` | weniger; kurze Überdeckungen sind Berührungen an Kreuzungen | ja | 11.999, 1.967 km |

Die Schwellen stehen als `RESULT_2025_…` oben in `merge_networks.py`.

### Teilweise gelieferte Kanten

**Kanten werden nicht geteilt.** Eine teilweise gelieferte Kante bleibt als Ganzes im Kartierungs-Netz, auch wenn ein Teil davon schon geliefert ist (zusammen rund 15 km). Teilen hieße, die virtuellen Knotenpunkte jetzt schon einzuführen; das soll erst später in der Prozessierung passieren. Bis dahin gilt: lieber eine längere Kante kartieren als einen nicht gelieferten Teil verlieren.

Beispiel [Kante 11601](https://tilda-geo.de/regionen/infravelo/hinweise?config=1wy5p9w.5ount0.6cgu&v=3&map=15/52.4576/13.4616&data=infravelo-ren-netz-kartierung,infravelo-datensatz-c-fortlaufend) (`50470016_51480029.01`, 2.651 m): Im Radverkehrsnetz des Geoportals sind das sechs Abschnitte ohne `elem_nr`, drei im Radvorrangnetz und drei im Ergänzungsnetz. Schritt 4 berechnet für alle dasselbe Knotenpaar, Schritt 5 führt sie zu einer Kante zusammen. Die drei Vorrang-Abschnitte (1.254 m, 47 %) wurden 2025 unter zwei `V…`-Nummern geliefert, die drei Ergänzungs-Abschnitte nicht. Die Kante ist deshalb `teilweise`. Zwei Folgen dieser Zusammenführung sind bekannt und bleiben vorerst so:

- `radverkehrsnetz` nennt den höchsten Rang (hier Radvorrangnetz), obwohl mehr als die Hälfte der Kante Ergänzungsnetz ist. Das betrifft 14 Kanten (rund 20 km).
- Die Kante ist ein MultiLineString aus mehreren Stücken.

### Spalten und Darstellung

- `anteil_2025`: gelieferter Anteil der Kante (0–1).
- `element_nr_2025`: Nummern der Kanten der Lieferung, die mindestens 30 m der Kante abdecken, die längste zuerst, durch Semikolon getrennt.
- `hinweis_2025`: ein erklärender Satz, wenn die Kante vom Normalfall abweicht. Drei Fälle: teilweise geliefert (mit Anteil, Metern und den Nummern von 2025), unter anderer Nummer geliefert (228 Kanten), oder die `element_nr` stand in der Lieferung, lag dort aber an anderer Stelle.

In TILDA zeigen „REN+ Gesamtnetz“ und „Netz“ (Kategorie „Netz: REN+ Kartierung“) Kanten mit Hinweis, die im Kartierungs-Netz bleiben, mit weiß gestrichelter Mittellinie. Der Hinweis steht beim Klick in den Attributen.

`bearbeitet_2025_abweichungen.csv` listet alle Kanten mit Hinweis, außerdem die 20 Kanten des heutigen Radvorrangnetzes ohne Lieferung und die 12 Nummern der Lieferung, die heute keine Kante mehr abdecken.

### Datensätze in TILDA

| Datensatz | Inhalt |
|---|---|
| „Datensatz C - Aggregiert“ | die Lieferung 2025 |
| „Radvorrangnetz 2025 – Maskierung“ | Maske aus denselben Kanten wie Datensatz C |
| „Radverkehrsnetz Vorrangnetz“ | heutiger Stand des Geoportals; weicht deshalb stellenweise von Lieferung und Maske ab |
| „REN+ Gesamtnetz“ mit Maskierung | alle Kanten aus allen Netzquellen |
| „Netz“ mit „Maskierung“ | das Kartierungs-Netz |

## Maskierung

`create_mask.py` erzeugt je eine Maskierung für das Gesamtnetz und das Kartierungs-Netz: die Fläche Berlins und ihrer Zusatzflächen (`data/Berlin Bezirke Zusatzflächen.gpkg`, 10 km um Berlin) ohne einen 25-m-Puffer um das Netz, auf 7 m vereinfacht. Die Zusatzflächen gehören dazu, weil Kanten über die Stadtgrenze hinaus laufen (Gebiet Umland der Zuteilung). Sie entspricht der Maskierung des Radvorrangnetzes von 2025 in `tilda-static-data` (`region-infravelo/radverkehrsnetz-vorrangnetz-mask`). Diese entstand 2025 in QGIS und wird seit 2026-10-08 nach demselben Rezept aus Datensatz C erzeugt.

```bash
python ren-network/create_mask.py
```

Ausgabe: `ren-network/output/ren_netz_maske.geojson` und `ren_netz_kartierung_maske.geojson` (WGS84, je ein MultiPolygon). Läuft nur von Hand, auf Anweisung: einzeln oder mit den anderen Ausgaben für TILDA und die Mapper über `./build_mapper_outputs.sh` (nie über `./1_build_ren_netz.sh`).

## Prüfliste doppelter Kanten

`audit_double_edges.py` sucht Kanten, die denselben Weg doppelt abbilden. Es entfernt nichts; was nach der Prüfung wegfallen soll, wird in der App Netzanpassungen ausgeschlossen (Korrektur „Kante ausschließen“).

```bash
python ren-network/audit_double_edges.py
```

| `typ` | Bedeutung |
|---|---|
| `ueberlappend` | Zwei Kanten liegen aufeinander: mindestens 50 % der einen im Abstand von 3 m zur anderen |
| `parallel_zum_radverkehrsnetz` | Eine Kante ohne Radverkehrsnetz verläuft zu mindestens 80 % im Abstand von 20 m neben Kanten des Radverkehrsnetzes |

Ausgabe in `ren-network/output/`: `doppelte_kanten.csv` (eine Zeile je Fund mit Kandidat, Partnerkanten, Anteil, `gleiches_knotenpaar`) und `doppelte_kanten.geojson` (Kandidaten und Partner mit Fundnummer `nr` und `rolle`).

## Attribute

Nummern nach Anhang "Attribut mit Ausprägungen".

| Nr. | Attribut | Spalte | Stand |
|---|---|---|---|
| 1 | lfd. Nr. | `lfd_nr` | ✓ |
| 2 | Element-Nummer | `element_nr` | ✓ |
| 3 | von Netzknoten | `von_knoten` | ✓ |
| 4 | bis Netzknoten | `bis_knoten` | ✓ |
| 5 | Länge | `laenge_m` | ✓ |
| 6 | Richtung | – | offen |
| 7 | Bezirksnummer | `bezirksnummer` | ✓ (Hinweis in `bezirksnummer_hinweis`) |
| 8 | Straßenname | `strassenname` | ✓ |
| 9 | Radverkehrsnetz | `radverkehrsnetz` | ✓ |
| 10 | Routen Fernradweg | `routen_fernradweg` | leer |
| 11 | Hauptverkehrsstraße | `hauptverkehrsstrasse` | ✓ |
| 12–24 | Radverkehrsführung, Oberfläche, Protektion, Zustand, Kommentar | – | nach Matching |

Zusätzlich: `strassenklasse` (Straßenstufe 0–V aus Hauptstraßennetz bzw. Detailnetz), `netz_quellen` (beteiligte Quellen), `netz_quellen_teilweise` (Quellen, die nur einen Teil der Kante abdecken; `radverkehrsnetz` gilt dann nicht für die ganze Kante), `in_detailnetz` (ja/nein), `bearbeitet_2025` (ja/teilweise/nein), `anteil_2025`, `element_nr_2025`, `hinweis_2025` (siehe [Lieferung 2025](#lieferung-2025)), `element_nr_berechnet` (ja/nein).
