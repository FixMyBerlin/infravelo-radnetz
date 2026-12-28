# Network pipeline: from the raw network to the customer network and the working network

As of 2026-12-01. Two repos take part: this repo `infravelo-radnetz` (Python, all network files) and [`infravelo-apps`](https://github.com/FixMyBerlin/infravelo-apps) with the **Netzanpassungen app** (`netzanpassungen/` there, all handwork, stored in the app's KV database) and the **Knotenpunkt app** (`knotenpunkte/` there, the ratings of the nodes, stored in its own KV project; see [Knotenpunkte and the Knotenpunkt app](#knotenpunkte-and-the-knotenpunkt-app)). The apps are described in their READMEs ([Netzanpassungen](https://github.com/FixMyBerlin/infravelo-apps/blob/main/netzanpassungen/README.md), [Knotenpunkte](https://github.com/FixMyBerlin/infravelo-apps/blob/main/knotenpunkte/README.md)). The tags with the state of 2025 and the state before this pipeline are in the [README](../README.md#archiv-pipeline-2025-radvorrangnetz).

**Language rule for both repos:** code, comments, file names, commit messages and our documents are in English. The app UI and the customer's data fields (`element_nr`, `verkehrsrichtung`, `routen_fernradweg`, `fahrbahn_typ`, …) stay German.

## Principle

- **All handwork happens in the Netzanpassungen app** and lives only in its KV database: Radfernweg gaps, new edges, position corrections, direction, carriageway, exclusion, and **every virtual node**. The app gives the numbers of new virtual nodes itself.
- **The app never receives anything from the end of the pipeline.** Its input holds only raw data and what is computed automatically, so it can be regenerated and uploaded at any time without duplicates.
- **Step 3 reads the app's entries directly from the KV database** (read-only). There is no manual export; the export „Alle Einträge“ stays as a fallback (`--export`).
- **After a one-time takeover only the data from the app count.** The old override lists of edges and the 53 virtual nodes of 2025 are entries of the app; the files they came from are an archive that nothing reads (`netzanpassungen/one_time_import/`).
- The result of the app is written only to `output/`, never to `data/`.

## Overview

```mermaid
flowchart TD
  IN["<b>Input data</b> (data/)<br/>Detailnetz, cycle network sources, Radfernwege"]
  S1["<b>Step 1</b> merge the network<br/><i>one edge where source networks overlap;<br/>split at the 2025 nodes (from the app) and at node proposals</i>"]
  S2["<b>Step 2</b> assign Radfernwege automatically"]
  REG["Check regression spots<br/><i>stops the build on a failure</i>"]
  AE["Write the app input"]
  APP["<b>Netzanpassungen app</b><br/>all handwork, incl. every new virtual node<br/><i>KV database</i>"]
  S3["<b>Step 3</b> apply the app result<br/><i>reads the KV database itself</i>"]
  NET["<b>REN+ network and virtual nodes</b><br/>column <i>aenderung</i> on every changed edge"]
  CHK["Check parallel edges<br/><i>warning only, parallele_kanten.csv</i>"]
  KN["Build the node list"]
  GATE["Compare with the released state<br/><i>release to S3 after a question</i>"]
  OUT["Customer and matching<br/><i>see Outputs</i>"]
  MM["Matching (Rust)"]
  MAP["<b>build_mapper_outputs.sh</b><br/>mask, Zuteilung, Kartierung tracks<br/><i>only by hand, on request</i>"]
  UP["Upload to tilda-static-data and TILDA<br/><i>own scripts, only by hand</i>"]
  IN --> S1 --> REG --> S2 --> AE --> APP
  S1 -. "node proposals" .-> AE
  APP == "automatic, no export" ==> S3
  S2 --> S3
  S3 --> NET --> OUT
  NET --> CHK
  NET --> KN --> GATE
  NET --> MM --> OUT
  NET -. "by hand" .-> MAP -. "by hand" .-> UP
  subgraph RP["./1_build_ren_netz.sh"]
    S1
    REG
    S2
    AE
    S3
    CHK
    KN
    GATE
  end
```

Steps 1 to 3 run with one command: `./1_build_ren_netz.sh` (options `--gebiet`, `--export`, `--trotz-offener-punkte`, `--ohne-freigabe`; see the comment at its top). It never builds the outputs for TILDA and the Mapper (mask, Zuteilung of areas and edges, Kartierung tracks): they run only by hand, on request, with `./build_mapper_outputs.sh` on the corrected network of step 3. The processing of the TILDA data (`processing/2_process_tilda.sh`) matches on the corrected network and maps datasets B and C back onto `ren_netz.gpkg` (see Outputs). Neither script writes to tilda-static-data or uploads to TILDA; that is a third step by hand (`bearbeitungsstand/4_publish_bearbeitungsstand.sh`, `processing/3_publish_ergebnisse_tilda.sh`).

## Virtual nodes

```mermaid
flowchart TD
  subgraph APP["Netzanpassungen app"]
    A1["<b>1. Draw a new edge</b><br/>end on an edge or a free end"]
    A2["<b>2. Close a gap in the network</b><br/>open end snapped onto an edge"]
    A3["<b>3. Split an edge on request</b><br/>e.g. only the new bridge is its own edge"]
    A4["<b>Accept a node proposal</b><br/>from step 1 or a Radfernweg crossing"]
    NR["<b>The new node gets its number at once</b><br/>e.g. 0054, from a counter in the KV database"]
    A5["Move or delete<br/><i>the number stays; a deleted number is never given again</i>"]
    A1 --> NR
    A2 --> NR
    A3 --> NR
    A4 --> NR
    NR --> A5
  end
  REG["the 53 nodes of 2025 (0001–0053)<br/><i>entries of the app since the one-time takeover</i>"]
  S3["<b>Step 3</b> writes every virtual node into one file"]
  VKF["netzanpassungen/output/virtuelle_knoten.gpkg<br/><i>read-only for everybody else</i>"]
  USE["processing/, knotenpunkte/, customer"]
  REG --> S3
  APP --> S3 --> VKF --> USE
```

A virtual node is a node the Detailnetz does not have. Every one has a four-digit number that never changes (rules: [`data/VIRTUELLE-KNOTENPUNKTE.md`](../data/VIRTUELLE-KNOTENPUNKTE.md)).

- **The 53 nodes of 2025** (`0001`–`0053`) are entries of the app (`herkunft: rvn_2025`, entry ids `rvn2025-0001` …). Their id in the 2025 delivery is in `id_rvn_2025` (e.g. `V1112`); the app finds old references through it. Steps 1 and 3 read them from the KV database (`read_registry()`) and stop if not all 53 are there.
- **Every new node is set in the app**, in one of these cases: (1) a new edge ends on an existing edge or ends freely; (2) an open end of the network is snapped onto an edge (an end snapped onto a node needs no new node); (3) an edge is split on request, e.g. where only a new bridge is to be its own edge; (4) a node proposal is accepted. The app takes the number from a counter in its KV database (`zaehler:virtuelle-knoten`).
- **Node proposals:** where REN+ edges meet without a node, step 1 writes a proposal with an id `P<x>-<y>` (EPSG:25833 metres): 286 on all of Berlin (112 on the interior of another edge, 162 where edge ends meet, 12 open ends). They show in the app's queue „Knotenvorschläge Netz“; accepting one gives it a number. Until then the edges end at the `P…` id and step 3 lists them in `korrekturen_konflikte.csv`.
- **Moving and deleting** also happen in the app, for the 53 of 2025 too. A deleted node stays in the KV database, its number stays taken.
- **Step 3** writes `netzanpassungen/output/virtuelle_knoten.gpkg` (every node of the app, the 53 of 2025 included, active and deleted). Everything else reads virtual nodes from there (`read_active()` in `data/virtuelle_knotenpunkte.py`). Nobody edits a node file by hand.

Every virtual node that is an end of a REN+ edge is a Knotenpunkt and is rated like any other node not rated in 2025 (`knotenpunkte/README.md`).

## Outputs

```mermaid
flowchart TD
  S3["<b>Step 3</b> apply the app result<br/><i>one table, two geometries: same rows, element_nr, nodes</i>"]
  ORIG["<b>ren_netz.gpkg</b> (+ Kartierung)<br/>original position; <i>aenderung</i> says what we changed"]
  KORR["<b>ren_netz_korrigiert.gpkg</b> (+ Kartierung)<br/>+ position corrections, closer to OSM"]
  S3 --> ORIG
  S3 --> KORR
  subgraph PR["processing/execute_processing.sh (2_process_tilda.sh)"]
    P1["prepare_ren_netz.py<br/><i>without excluded edges, G edges turned</i>"]
    P2["Steps 1–4: matching, Schutzstreifen, aggregation<br/>B and C on the corrected lines<br/><i>*_ren_korrigiert</i>"]
    P5["<b>Step 5: back-mapping</b><br/>ren-network/map_back_to_original.py<br/><i>key element_nr; only edges with lage_korrigiert move;<br/>checks: rows, on own edge, coverage, edges without value</i>"]
    P6["<b>Step 5: Grünanlagen flag</b><br/>scripts/flag_gruenanlagen.py<br/><i>in_gruenanlage = NAME (ID) (WIDMUNG) on B and C;<br/>flag only, no check, fuehr unchanged</i>"]
    P1 --> P2 --> P5 --> P6
  end
  KORR --> P1
  ORIG --> P5
  GA["<b>gruenanlagen/build_gruenanlagen.py</b><br/>Grünanlagenbestand (Geoportal Berlin)<br/><i>areas the REN+ touches; by hand</i>"]
  ORIG --> GA -.-> P6
  BC["<b>Datensatz B and C</b> on ren_netz.gpkg<br/>snapping_converted_bikelanes_ren, aggregated_rvn_final_ren<br/>+ RVN-Teilnetz, GeoJSON"]
  REP["rueckmatching_ren.json<br/>rueckmatching_ren_ohne_wert.csv"]
  P6 --> BC
  P5 --> REP
  subgraph KU["For the customer"]
    K1["ren_netz.gpkg"]
    K2["Knotenpunkte with ratings<br/><i>knotenpunkte_abgabe, see Knotenpunkte and the Knotenpunkt app</i>"]
    K3["Datensatz B and C"]
  end
  ORIG --> K1
  ORIG --> K2
  BC --> K3
  BC -. "by hand: 3_publish_ergebnisse_tilda.sh" .-> TB["TILDA: Ergebnisse REN+ 2026"]
  subgraph TI["For the Mapper: ./build_mapper_outputs.sh, only by hand"]
    T2["mask (create_mask.py)"]
    T3["zuteilung_gebiete.geojson, zuteilung_netz.geojson"]
    T5["kartierung_tracks_pruefliste.geojson"]
  end
  KORR --> T2
  KORR --> T3
  KORR --> T5
  KORR --> T1["ren_netz_kartierung_korrigiert.geojson<br/><i>TILDA dataset infravelo-ren-netz-kartierung (symlink in tilda-static-data)</i>"]
```

- **`ren_netz.gpkg` (customer):** the raw network split at all virtual nodes, plus Radfernwege (assigned automatically and by hand), drawn edges, direction, carriageway, excluded edges, in **original position**. Every change is described in the text column `aenderung` (German, one sentence per change, joined with „; “) and marked in its own columns (`quelle`, `verkehrsrichtung_korrigiert`, `radverkehrsnetz_korrigiert`, `ausgeschlossen`, `element_nr_eingabe`, `eintrag_ids`, …). There are no separate documentation files.
- **`ren_netz_korrigiert.gpkg` (working):** the same rows plus the position corrections (`lage_korrigiert = ja`). Matching and everything for the Mapper use it.
- Both also come as the filtered mapping version (`…_kartierung…`, `.gpkg` and `.geojson`).
- **Datensatz B and C** are computed on the corrected network and then mapped back onto `ren_netz.gpkg` (below). What is delivered and published (`snapping_converted_bikelanes_ren.*`, `aggregated_rvn_final_ren.*`, the RVN-Teilnetz and the GeoJSON) is on the original geometry; the versions on the corrected lines stay next to them as `*_ren_korrigiert*`.
- **For the Mapper** (mask, Zuteilung, Kartierung tracks): only `./build_mapper_outputs.sh` builds them, by hand and on request, from `ren_netz_korrigiert.gpkg` / `ren_netz_kartierung_korrigiert.gpkg`. Uploading them to tilda-static-data and TILDA is another step by hand.
- **Befahrungsbedarf:** step 8 of `processing/2_process_tilda.sh`, after dataset B: only ways that B uses on the mapping network get a need for photos, measured against the Mapillary photo state from S3. The TILDA review list „Foto-Befahrung“ keeps its entries; `befahrungsbedarf/build.py` compares all ways with need against the list and writes the lines it lacks to `strecken_fehlen_in_foto_befahrung.geojson` for upload (befahrungsbedarf/README.md, „Abgleich mit der Prüfliste“). The TILDA dataset `infravelo-ren-netz-kartierung` is a symlink in tilda-static-data; it has to point to `ren_netz_kartierung_korrigiert.geojson`.
- **Grünanlagen flag:** after the back-mapping, step 5 writes into `in_gruenanlage` of every row of B and C that runs at least half through a public green space its name, key and dedication status (Grünanlagenbestand of the Geoportal Berlin, built by hand with `gruenanlagen/build_gruenanlagen.py`, see [gruenanlagen/README.md](../gruenanlagen/README.md)). The RVN-Teilnetz carries the column. It is a flag only: no check, no change to `fuehr`.
- **Knotenpunkte** are built on `ren_netz.gpkg` (customer position) and rated in the Knotenpunkt app (next section). The processing reads them for the Kreuzungswege of Datensatz B.

### Knotenpunkte and the Knotenpunkt app

The Knotenpunkt app keeps **only the ratings** in its KV database (project `knotenpunkte`, area `berlin`, plus `berlin-rvn-check` for the second check of Radvorrangnetz nodes, `knotenpunkte/build_rvn_check.py`): one entry per rated node, key `<area>:<node id>`, with `KP_Nichtbetrachten`, the markings, LSA and so on, but no position and no other node attribute. The **node list** comes from the pipeline: `knotenpunkte/build_knotenpunkte.py` builds every node of the REN+ with position, district, network attributes and the values of 2025 (`knotenpunkte_gesamt.gpkg`), and writes the nodes still to be rated (`knotenpunkte_bewerten.geojson`, without the nodes of 2025). That file and the ML suggestions are imported into the app by hand in every browser that rates and stay there locally (IndexedDB); they never reach the KV database. So the complete list with ratings exists only after the merge: `knotenpunkte/merge_bewertungen.py` reads the ratings from the KV database (`knotenpunkte/kv_ratings.py`, read-only, no export) and lays the complete ones onto the node list (`knotenpunkte_abgabe.gpkg`); for a node complete in both areas the rating of `berlin-rvn-check` wins.

```mermaid
flowchart TD
  NET["ren_netz.gpkg + virtuelle_knoten.gpkg<br/><i>step 3</i>"]
  B["<b>build_knotenpunkte.py</b><br/>every node of the REN+, values of 2025"]
  G["knotenpunkte_gesamt.gpkg"]
  BW["knotenpunkte_bewerten.geojson<br/><i>nodes not rated in 2025</i>"]
  ML["infravelo-ml-knotenpunkte<br/>suggestions"]
  APP["<b>Knotenpunkt app</b><br/>nodes and suggestions only local in the browser"]
  KV["<b>KV database</b> project knotenpunkte<br/>only the ratings, one entry per node"]
  M["<b>merge_bewertungen.py</b><br/><i>reads the KV database itself, no export</i>"]
  A["<b>knotenpunkte_abgabe.gpkg</b><br/>node list + ratings"]
  P["processing: Kreuzungswege in Datensatz B<br/><i>step 4 of 2_process_tilda.sh asks when ratings changed</i>"]
  T["tilda-static-data: Knotenpunkte<br/><i>3_publish_ergebnisse_tilda.sh, by hand</i>"]
  NET --> B --> G
  B --> BW -. "import by hand, per browser" .-> APP
  BW --> ML -. "upload by hand" .-> APP
  APP == "every save" ==> KV
  G --> M
  KV == "automatic, no export" ==> M
  M --> A --> P
  A --> T
```

Step 4 of `processing/2_process_tilda.sh` first asks the KV database whether a rating changed since the last merge (`merge_bewertungen.py --pruefen`: one request with `updated_since`; the state of the last merge is in `knotenpunkte_abgabe_kv.json`). If nothing changed the step is skipped; if ratings changed the script asks in the terminal whether to take them over; without `knotenpunkte_abgabe.gpkg` or with a newer node list it merges without asking. The node list reaches the app only as a file imported by hand, so a changed REN+ needs a new import in every browser. So that nobody misses it, `build_knotenpunkte.py` writes a hash of the nodes into the file, and the release writes it into the checked-in `knotenpunkte/knotenpunkte_bewerten_stand.json`; the app reads that file from GitHub (`main`) and shows „Neue Knotendaten“ until the browser has imported a file with the same hash. The hint appears only after the state file is pushed.

### Back-mapping of B and C (Rückmatching)

Step 5 of `processing/execute_processing.sh` runs `ren-network/map_back_to_original.py`. It needs no geometry guessing, because step 3 writes both networks from one table: `ren_netz.gpkg` and `ren_netz_korrigiert.gpkg` have the same rows with the same `element_nr`, `von_knoten` and `bis_knoten`. So the key is `element_nr`:

| Case | In the matching network | Back-mapping |
| --- | --- | --- |
| unchanged edge | same line as `ren_netz.gpkg` | geometry and values stay as they are |
| position correction (`lage_korrigiert = ja`) | corrected line | each row of B and C is projected onto its corrected line; the stretch there, as a share of the line, is laid on the original line in the same share; direction (`ri`, run of the line) stays; `Länge`, `tilda_link`, `tilda_link_mapillary` are computed anew |
| edge split at a virtual node, accepted node proposal | the pieces, under their own `element_nr` | like any other edge (the pieces are rows of both networks) |
| drawn edge, Detailnetz edge taken in by hand | own row | like any other edge |
| excluded edge (`ausgeschlossen = ja`) | missing | no value in B and C; listed with this reason |
| G edge (turned for the matching) | turned line | found in either direction; the rows keep their direction of travel |

Which line a row lies on comes from the matching network itself (`processing/output/ren/ren_netz_details_combined.fgb`), so a run with `--quelle original` passes through unchanged and a matching network older than step 3 stops the step.

Checks (the step stops and writes no B or C if one fails): the same rows before and after (B by `sfid`, C by `element_nr` and `ri`, no duplicates); every row lies on its own edge of `ren_netz.gpkg` (no vertex more than 1 cm off); per edge and direction B covers the original edge in the same share as the corrected one and the moved pieces do not overlap, C keeps its share as well; every edge of `ren_netz.gpkg` without a value in C is listed with its reason in `processing/output/rueckmatching_ren_ohne_wert.csv`, and an edge of the matching network without a value is an error. Counts go to `processing/output/rueckmatching_ren.json`. Test with small fixtures: `ren-network/test_map_back_to_original.py`.

## The steps

**Step 1: merge the network** (`ren-network/merge_networks.py`). Radverkehrsnetz, Radschnellverbindungen and Hauptstraßennetz become one raw network; `element_nr` through the node pairs of the Detailnetz. The REN+ edges are split at the active ones of the 53 nodes of 2025 (read from the app's KV database) and at the node proposals, and every edge gets a unique `element_nr` from its end nodes (`<von>_<bis>.<nn>`; split pieces keep the old number in `ursprung_element_nr`). Where source networks cover the same street, step 1 makes one edge of them on every run, with all their sources in `netz_quellen`: lines between the same two nodes, and a line that runs over several edges of another source network (e.g. one Radverkehrsnetz line over two Hauptstraßennetz edges), which is split at their nodes first ([rules](../ren-network/README.md#ablauf)). The REN+ maps the Radverkehrsnetz of the customer exactly: an edge with the Radverkehrsnetz is cut where the class of the WFS lines on it changes (the cut becomes a node proposal), and class and Radschnellverbindung of every edge come from the lines on it (`ren-network/source_cover.py`); `ren-network/output/radverkehrsnetz_abgleich.csv` lists what still does not fit. After step 3, `netzanpassungen/check_parallel_edges.py` warns about edges that still lie on each other; the queue „Parallele Kanten“ of the app lists them for a decision by hand. A decision „Zusammenlegen“ of two REN+ edges there is applied by step 1 on every run. Result `ren_netz_roh.gpkg` and `ren-network/output/virtuelle_knoten_vorschlaege.gpkg`.

**Step 2: assign Radfernwege automatically** (`netzanpassungen/match_cycle_routes.py`). Every Radfernweg is laid onto REN+ and the Detailnetz (rule below). Clearly matching REN+ edges get `routen_fernradweg`; clearly matching Detailnetz edges not in REN+ yet are taken in (`grund_aufnahme = radfernweg`). What is left becomes a **gap** with a fixed id.

**Write the app input** (`netzanpassungen/write_app_input.py`). `netzanpassungen_<gebiet>.json` with the Detailnetz, `ren_netz_auto.gpkg` as REN+, the Radfernwege, their sections, and as `knoten` the Detailnetz nodes and the proposals of step 1 (`vorschlag = true`); no virtual nodes otherwise, the app has the 53 of 2025 as entries. The app imports the released copy (see Release), also repeatedly.

**Step 3: apply the app result** (`netzanpassungen/apply_app_result.py`). Reads the app's entries of the area from the KV database (`netzanpassungen/kv_entries.py`), or with `--export` a file „Alle Einträge“. Applies new edges, virtual nodes (they split their host edge), accepted proposals (their `P…` id becomes the number), gap assignments, corrections, direction, network class, carriageway and exclusion, and writes `ren_netz.gpkg`, `ren_netz_korrigiert.gpkg`, their Kartierung, `netzanpassungen/output/virtuelle_knoten.gpkg`, `touristische_kanten.gpkg` and `korrekturen_konflikte.csv`. A virtual node without a number (an app entry that has not been numbered yet) is a conflict and splits nothing. Section assignments may name a part of an edge, `<edge key>@<von>-<bis>` (whole metres from the start of the edge): `detailnetz:<ref>@a-b` takes in only that piece of the Detailnetz line as a new row (its `element_nr` built from the nodes at its ends, never giving the route to REN+ rows with the same number), `ren:<ref>@a-b` and `neu:<id>@a-b` give the route to the parts inside a-b after the split at the virtual nodes and at the T-junctions (a REN+ edge that ends within 1.5 m of the interior of another REN+ edge, more than 2 m from its ends, splits that edge at its existing node, as the app cuts it into parts); for the relaying a part names its whole edge, so an automatic route of that edge stays.

Where a person moved a Detailnetz node with its edges or laid an edge end onto where the others meet (Lage bearbeiten), the edges meet at that place; step 3 lists that as a note (`knoten_von_hand`), not as a conflict. The network is not checked for bridges and tunnels as a whole; where a person separates the edges of a node in the app („Kanten trennen“), the lower ones get a virtual node of the app at the same place (`herkunft: trennung`). Details: `netzanpassungen/README.md`.

**Regression spots of step 1** (`ren-network/check_regression_spots.py`, right after step 1). `ren-network/regression_spots.json` lists the places where a change of step 1 broke hand work before, with what must hold there: the line on which a person corrected an edge must still fit (Zehlendorf node 0396 / P382051-5813293, `43540012_43540019.02`, `29430006_28430050.01`, Zeppelinpark, the dead ends connected by hand), Alt-Buch has no hook, the end of `58550029_58550028.01` lies on the merged edge in Hellersdorf, and step 1 makes at most 3 kinks that no source has. A failure stops `1_build_ren_netz.sh`. After a person changed one of these corrections on purpose: `check_regression_spots.py --aktualisieren` takes their lines from the KV database. A new trouble spot belongs in the file.

**Release** (`netzanpassungen/compare_app_input.py --freigeben`, last step of `1_build_ren_netz.sh`). Everybody who builds shares one released state per area, in the S3 bucket under `generiert/<gebiet>/` (`netzanpassungen/shared_release.py`): the input file of the Netzanpassungen app, the node file of the Knotenpunkt app (`knotenpunkte_bewerten.geojson`, area `berlin`), the conflict list of step 3 and `manifest.json`, which names the version of each file that counts, who released it when and from which commits, and what was open. Builds that are not released stay on the own machine. `netzanpassungen/output/released/` is the local copy; `.venv/bin/python netzanpassungen/shared_release.py` fetches it without a build.

The bucket is private, so the app cannot look there. The release therefore also writes its dates to the branch `freigabe-stand` of this repo (`netzanpassungen/release_notice.py`; only the dates, one file per area). The app reads the file from GitHub and reports a newer release. This push happens by itself and carries nothing of `main`. If it fails, the release still counts and the log says how to make up for it.

The app works on its own copy of the input file in every browser, and the hand work in KV is laid on top again on every load. So a new file may change what that hand work means. The gate fetches the released state, runs the queue logic of the app itself (`infravelo-apps/netzanpassungen/scripts/queue-report.ts`, needs `bun` and infravelo-apps next to this repo) on the new file and on the released one, both with the current KV entries, and writes `netzanpassungen/output/vergleich_eingabedatei.md`: per queue what is open, new and gone, with ids; REN+ edges that appeared or vanished; edges with a correction whose number of points changed; new conflicts of step 3.

**Who builds and releases.** Whoever fixes something in the network finishes it: commit, run `./1_build_ren_netz.sh`, check the reported spot in the released file, tell the person what to import. A fix that is not released does not exist for the person who reported it; they keep seeing the old error in the app. So:

- Do not hand the build or the release to another session, and do not ask whether to release. The person decides about a release only when the gate stops with a doubt (below).
- Only one build at a time in a checkout, all builds write the same files: look first with `pgrep -fl 1_build_ren_netz.sh` and wait for a running one. The gate needs committed code in both repos. If uncommitted work of another session blocks it, tell that session or the person; do not commit or stash it.
- A release needs no push of `main` (when several people release, push soon after: the next person needs your commit). Pushing, uploading to TILDA and the processing are separate questions to the person. Never tie the release to them.
- Never ask a person to work through something in the app before the release, when the app shows it only after the import.
- End the report with one line: „In der App sichtbar: ja“, or „nein, dafür diese Datei importieren: `<path>`“. The block ERGEBNIS at the end of the log has the text for it.

Then the person imports the files from `netzanpassungen/output/released/` into the apps. Never hand out `netzanpassungen/output/nicht_freigegeben/netzanpassungen_berlin.json`; it has its own folder so `released/` holds the only file of that name. `--ohne-freigabe` builds and compares only, also with uncommitted code. To release a finished build later, run only the gate: `.venv/bin/python netzanpassungen/compare_app_input.py --freigeben`.

### Open points and the release

Decisions about the network are made in the app, and the app shows new items only after the release and the import. So open points never stop a release and are no question. The gate lists them in the log and in the manifest, and the log ends with a block for the agent that runs the build: `ERGEBNIS` (released or not), whether it is visible in the app, what was decided, and the next steps, each with who does it.

| The gate says | Where it is dealt with |
|---|---|
| In der App schon offen | In the [app](https://radnetz-apps.netlify.app/netzanpassungen/): the left column, tab **Aufgaben**, shows every queue with its count („12 offen“). What is saved there takes effect with the next build |
| Neu durch diesen Build | The same, after the import of the new file |
| Neu in der Konfliktliste von Schritt 3 | Hand work that did not fit the new network. The app shows most of it: a correction under „Korrekturen mit Problemen“, a virtual node without its edge in the „Prüfliste“, a section cut anew as an open „Lücke“. Not shown: edges that all meet beside their node (kind `knoten`), and an assignment that names a part of an edge which is an edge of its own by now. The agent checks these in `ren-network/output/korrekturen_konflikte.csv` and tells the person what to change, with a link to the spot |

Two findings mean that the build itself may be wrong. They stop the release. Look for the cause first; only when the change is wanted, name the reason to the person and release after their yes with `--trotz-offener-punkte`:

| The gate says | What to do |
|---|---|
| … Einträge aus der App passen nicht mehr auf das neue Netz | More than 5 (`MAX_LOST_ENTRIES`) new items in „Prüfliste“ and „Korrekturen mit Problemen“ together, usually a mistake in the pipeline. Sections of the Radfernwege do not count: they are cut anew with every change of the network |
| Dieser Checkout enthält den Commit … nicht | Another person released with it: `git pull` and build again, else the release takes back what they changed. If the commit is still missing, ask that person to push it. Override only when it is certain that a squash or rebase removed it. When the same person released, the gate only mentions it |

These errors nobody can decide in the app, so they always stop the release:

| Error | What to do |
|---|---|
| No entries, or fewer than 90 % of the last release | The KV database was not read completely, or the area is wrong. Run the gate again. The app keeps deleted entries, so the number does not fall by itself |
| An entry the app cannot read | Fix the schema in infravelo-apps or the entry |
| Uncommitted code, or files older than the code or than the released state | Commit, pull, build again. The manifest has to name exactly what built the files. `1_build_ren_netz.sh` checks the committed code, infravelo-apps, `bun` and S3 before step 1 (`--vorab`) |
| Somebody else released meanwhile | Build again, the gate then compares with their state |

**Network class by hand.** A correction may set `radverkehrsnetz` where a WFS line runs along no way and the class is deliberately laid onto street edges (the line itself is excluded). The correction log must carry a non-empty `begruendung` for it; without one, or with a value that is none of the three classes, the entry is a conflict and not applied. Step 3 sets the class in both result networks (on the pieces after the split at virtual nodes too), keeps the class of step 1 in `radverkehrsnetz_original`, marks `radverkehrsnetz_korrigiert = ja` and writes `Netzklasse: <new> (vorher: <old>), Begründung: <text>` into `aenderung`. No later step recomputes the class from the WFS lines (that is step 1, before the app result): the processing, datasets B and C, the RVN-Teilnetz and the node list read it from the result networks. `radverkehrsnetz_abgleich.csv` comes from step 1 and does not know the corrections. `netz_aenderung` is the history `netzstaende/kanten.csv`; `netzstaende/update_history.py` compares the classes of the result networks, so a corrected class counts there as a change of class.

**Main road by hand.** `hauptverkehrsstrasse` (`ja` / `nein`) is corrected the same way, for edges beside a line of the Hauptstraßennetz (an excluded middle line whose carriageways come only from the Radverkehrsnetz).

**How hand work is anchored, and what happens when it no longer fits.** Corrections belong to an edge by its `ref` (the `element_nr`) and to the line it had then (`original_coordinates`); they apply when the edge of the input has the same points within 5 cm, or differs only at its ends (3 m). A correction that no longer fits keeps the ends it moved (`keptEnds` in the app, `kept_ends` in step 3): an end laid onto a node or onto the edge beside it (a dead end connected by hand) stays connected; the rest of the correction waits in „Korrekturen mit Problemen“ and in `korrekturen_konflikte.csv`, and the gate names it before a release. Virtual nodes anchor to their host edge (`traeger.ref`, station, position), drawn edges to node keys (`k:<Knoten-ID>`, `k:P…` of a proposal, `v:<entry>`); a host or node that is gone is an error of the Prüfliste. Step 1 keeps every `element_nr` and proposal id an app entry names (`auto_nodes.app_references`): it does not join lines at such a proposal.

**Old override lists.** `rvn_korrekturen.csv`, `opposite_edge_overwrite_element_nr.txt` and `ausschluss_element_nr.csv` are the lists of 2025. They were converted into `netzanpassungen/one_time_import/altlisten_korrekturen.json` (loaded once into the app) and are kept as archive in `netzanpassungen/one_time_import/2025/`. Nothing reads them.

## Assignment rule Radfernweg → edge

Before, there was no assignment, only gaps: everything within 10 m of any REN+ or Detailnetz edge counted as done, the rest from 20 m on was a gap. Places with a Detailnetz edge but no REN+ edge (Markgrafenstraße) fell through. Since the rebuild `netzanpassungen/match_cycle_routes.py` (step 2) does this. The rule is deliberately generous because the GPS lines are less accurate than the network.

**Fixed (as of 2026-11-11, after a run on all of Berlin):**

| Value                        | Start value | **Fixed**                        | Meaning                                                                                                                                    |
| ---------------------------- | ----------- | -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| Distance                     | 15 m        | **20 m**                         | A support point of the edge (every 5 m) counts as near when it is at most this far from the route                                          |
| Share                        | 70 %        | **60 %**                         | Share of the edge length that must be near **and** parallel                                                                                |
| Angle                        | 30°         | **45°**                          | Acute angle between edge and route (direction over 8 m each) below which they count as parallel                                            |
| Candidates                   | 40–70 %     | **40–60 %**                      | not taken, but proposed first in the app                                                                                                   |
| Rest without route           | –           | **at most 250 m**                | For long edges even a high share is only taken when no more than 250 m stay without route; otherwise candidate                             |
| Detailnetz edge next to REN+ | –           | **at most 50 % already covered** | A Detailnetz edge that is not in REN+ is only taken in when at most half of its length is carried by assigned REN+ edges of the same route |

**No Hausdorff as a criterion:** it measures the largest distance, so a single GPS jump would reject a matching edge. Hausdorff and the 95th percentile (distance from the section to its edges, one-sided) are on every section as `hausdorff_m` and `p95_m`, so strong deviations can be found in QGIS. Over all assigned sections: median 5.8 m (Hausdorff) and 5.1 m (P95), 90 % below 15 and 14 m, largest Hausdorff 28 m.

**Result on Berlin** (8 routes, 278.8 km, of which 240.2 km in Berlin): 769 sections `auf_ren` (153.9 km), 138 `aufgenommen` (31.1 km, 99 Detailnetz edges, 21.9 km), 121 `luecke` (93.8 km, of which 55.4 km in Berlin). REN+ rows with a Radfernweg: 581 (120.0 km edge length), 195 rows with several routes. For comparison the old gap list: 278 gaps, 102.7 km (64.2 km in Berlin). Of the 55.4 km gap in Berlin, 32.9 km have no edge at all within 20 m (the ways are missing in the Detailnetz and in REN+); for 22.5 km an edge lies nearby but is not parallel, too far away, or already carried by REN+. 25 of the 121 gaps have candidates.

### Evidence from the run

**Distance.** The number of assigned edges grows with the distance until it flattens at about 20 m (REN+ kilometres in Berlin at share 70 %, angle 30°: 10 m 118.0 · 15 m 141.7 · 20 m 151.6 · 30 m 154.5). What matters is what is added when the distance grows:

| Step      | new edges | km   | of which on a stretch that another edge of the route already carried |
| --------- | --------- | ---- | -------------------------------------------------------------------- |
| 10 → 15 m | 119       | 24.7 | 1 edge                                                               |
| 15 → 20 m | 44        | 10.1 | 6 (14 %): e.g. Puschkinallee, Grunerstraße                           |
| 20 → 25 m | 18        | 3.4  | 7 (39 %)                                                             |
| 25 → 30 m | 12        | 1.8  | 9 (75 %)                                                             |

Up to 20 m the new edges almost only fill stretches that were empty before (the GPS line runs 15 to 19 m beside a whole edge, e.g. Heerstraße, Schulzendorfer Straße, Straße des 17. Juni, Lindenstraße). Beyond that they are mostly parallel streets. Hence 20 m.

**Share.** The distribution has two strong peaks (REN+, distance 15 m: 660 of 886 route–edge pairs have 90 to 100 %, in between there are only 14 to 47 per 10 % step), so the threshold decides about few edges only. The touchstone is the connection: if an edge is attached to another, surely assigned edge (same end point within 1 m) it probably belongs to the route; an isolated edge is suspicious.

| Share     | edges | connected at both ends | isolated |
| --------- | ----- | ---------------------- | -------- |
| from 70 % | 767   | 80 %                   | 2 %      |
| 60–70 %   | 18    | 44 %                   | 0 %      |
| 50–60 %   | 13    | 23 %                   | 23 %     |
| 40–50 %   | 11    | 0 %                    | 27 %     |

(Distance 20 m, angle 30°.) Down to 60 % the edge looks like a piece of the route, below that no longer: there the route lies on only a part of the edge and then leaves it. So 60 % for "taken", below that down to 40 % candidate. This takes 18 more REN+ edges than 70 %.

**Angle.** Cross streets: 313 REN+ edges and 493 Detailnetz edges have at least one support point within 20 m of the route but are nowhere parallel below 45°; none of them is taken. What the threshold additionally lets in (distance 20 m, share 60 %):

| Angle    | new edges                  | Finding                                                                                                                       |
| -------- | -------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| 15 → 20° | 11 (3 isolated)            | curves and GPS spikes                                                                                                         |
| 20 → 30° | 12                         | all connected                                                                                                                 |
| 30 → 45° | 11                         | all connected: roundabouts (Strausberger Platz), square edges                                                                 |
| 45 → 60° | 17, of which 13 Detailnetz | 15 to 19 m long stubs (Angersteinweg, Schloßpark, Nordhafenpark) and ways beside the route (Bulgarische Straße, Betckestraße) |
| 60 → 90° | 55, of which 34 Detailnetz | cross streets, 4 isolated, 10 below 30 m                                                                                      |

Up to 45° only what hangs on the route is added; from 45° the crossing stubs start. Hence 45°.

### Spot checks (all with the fixed values)

The pattern shows the support points of the edge from start to end: `#` near and parallel, `n` near but not parallel, `.` far.

| Case                   | Edge                                                                                        | Share       | Finding                                                                                                                                              |
| ---------------------- | ------------------------------------------------------------------------------------------- | ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| just taken             | Alexanderstraße 47550057_47550001.01 (21 m)                                                 | 0.60        | `nn###`: the route turns off at the end; crossing edge of the route, correct                                                                         |
| just taken             | Bahnhofstraße 49630096_49630054.01 (21 m)                                                   | 0.60        | `###nn`: the same                                                                                                                                    |
| just taken             | Strausberger Platz 48540047_48540027.01 (75 m)                                              | 0.60        | roundabout, the GPS line cuts the curve; correct                                                                                                     |
| crossing stub          | Innsbrucker Platz 42500040_42500084.01 (29 m), Puschkinallee 50520043_50520032.01 (27 m)    | 0.67        | short edges at squares, both connected to assigned edges; correct                                                                                    |
| candidate              | An der Wuhlheide 55480001_55480015.01 (191 m, distance 17 m)                                | 0.59        | the first 80 m without route (GPS line jumps); to be decided in the app                                                                              |
| candidate              | Bellevueallee 43540023_43540021.01 (110 m)                                                  | 0.57        | route joins in the middle                                                                                                                            |
| candidate              | Straßentunnel Alexanderplatz 47540406_47550003.01 (693 m)                                   | 0.48        | route runs on the second half only                                                                                                                   |
| candidate (Detailnetz) | Puschkinallee 50510010_50520027.02 (163 m)                                                  | 0.48        | route turns off after 80 m; REN+ already carries the stretch                                                                                         |
| long edge              | Straße zum Müggelhort (Detailnetz, 2452 m)                                                  | 0.60        | 969 m without route: not taken only because of the 250 m limit                                                                                       |
| long edge              | Kladower Damm 31500019_31510004.01 (864 m)                                                  | 0.67        | 285 m without route: candidate as well                                                                                                               |
| GPS distance           | Lindenstraße 68440003_68440016.04 (176 m)                                                   | 1.00        | distance 18.6 m, the whole edge parallel; only taken with 20 m                                                                                       |
| GPS distance           | Großer Stern 42540016_42540018.01 (50 m), Schulzendorfer Straße 58410039_58410025.03 (67 m) | 0.80 / 1.00 | distance 18.4 to 18.5 m; the same                                                                                                                    |
| GPS distance           | Müggelheimer Damm 58460035_59450004.02 (471 m)                                              | 0.76        | `####...............###…`: line 18 m beside it, a jump in the middle; taken                                                                          |
| GPS jump               | Spreeradweg, edge without element_nr (1374 m)                                               | 0.89        | a far piece in the middle (`nnnn###.####…`); taken, exactly what the share should forgive. With Hausdorff as a criterion it would have been rejected |
| GPS jump               | Berlin-Usedom 46580023_46590016.01 (433 m, distance 15.4 m)                                 | 0.64        | the GPS line leaves the edge 150 m before its end; taken                                                                                             |
| parallel street        | Goltzstraße (Detailnetz, three edges, 34 to 109 m)                                          | 1.00        | REN+ already carries the same stretch: not taken in (20 such Detailnetz edges in total)                                                              |
| cross street           | 46550057_47550029.01 (399 m), 47550001_47550003.01 (280 m) and 311 more REN+ edges          | 0           | near, but never parallel below 45°                                                                                                                   |

Small sections: stretches below 25 m of the same state, gaps below 20 m and stretches below 5 m are merged into the neighbouring section. A merge does not bring in edges the section only touches: an edge with less than 10 m of the section leaves it when the section stays covered as well without it (Hausdorff at most 2 m larger). Example: `berlin-dresden@725-1017` lies on `47540042_47550031.01` and touched `46540089_47540042.02` for 5 m at their shared node. Berlin, 2026-11-19: 472 of 1,033 sections lost such remnant edges, 3 edges lost a Radfernweg they only touched. The section id is fixed as long as route, network and these values stay the same; if a value changes, the ids change and old `section_assignment` entries of the app no longer fit (they end up in `korrekturen_konflikte.csv`).

## Decisions

1. **Customer version** (2026-11-11, confirmed 2026-11-19): the customer gets the network in original position with every change marked; the working network has the position corrections; the matching result goes back onto the original.
2. **Thresholds** of the assignment rule (2026-11-11): set by the implementation after its own check (values above).
3. **Rename** of the scripts and folders together with the rebuild (2026-11-11); language rule above.
4. **Unique `element_nr`** for every REN+ edge, built in step 1 from its end nodes (2026-11-11); the app uses it as the edge ref.
5. **Virtual nodes only in the app** (2026-11-19): they are set, numbered, moved and deleted only in the Netzanpassungen app. The 53 nodes of 2025 were taken over by the app once and are entries like any other (the delivery is an archive). No QGIS editing, no numbering script.
6. **Node proposals instead of automatic nodes** (2026-11-19): step 1 proposes, the app accepts.
7. **Step 3 reads the KV database** (2026-11-19), no manual export.
8. **Changes as columns** (2026-11-19): every change is described in `aenderung` and the marking columns of the delivered network; no separate documentation files.
9. **Virtual nodes are rated** (2026-11-18) like every other node not rated in 2025.
10. **Old override lists** stay as archive in `netzanpassungen/one_time_import/2025/` (2026-11-19); nothing reads them.
11. **Node ratings from the KV database** (2026-12-01): `merge_bewertungen.py` reads the ratings of the Knotenpunkt app directly, without an export and without a fallback; the processing merges them in its own step and asks before it takes over changed ratings.
12. **Nodes of an edge are where it really ends** (2026-12-14): an edge that keeps its `element_nr` (decision 4) names the nodes of that number in `von_knoten`/`bis_knoten`, even when it was shortened and ends at a virtual or another node; that node is in `knoten_anfang`/`knoten_ende`. `beginnt_bei_vp`/`endet_bei_vp` of Datensatz C and the node list (`knotenpunkte/build_knotenpunkte.py`) use the real end (`helpers.knoten_ids.tatsaechliche_endknoten`); the `element_nr` stays. Before, C and the node list named the far node of the Detailnetz edge (e.g. `45530024_45520011.01` ends at `45530035`, C said `45520011`): 167 edges, 102 nodes delivered that no edge reaches.
13. **Excluded edges are no part of the work** (2026-12-28): an edge excluded in the app stays in `ren_netz.gpkg`, marked with `ausgeschlossen = ja`, so the exclusion can be traced. Masks, Zuteilung, Kartierung tracks, Befahrungsbedarf and the node list leave it out. A node only on excluded edges is no Knotenpunkt (13 nodes, most in the Tunnel Tiergarten); it leaves the node list with the next run, and a rating made before is ignored.
14. **A replaced main road stays a main road** (2026-12-28): where the carriageways beside an excluded line of the Hauptstraßennetz stand in for it, they get `hauptverkehrsstrasse = ja`, by hand where the data lacks it (Potsdamer Chaussee at Kreuz Zehlendorf, six edges). A road excluded for another reason has no replacement, so nothing is taken over: at Ernst-Ruska-Ufer (excluded as feeder of a motorway) the cycle path beside it, `54440038_0229.01`, stays `nein`.
15. **Single nodes are separated by hand** (2026-12-28): where a way over a bridge and one under it share a node, a person separates its edges in the app; the lower edges get a virtual node of their own at the same place, with a number like any other. The matching keeps two node ids at one place apart, and the node list has both. The upper node keeps its number and its rating of 2025. There is no check list of all bridges and tunnels: everywhere else the edges stay connected as delivered (2026-12-10).
