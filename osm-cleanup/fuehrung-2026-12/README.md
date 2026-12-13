# Unclear kind of way in the Radvorrangnetz (Berlin, December 2026)

A MAID task list: OSM ways of the Radvorrangnetz whose kind of way (`fuehr`) the processing cannot determine. Datensatz B writes a `[TODO]` there instead of one of the values infraVelo supports (`fuehr` in `processing/REQUIREMENTS.md`). A human looks at photos, aerial image and infra3D and adds the tags that make the kind of way clear.

| List | Tasks |
| --- | ---: |
| `maid/rvn-fuehrung-2026-12.json` (`list_id` `rvn-fuehrung-2026-12`) | 27 (0.8 km of network) |

One package: the estimate is 10 minutes per task (find the sign and the position of the way, enter two or three tags), so the list is about 4.5 hours of work, less than one package of 12 hours (three workdays at 4 hours). The tasks lie in 10 districts; a package of neighbouring districts is not needed at this size. The estimate is `MINUTES_PER_TASK` in `scripts/build_maid.py`.

## Selection

A piece of Datensatz B on the Radvorrangnetz (`radverkehrsnetz` "Radvorrangnetz") whose `fuehr` starts with `[TODO]`:

- "[TODO] Klärung notwendig": TILDA puts the way in the category `needsClarification`; its tags do not say which kind of cycleway it is. 27 pieces, 0.9 km.
- "[TODO] Führung fehlt": TILDA has a category the processing does not map to a `fuehr` (`processing/scripts/prepare_tilda_routing.py`, `determine_fuehrung`). On the Radvorrangnetz this is only `cyclewayLink`, short links tagged `cycleway=link`. 10 pieces, 0.1 km.

Together 37 pieces on 37 edge directions, 27 OSM ways. Each OSM way is one task (`task_id` `way-<id>`).

Other `fuehr` values on the Radvorrangnetz that are not in the list of supported values are left out, because they are not a gap in OSM:

- "Kreuzungsweg" and "Kreuzungsweg (Konvertiert)": crossings, a rule of the processing (`processing/REQUIREMENTS.md`, "Kreuzungsbereich").
- "Radfahrstreifen (OSM:Kurzer Schutzstreifen)" and "(OSM:Schutzstreifen an Haltestelle)": variants of Radfahrstreifen in Datensatz B, written as "Radfahrstreifen" in Datensatz C.
- "Keine Radinfrastruktur vorhanden": no OSM way on the edge; there is no way to fix.

Order: first the 6 ways on one of the 8 edge directions (0.7 km) whose `fuehr` in Datensatz C is a TODO (property `kante_c_todo`): there the whole edge has no kind of way. Then the other ways, the links (`cycleway=link`) last; inside each group by district and street name.

| What is unclear (property `art`) | Ways | of these with a TODO edge in C |
| --- | ---: | ---: |
| `radweg_ohne_schild`: `highway=cycleway` without `traffic_sign`, `is_sidepath` or `cycleway=track` | 16 | 3 |
| `verbindungsstueck`: `cycleway=link` | 7 | 0 |
| `im_bau`: `highway=construction` | 1 | 1 |
| `fussweg_getrennt`: `highway=footway`, `bicycle=designated`, `segregated=yes`, no `foot` | 1 | 1 |
| `fussweg_rad_designated`: `highway=footway`, `bicycle=designated`, `segregated=no` | 1 | 0 |
| `segregated_fehlt`: `bicycle=designated`, `foot=designated`, no `segregated` | 1 | 1 |

| District | Ways |
| --- | ---: |
| Mitte | 7 |
| Friedrichshain-Kreuzberg | 5 |
| Pankow | 3 |
| Charlottenburg-Wilmersdorf | 3 |
| Steglitz-Zehlendorf | 3 |
| Reinickendorf | 2 |
| Neukölln, Treptow-Köpenick, Marzahn-Hellersdorf, Tempelhof-Schöneberg | 1 each |

`edge_directions.csv` lists the 37 edge directions with a TODO piece: `todo_m` is the length of the TODO pieces, `kante_c_todo` whether `fuehr` in Datensatz C is a TODO, `osm_ways` the ways of the list.

## Tags

The tasks have no answer buttons: which tags are right depends on the sign on site. Each description shows the current OSM tags, says what is unclear and lists the tags that resolve it as copyable values:

- Radweg without sign: `traffic_sign=DE:237`, `DE:240`, `DE:241-30` or `none`, and `is_sidepath=yes|no`; or `cycleway=lane` for a lane on the carriageway mapped as its own line.
- Footway with `bicycle=designated`: `foot=designated` with `traffic_sign=DE:240` or `DE:241-30`, or `bicycle=yes` with `traffic_sign=DE:239,1022-10`.
- Path without `segregated`: `segregated=no` or `yes`.
- Under construction: `highway=cycleway` and the sign once it is built; otherwise "Ignorieren".
- Link (`cycleway=link`): a real link stays as it is and the mapper clicks "Ignorieren"; how links enter the network is a question for the processing. A link that is a cycleway of its own loses `cycleway=link` and gets the sign.

When photos, aerial image and infra3D do not settle it, the mapper clicks "Ignorieren". At the end the ignored tasks are downloaded from the "⋯" menu of the list and attached to the ticket.

Only 2 tasks have Mapillary images (from TILDA); the description points to infra3D and aerial images.

## How it was made

Generated on 2026-12-13 (checked again in the evening: same list) from Datensatz B and C of the evening run of 2026-12-13 on the Radvorrangnetz (`processing/output/snapping_converted_bikelanes_ren.fgb`, `aggregated_rvn_final_ren.gpkg`), the TILDA export of 2026-12-13 (`processing/data-raw-tilda/bikelanes.fgb`, geometry and Mapillary images) and the current OSM tags from the OSM API, run from the repository root:

```bash
.venv/bin/python -I osm-cleanup/fuehrung-2026-12/scripts/build_maid.py processing osm-cleanup/fuehrung-2026-12/maid
```

Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs, so Maid keeps the progress when a regenerated list is loaded. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA and the OSM API | ODbL, © OpenStreetMap contributors |
| Mapillary images | CC BY-SA 4.0, © Mapillary |
