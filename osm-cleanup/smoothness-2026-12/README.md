# Surface condition of cycleways in the Radvorrangnetz (Berlin, December 2026)

MAID task lists: cycleways and paths of the Radvorrangnetz where OSM has no `smoothness`. For these ways the column `zustand_nach_osm` of Datensatz C is only estimated from `surface` (or taken over from the road). A human looks at the Mapillary images and picks how well one can cycle there.

The numbers in the tables are those of the first list of 2026-12-13; since the updates of 2026-12-29 package 1 has 658 tasks and package 2 has 653 (see "How it was made").

The list is split into packages of neighbouring districts, each about 9 hours of work (estimate below). One package is one MAID list and one GitHub issue.

| Package | List (`list_id`) | Districts | Tasks | Length | Time |
| --- | --- | --- | ---: | ---: | ---: |
| 1 | [`maid/rvn-smoothness-2026-12-1.json`](maid/rvn-smoothness-2026-12-1.json) | Spandau, Charlottenburg-Wilmersdorf, Steglitz-Zehlendorf, Tempelhof-Schöneberg, Neukölln | 724 | 121.0 km | 9.1 h |
| 2 | [`maid/rvn-smoothness-2026-12-2.json`](maid/rvn-smoothness-2026-12-2.json) | Treptow-Köpenick, Marzahn-Hellersdorf, Lichtenberg, Friedrichshain-Kreuzberg, Mitte, Pankow, Reinickendorf | 690 | 102.6 km | 9.0 h |
| | | | 1,414 | 223.6 km | 18.2 h |

The time is about 45 seconds per task with images and 150 seconds without (`qa-tools/lib/estimate.ts`); the lists are long because of the number of ways, not the length. A package of about 12 hours (3 workdays of 4 hours) was the aim; 18 hours in all give two packages of about 9 hours. Measure the time of the first 50 tasks and correct the estimate.

## Selection

- OSM ways of the Radvorrangnetz where cycling runs on a track beside the road (Hochbordradweg), a two-way track (Zweirichtungsradweg) or another path (Sonstige Wege: shared foot and cycle paths, footways where cycling is allowed, paths through parks and squares). The kind of way comes from Datensatz C (edge direction) and Datensatz B (segment); both have to be one of these three. Crossings are left out.
- The way has no own `smoothness` tag. TILDA only has a value estimated from `surface` (for example `paving_stones` gives `intermediate`) or taken over from the road; the description names it and where it comes from.
- One task per OSM way and side (`task_id` `way-<id>`, or `way-<id>-cycleway-left` for a cycleway mapped on the road line).
- Every way gets a task, asphalt too. Each edge direction of these kinds in Datensatz C without a tagged `smoothness` (1,161, 186.5 km) has at least one task.
- Order inside a package: surfaces that are often uneven first (paving stones, concrete, sett, unpaved, other non-asphalt), then ways without `surface`, then asphalt. Inside a group ways with images first.

| Surface | Package 1 | Package 2 | Tasks |
| --- | ---: | ---: | ---: |
| Pflaster (`paving_stones`, `sett`, …) | 554 | 476 | 1,030 |
| Beton | 2 | 54 | 56 |
| ungebunden | 20 | 17 | 37 |
| other | 6 | 3 | 9 |
| no `surface` | 5 | 8 | 13 |
| Asphalt | 137 | 132 | 269 |

The property `gruppe` holds the group (`prone`, `unknown`, `asphalt`), `bezirk` the district number.

## Options and tags

Four buttons, each with a short German text:

| Option | Tags |
| --- | --- |
| Gut | `smoothness=good` |
| Mittel | `smoothness=intermediate` |
| Schlecht | `smoothness=bad` |
| Sehr schlecht | `smoothness=very_bad` |

- A way that holds a cycleway and a footway side by side (`segregated=yes` or a `cycleway:surface` tag in OSM) gets `cycleway:smoothness` instead; only the cycleway is rated. TILDA reads it before `smoothness`.
- For a cycleway mapped on the road line the key carries the side: `cycleway:left:smoothness` (the same for `sidewalk:`). The description names the side also by compass ("Südseite").
- No `:mapillary` tag: the mapper adds the image that shows the surface by hand.
- No `check_date`: MAID has no placeholder for the day of the answer.
- Wrong `surface`: fix it by hand before the rating. Not to be seen: skip the task.

Each task has up to 20 Mapillary images spread along the way (one per 30 m piece first, last 24 months first, photos before panoramas). 17 tasks have none; their description points to infra3D. 514 tasks are a cycleway mapped on the road line. The overview of example images per value is linked in every task: [osm-surface-smoothness-tagging](https://osm-editor-kit.github.io/osm-surface-smoothness-tagging/).

## How it was made

Generated on 2026-12-13 with [`qa-tools/smoothness/tasks.ts`](../qa-tools/smoothness/tasks.ts) (how it works: [`qa-tools/smoothness/README.md`](../qa-tools/smoothness/README.md)), from the TILDA export of 2026-12-13 (OSM), Datensatz B and C of 2026-12-13 (`processing/output/`) and Mapillary images (Graph API, window of 24 months before 2026-12-13).

```bash
cd osm-cleanup/qa-tools
bun run smoothness-tasks --refresh
```

On 2026-12-17 the tags and descriptions of the same tasks were rewritten (`cycleway:smoothness` on divided ways, no `:mapillary` tags); ways, images and order did not change.

24 divided ways were answered before that with `smoothness`. Their tasks are replaced by `way-<id>-umtragen` with one button that moves the value (and `smoothness:mapillary`, where set) to `cycleway:smoothness`. All other `task_id`s are the same, so MAID keeps their status.

On 2026-12-29 the lists were compared with live OSM data and Datensatz B and C of 2026-12-28 and patched in place (tasks with an unchanged `task_id` keep their status):

| Change | Package 1 | Package 2 | Tasks |
| --- | ---: | ---: | ---: |
| Divided ways answered with `smoothness` in the meantime, now `way-<id>-umtragen` | 29 | 71 | 100 |
| Taken out: the cycleway is now drawn as its own line (`cycleway:<side>=separate`) and the task was still open | 42 | 17 | 59 |
| New ways of the Radvorrangnetz without a value (4.9 km) | 16 | 39 | 55 |
| Tasks in the list | 698 | 712 | 1,410 |

Later that day 107 of the open `way-<id>-umtragen` tasks (43 and 64) were taken out again: `smoothness` on the whole way is right as long as cycleway and footway are about equally good, and TILDA reads it. Only the ways where `cycleway:surface` and `footway:surface` differ keep the task (8 open). That left 655 and 648 tasks. New ratings on divided ways still write `cycleway:smoothness`.

The last run of that day, with Datensatz B and C and the TILDA export of 2026-12-29, added 8 ways (3 and 5): 658 and 653 tasks, 1,311 in all.

Check each list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). A new run updates these files: every task stays in its list with its `task_id`, so Maid keeps the progress. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA | ODbL, © OpenStreetMap contributors |
| Mapillary images | CC BY-SA 4.0, © Mapillary |

Whoever passes on the list names "© Mapillary".
