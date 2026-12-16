# Missing surface in the Radvorrangnetz (Berlin, December 2026)

A MAID task list: OSM ways of the Radvorrangnetz whose `surface` gives no Oberflächenmaterial (`ofm`), because the tag is missing or too vague (`paved`). A human looks at the pavement (infra3D, aerial image, photos) and picks it.

| List | Tasks |
| --- | ---: |
| `maid/rvn-surface-2026-12.json` (`list_id` `rvn-surface-2026-12`) | 41 (3.0 km of pieces) |

## Selection

A piece of Datensatz B on an edge direction of the Radvorrangnetz has a gap when its `ofm` is NULL, "Sonstige", "NICHT-GEFUNDEN" or "[TODO] Fehlt", or its `ofm_nr` is NULL (the rule is `processing/helpers/ofm.py`, shared with the validation; see the `ofm` section of `processing/REQUIREMENTS.md`). Not counted:

- crossings (`Kreuzungsweg …`): Datensatz C leaves them out of `ofm`;
- "Keine Radinfrastruktur vorhanden" (no OSM way).

| | Datensatz B | Datensatz C |
| --- | ---: | ---: |
| Pieces or edge directions with a gap, crossings included | 102 pieces, 4.1 km | – |
| without crossings | 88 pieces, 3.9 km, on 81 edge directions (49 edges) | 14 edge directions (10 edges), 2.5 km |

In Datensatz C 8 edge directions have "NICHT-GEFUNDEN" and 6 "Sonstige" (districts 05: 6, 02: 3, 06: 3, 11: 2).

Each OSM way of such a piece is one task (`task_id` `way-<id>`, or `way-<id>-cycleway-<side>` for a cycleway mapped on the road line, tag `cycleway:<side>:surface`). 35 ways have no `surface`, 6 have `surface=paved`.

Order: first the 11 ways on an edge direction whose `ofm` is missing in Datensatz C too (property `in_c`), then the others; inside each group by district and name.

| Kind of way of the piece | Ways |
| --- | ---: |
| Sonstige Wege | 15 |
| Mischverkehr on the carriageway | 10 |
| Radweg | 8 |
| Führung unklar (`[TODO]` in B) | 7 |
| Gehweg, Radverkehr frei | 1 |

`edge_directions.csv` lists the 81 edge directions of Datensatz B with a gap: `fehlt_m` is the length of the pieces without `ofm`, `ofm_c` and `c_ohne_ofm` the value in Datensatz C, `nur_wood_metal` whether only wood or metal ways cause it, `osm_ways` the ways.

### Not in the list: wood and metal

10 ways (bridges and boardwalks, 0.9 km of pieces) have `surface=wood` or `surface=metal`. The tag is right, but `ofm` has no class for it, so these pieces get "Sonstige". Mapping does not change that; it is a question for the rules in `processing/REQUIREMENTS.md`. Only the Edenkobener Steg (`way/4791907`, district 06) leaves "Sonstige" in Datensatz C (both directions of `42460003_42460037.01`). The other 12 edge directions of Datensatz C can be fixed with this list.

### Overlap with the smoothness list

16 tasks are also in `osm-cleanup/smoothness-2026-12/` (group "no `surface`", property `in_smoothness_liste`). That list asks for `smoothness`, this one for `surface`; the task description says so. Ways that only lack `smoothness` are not in this list.

## Options and tags

Ten buttons, each writes `surface` (or `cycleway:<side>:surface`): `asphalt`, `concrete`, `concrete:plates`, `paving_stones`, `sett` in three sizes, `cobblestone`, `compacted`, `ground`. The three sett buttons also write the stone size, `sett:length` (or `cycleway:<side>:sett:length`): 0.05 mosaic, 0.1 small, 0.15 large. TILDA derives the class from it (https://github.com/FixMyBerlin/private-issues/issues/3961). Another value goes in by hand in the tag editor, then "Erledigt". When the pavement cannot be seen, the mapper clicks "Ignorieren". At the end the ignored tasks are downloaded from the "⋯" menu of the list and attached to the ticket.

## Effort

About 5 minutes per way (find the way in infra3D or the aerial image, pick the button, a few need a look along the whole way): 41 × 5 min ≈ 3.5 hours. One package, well below 12 hours.

## How it was made

Generated on 2026-12-13 from the TILDA export of 2026-12-13 (`processing/data-raw-tilda/`) and Datensatz B and C of the renewed network of the run of 2026-12-13 (evening) (`processing/output/snapping_converted_bikelanes_ren.fgb`, `processing/output/aggregated_rvn_final_ren.gpkg`), run from the repository root:

```bash
.venv/bin/python -I osm-cleanup/surface-2026-12/scripts/build_maid.py processing osm-cleanup/surface-2026-12/maid
```

Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs, so Maid keeps the progress when a regenerated list is loaded. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA | ODbL, © OpenStreetMap contributors |
