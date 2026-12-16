# Radnetz-Graph (Eingang der Induktion)

Baut aus dem TILDA-Routing-Export den Radnetz-Graphen mit Radwegen und Radstreifen je Straßenkante. Er ist der Eingang
des Leiternetzes der Induktion (`processing/induction-matching`, Schritt `graph`). Radwege werden dafür auf die Straßen
gefaltet, nur um zu wissen, welcher Radweg zu welcher Straße gehört; ein eigenes Matching auf das RVN gibt es hier nicht
mehr (Datensatz B und C kommen vom HMM/Viterbi in `processing/`). Alle Schritte laufen in derselben PostGIS-Datenbank wie
tilda-geo; die Tabellen liegen in den Schemas `bikegraph` und `radweg_faltung`.

## Eingänge

| Quelle | Woher | Wofür |
|---|---|---|
| `public.routing` | tilda-geo (`routing_infra`), mit `tunnel`, `dual_carriageway`, `roundabout`, `_oneway_flip` | welche Stücke Straßen, Wege, Radwege sind; Richtungen; Straßennetz |
| `public.bikelanes`, `public.roads`, `public."roadsPathClasses"` | tilda-geo | Attribute je Kandidat (übersetzt wie `translate_tilda_attributes` in `processing/scripts/prepare_tilda_routing.py`) |
| OSM-Auszug (`PBF`) | Geofabrik, Datenstand wie tilda-geo | nur die Knotenlisten: welche Wege sich berühren |
| `matching.reference_edges` | `../load.sh` (REN+ aus `processing/`; bis 2026-12 das Radvorrangnetz 2025) | Referenznetz |

Straßen kommen nur aus `public.routing`; die OSM-Topologie verbindet nur die Stücke.

## Ablauf

```sh
export MATCHING_PG="host=… port=… dbname=… user=…" PGPASSWORD=…
(cd processing/map-matching && cargo build --release)
./graph-interface/load.sh                               # matching.reference_edges (einmal je REN+-Stand)
./graph-interface/bikegraph/graph.sh                    # Eingang und Topologie
./graph-interface/bikegraph/radweg_faltung.sh           # Radwege auf Straßen falten
./processing/induction-matching/induktion.sh eingang    # bikegraph.dc_input (sql/104)
```

1. **`graph.sh`** (rund 1,5 min)
   - `sql/04_input.sql`, `sql/05_input.sql`: je TILDA-Objekt eine Zeile mit übersetzten Attributen →
     `bikegraph.input_edges`. `sql/04` ist ein SQL-Port der Python-Übersetzung (auf allen Objekten gleich); Regeländerungen
     müssen in beiden Fassungen erfolgen.
   - `osm_nodes.py`, `sql/20_topology.sql`: jeder OSM-Weg an gemeinsamen Knoten in Kanten geteilt (`bikegraph.edges`),
     Netz je Kante (R/D Fahrbahn, S Radweg und Weg, C Verbindung), Richtungen aus `public.routing`, Radstreifen je
     Elternweg und Seite (`bikegraph.side_objects`).
2. **`radweg_faltung.sh`** (rund 40 s)
   - `sql/100_radweg_eingang.sql`: Straßennetz `bl_strassen1` = alle Fahrbahnkanten mit routing-Zeile, ohne Tunnel;
     Radwege `bl_input` (separate Radwege und Radstreifen).
   - Separate Radwege mit TILDA-Kategorie `*_isolated` (TILDA: nicht neben einer Straße) werden nicht gefaltet: sie
     fehlen im Eingang der Durchgänge (`bl_input1`) und gehen ungefaltet in den RVN-Schritt (`ISOLIERT_FALTEN=true`
     faltet sie wie früher mit).
   - Matcher Durchgang 1 (Richtung beachtet), Durchgang 2b (Zweirichtungs-Radwege auf Straßen in beiden Richtungen) und
     2e (Einrichtungs-Radwege auf Straßen mit umgedrehten Einbahnen) für Radwege unter 50 % gefaltet.
   - `sql/101_radweg_ergebnis.sql`: `bikegraph.bl_faltung` (welcher Radweg auf welchem Stück welcher Straßenkante) und
     die Martin-Tabellen im Schema `radweg_faltung`.
3. **`sql/104_datensatz_c_eingang.sql`** (`induktion.sh eingang`): `bikegraph.dc_input` mit zwei trace_groups:
   `strassen` (Kanten von `bl_strassen1`) und `wege` (routing-Wege, ungefaltete Radwege, ungefaltete Reste ab
   `REST_MIN_M`). Das Leiternetz der Induktion liest daraus die Form der Wege.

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

Die Faltung schreibt Martin-Tabellen ins Schema `radweg_faltung` (`sql/101`). Die Karte des Matchings liegt in
`processing/induction-matching/martin/`.
