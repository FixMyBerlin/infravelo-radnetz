# Missing widths in the Radvorrangnetz (Berlin, December 2026)

A MAID task list: OSM ways of the Radvorrangnetz without `width`. A human measures the width (infra3D, aerial image or on site) and enters it.

| List | Tasks |
| --- | ---: |
| `maid/rvn-width-2026-12.json` (`list_id` `rvn-width-2026-12`) | 297 (19.1 km of pieces) |

## Selection

A piece of Datensatz B on an edge direction of the Radvorrangnetz needs a width, whatever kind of way (`fuehr`) the edge has. Datensatz C takes the smallest width of these pieces; a piece without width is a data error. Not counted, as in `processing/start_aggregation.py` (`missing_width_length`):

- crossings: `Kreuzungsweg`, which includes footway crossings of paths (`road` ending in `_crossing`);
- mixed traffic on the carriageway (`Mischverkehr mit motorisiertem Verkehr`);
- "Keine Radinfrastruktur vorhanden" (no OSM way).

Each OSM way of a piece without `width` in TILDA is one task (`task_id` `way-<id>`, or `way-<id>-cycleway-<side>` for a cycleway mapped on the road line, tag `cycleway:<side>:width`).

Order: first the 120 ways on an edge direction where pieces without width add up to 50 m or more (property `luecke_50m`). Datensatz C writes "[TODO] Breite fehlt" there instead of a width. Then the other ways; inside each group by district and street name.

| Kind of way of the piece | Ways | Length | of these on a 50 m gap |
| --- | ---: | ---: | ---: |
| Sonstige Wege | 211 | 12.1 km | 78 |
| Radweg | 34 | 4.2 km | 20 |
| Fahrradstraße | 10 | 0.9 km | 4 |
| Radfahrstreifen | 9 | 0.8 km | 8 |
| Schutzstreifen | 5 | 0.1 km | 2 |
| Fußgängerzone or Gehweg, Radverkehr frei | 7 | 0.3 km | 1 |
| Gemeinsamer Geh- und Radweg | 4 | 0.2 km | 3 |
| Bussonderfahrstreifen | 1 | 0.1 km | 1 |
| Führung unklar (`[TODO]` in B) | 16 | 0.5 km | 3 |

`edge_directions.csv` lists the 353 edge directions (234 edges) with a piece without width: `fehlt_m` is the length without width, `luecke_50m` whether it reaches 50 m (114 edge directions), `osm_ways` the ways of the list.

## Tags

The tasks have no answer buttons: a list of rounded widths would not help. The mapper enters the measured width as `width` (or `cycleway:<side>:width`) in metres in the tag editor, with `source:width`, then "Erledigt". When infra3D, aerial images and photos give no width, the mapper clicks "Ignorieren". At the end the ignored tasks are downloaded from the "⋯" menu of the list (JSON with list, task ids and OSM elements) and attached to the ticket; whether those ways need a survey or do not change Datensatz C (50 m rule) is decided from that file.

Only 9 tasks have Mapillary images (from TILDA); the description points to infra3D and aerial images.

## How it was made

Generated on 2026-12-10 from the TILDA export of 2026-12-09 (`processing/data-raw-tilda/`) and Datensatz B and C of the run of 2026-12-09 (`processing/output/`), run from the repository root:

```bash
.venv/bin/python -I osm-cleanup/width-2026-12/scripts/build_maid.py processing osm-cleanup/width-2026-12/maid
```

Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs, so Maid keeps the progress when a regenerated list is loaded. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA | ODbL, © OpenStreetMap contributors |
| Mapillary images | CC BY-SA 4.0, © Mapillary |
