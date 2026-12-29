# Missing widths in the Radvorrangnetz (Berlin, December 2026)

A MAID task list: OSM ways of the Radvorrangnetz without `width`. A human measures the width (infra3D, aerial image or on site) and enters it.

346 tasks, 23.4 km of pieces, in three packages of neighbouring districts, one MAID list each. The estimate is 6 minutes per task (measure, enter width and source, check), so a package is about 12 hours of work: three workdays at 4 hours.

| Package | Districts | Tasks | of these on a 50 m gap | Estimate |
| --- | --- | ---: | ---: | ---: |
| `maid/rvn-width-2026-12-1-west.json` | Spandau, Charlottenburg-Wilmersdorf, Steglitz-Zehlendorf, Tempelhof-Schöneberg | 107 | 42 | 10.7 h |
| `maid/rvn-width-2026-12-2-mitte-suedost.json` | Mitte, Friedrichshain-Kreuzberg, Neukölln, Treptow-Köpenick | 128 | 55 | 12.8 h |
| `maid/rvn-width-2026-12-3-nord-ost.json` | Reinickendorf, Pankow, Lichtenberg, Marzahn-Hellersdorf | 111 | 56 | 11.1 h |

A new task gets the package of the district of its first edge (`bezirk`) and keeps it, see "How it was made". The packages and the estimate are `PACKAGES` and `MINUTES_PER_TASK` in `scripts/build_maid.py`.

## Selection

A piece of Datensatz B on an edge direction of the Radvorrangnetz needs a width, whatever kind of way (`fuehr`) the edge has. Datensatz C takes the smallest width of these pieces; a piece without width is a data error. Not counted, by the rule in `processing/helpers/breite.py` that Datensatz C and the validation use too:

- crossings: pieces with `fuehr` `Kreuzungsweg` (Datensatz B classifies footway crossings of paths as such);
- mixed traffic on the carriageway (`Mischverkehr mit motorisiertem Verkehr`);
- cycle lanes between car lanes (Radfahrstreifen in Mittellage, `tilda_category` `cyclewayOnHighwayBetweenLanes`): provisional;
- "Keine Radinfrastruktur vorhanden" (no OSM way).

Ways in [`skipped_ways.csv`](skipped_ways.csv) get no task. Each other OSM way of a piece without `width` in TILDA is one task (`task_id` `way-<id>`, or `way-<id>-cycleway-<side>` for a cycleway mapped on the road line, tag `cycleway:<side>:width`).

50 tasks are cycleways mapped on the road line, mostly Radfahrstreifen and Schutzstreifen.

Order in each package: first the 153 ways on an edge direction where pieces without width add up to 50 m or more (property `luecke_50m`). Datensatz C writes "[TODO] Breite fehlt" there instead of a width. Then the other ways; inside each group by district and street name.

| Kind of way of the piece | Ways | Length | of these on a 50 m gap |
| --- | ---: | ---: | ---: |
| Sonstige Wege | 213 | 12.1 km | 77 |
| Radweg | 39 | 4.4 km | 21 |
| Radfahrstreifen | 25 | 2.7 km | 23 |
| Schutzstreifen | 21 | 1.4 km | 16 |
| Gemeinsamer Geh- und Radweg | 11 | 0.9 km | 8 |
| Fahrradstraße | 10 | 0.8 km | 4 |
| Fußgängerzone or Gehweg, Radverkehr frei | 7 | 0.3 km | 1 |
| Bussonderfahrstreifen | 1 | 0.1 km | 1 |
| Führung unklar (`[TODO]` in B) | 19 | 0.5 km | 2 |

`edge_directions.csv` lists the 396 edge directions (262 edges) with a piece without width: `fehlt_m` is the length without width, `luecke_50m` whether it reaches 50 m (131 edge directions), `osm_ways` the ways of the list.

## Ways we skip

[`skipped_ways.csv`](skipped_ways.csv) lists the ways whose width we decided not to map, with the reason. The script leaves them out.

- `way` is the OSM id, `side` `left` or `right` for a cycleway mapped on the road line, `edges` the edge directions (`element_nr:ri`).
- `reason`: `not_visible_remotely` (cannot be measured in aerial images or photos) or `no_cycling_infrastructure` (for example steps, the width does not matter).
- `tags_seen` are the OSM tags at the time of the decision. When they change, look at the way again.

The processing does not read this file: Datensatz C keeps "[TODO] Breite fehlt" on these edge directions.

## Check again after the routing-based matching

[`matching_recheck.csv`](matching_recheck.csv) lists edge directions of the Radvorrangnetz whose pieces of Datensatz B probably sit on the wrong OSM way (run of 2026-12-22). Nothing to map here: the routing-based matching should solve them. When it is in use, check that these edge directions no longer get the ways in `osm_ways`.

- `kind` `against_oneway`: the street is a one-way street, and the direction against it gets a footway, steps or a station underpass ("Sonstige Wege") instead of "Keine Radinfrastruktur vorhanden". Found by geometry, not checked one by one.
- `kind` `wrong_level`: the edge gets a tunnel way two levels below the street.
- `width_todo` `yes`: Datensatz C shows "[TODO] Breite fehlt" there because of it.

## Tags

The tasks have no answer buttons: a list of rounded widths would not help. The mapper enters the measured width as `width` (or `cycleway:<side>:width`) in metres in the tag editor, with `source:width`, then "Erledigt". When infra3D, aerial images and photos give no width, the mapper clicks "Ignorieren". At the end the ignored tasks are downloaded from the "⋯" menu of the list (JSON with list, task ids and OSM elements) and attached to the ticket; whether those ways need a survey or do not change Datensatz C (50 m rule) is decided from that file.

Only 9 tasks have Mapillary images (from TILDA); the description points to infra3D and aerial images.

## How it was made

Generated on 2026-12-13 from the TILDA export of 2026-12-09 (`processing/data-raw-tilda/`) and Datensatz B and C of the run of 2026-12-13 on the Radvorrangnetz of 2026-12-08 (`processing/output/`), run from the repository root:

```bash
.venv/bin/python -I osm-cleanup/width-2026-12/scripts/build_maid.py processing osm-cleanup/width-2026-12/maid
```

Check each list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` (`rvn-width-2026-12-<package>`), the file names and `task_id` stay the same across runs, so Maid keeps the progress when a regenerated list is loaded. [`task_packages.csv`](task_packages.csv) holds the package of every task that was ever in a list: a known task stays in its package also when its edge or district changes, or when it comes back after it left the list. The script adds new tasks; do not remove rows. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA | ODbL, © OpenStreetMap contributors |
| Mapillary images | CC BY-SA 4.0, © Mapillary |
