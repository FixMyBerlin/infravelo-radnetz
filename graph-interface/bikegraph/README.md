# Radnetz-Graph (Eingang der Induktion)

Baut aus den TILDA-Tabellen den Radnetz-Graphen mit Radstreifen je Straßenkante und Seite. Er ist der Eingang des
Leiternetzes der Induktion (`processing/induction-matching`, Schritt `graph`). Attribute kommen aus den TILDA-Tabellen,
aus dem OSM-Auszug nur die Topologie und die Wege, die TILDA nicht führt. Ein eigenes Matching auf das RVN gibt es hier
nicht (Datensatz B und C kommen vom HMM/Viterbi in `processing/`). Alle Schritte laufen in derselben PostGIS-Datenbank
wie tilda-geo; die Tabellen liegen im Schema `bikegraph`.

## Eingänge

| Quelle | Woher | Wofür |
|---|---|---|
| `public.routing` | tilda-geo (`routing_infra`), mit `tunnel`, `dual_carriageway`, `roundabout`, `_oneway_flip` | welche Stücke Straßen, Wege, Radwege sind; Richtungen; Straßennetz |
| `public.bikelanes`, `public.roads`, `public."roadsPathClasses"` | tilda-geo | Attribute je Kandidat (übersetzt wie `translate_tilda_attributes` in `processing/scripts/prepare_tilda_routing.py`) |
| OSM-Auszug (`PBF`) | derselbe Auszug wie in tilda-geo | Knotenlisten (welche Wege sich berühren) und die Wege, die TILDA nicht führt (Gehwege, Zufahrten, Treppen …); deren Klasse noch aus OSM-Tags (`highway`, `access`, `bicycle` …) |

Straßen kommen nur aus `public.routing`; die OSM-Topologie verbindet die Stücke.

## Ablauf

```sh
export MATCHING_PG="host=… port=… dbname=… user=…" PGPASSWORD=…
./graph-interface/bikegraph/graph.sh                    # Eingang und Topologie
./processing/induction-matching/induktion.sh graph      # Leiternetz der Induktion
```

1. **`graph.sh`** (rund 1,5 min)
   - `sql/04_input.sql`, `sql/05_input.sql`: je TILDA-Objekt eine Zeile mit übersetzten Attributen →
     `bikegraph.input_edges`. `sql/04` ist ein SQL-Port der Python-Übersetzung (auf allen Objekten gleich); Regeländerungen
     müssen in beiden Fassungen erfolgen.
   - `osm_nodes.py`, `sql/20_topology.sql`: jeder OSM-Weg an gemeinsamen Knoten in Kanten geteilt (`bikegraph.edges`),
     Netz je Kante (R/D Fahrbahn, S Radweg und Weg, C Verbindung), Richtungen aus `public.routing`, Radstreifen je
     Elternweg und Seite (`bikegraph.side_objects`).

## Geometrischer Vergleich (`diff_geo.sh`)

Zwischen RVN-Ständen (Lieferung 2025, alte Pipeline, heutiger Lauf) sind Kanten umbenannt (virtuelle Knoten) oder anders
geteilt; ein Vergleich je `element_nr` und `ri` greift dann nicht. `diff_geo.sh` vergleicht deshalb geometrisch, für
Datensatz B und C:

```sh
LABEL_A=lieferung2025 LABEL_B=neu ./graph-interface/bikegraph/diff_geo.sh \
  ../tilda-static-data/geojson/region-infravelo/infravelo-datensatz-c-fortlaufend/aggregated_rvn_final.geojson.gz \
  processing/output/mm-datensatz-c/post/aggregated.gpkg c_lieferung2025_neu processing/output/diff
```

- Beide Datensätze in Stücke von 5 m mit Fahrtrichtung (`ri` 0 in Digitalisierungsrichtung, 1 umgekehrt); Gegenstück ist
  das nächste Stück der anderen Seite bis 2 m mit höchstens 45° Richtungsabweichung (`SAMPLE_M`, `TOL_M`, `MAX_WINKEL`).
- Verglichen: `fuehr`, `pflicht`, `breite` (als Zahl), `ofm`, `farbe`, `protek`, `trennstreifen`, `nutz_beschr`.
- Eine andere Breite gilt nicht als Änderung, wenn beide Seiten „Mischverkehr mit motorisiertem Verkehr“ sind: 2026 ist
  dort die Fahrbahnbreite neu eingetragen (gegen die Lieferung 2025 sonst gut 400 km „Breite: leer → Zahl“).
  `BREITE_MISCH=1` vergleicht die Breite auch dort.
- Ausgang: `<name>.geojson` (WGS84, Farben nach simplestyle: orange „Attribute anders“, rot „nur in A“, blau „nur in B“),
  `<name>.gpkg`, `<name>_zusammenfassung.csv`, `<name>_unterschiede.csv`; Tabellen `diff.<name>_*`. Je Abschnitt
  `unterschied` als Text (A → B) und alle Attribute beider Seiten (`*_<LABEL_B>` = `identisch`, wenn gleich).
- Zusätzlich `<name>_tilda.geojson` für TILDA: ohne die simplestyle-Felder (`stroke`, `fill`, …), je Abschnitt nur die
  Attribute, die sich unterscheiden (bei „nur in …“ nur die Werte der vorhandenen Seite); `sql/81_diff_geo_tilda.sql`.
- Die `id` folgt einer festen Sortierung und ist bei gleichen Eingaben in jedem Lauf gleich.
- Abschnitte unter `MIN_M` Metern (Standard 50) fallen weg; sie sind meist Versatz an Knoten oder Teilungen.
- `sql/80_diff_geo.sql`.

## Martin

Die Karte des Matchings liegt in `processing/induction-matching/martin/`.
