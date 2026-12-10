# Surface condition of cycleways in the Radvorrangnetz (Berlin, December 2026)

A MAID task list: cycleways and paths of the Radvorrangnetz where OSM has no `smoothness`. A human looks at the Mapillary images and picks how well one can cycle there.

| List | Tasks |
| --- | ---: |
| `maid/rvn-smoothness-2026-12.json` (`list_id` `rvn-smoothness-2026-12`) | 1,206 (188.8 km) |

## Selection

- OSM ways of the Radvorrangnetz where cycling runs on a track beside the road (Hochbordradweg), a two-way track (Zweirichtungsradweg) or another path (Sonstige Wege: shared foot and cycle paths, footways where cycling is allowed, paths through parks and squares). The kind of way comes from Datensatz C (edge direction) and Datensatz B (segment); both have to be one of these three. Crossings are left out.
- The way has no own `smoothness` tag. TILDA only has a value estimated from `surface` (for example `paving_stones` gives `intermediate`) or taken over from the road; the description names it and where it comes from.
- One task per OSM way and side (`task_id` `way-<id>`, or `way-<id>-cycleway-left` for a cycleway mapped on the road line).
- Order: surfaces that are often uneven first (paving stones, concrete, sett, unpaved, other non-asphalt: 1,153 tasks), then ways without `surface` (17), then a sample of 10 % of the asphalt ways per district (36 of 304), the same ways on every run. Inside a group ways with images first.

| Surface | Tasks |
| --- | ---: |
| Pflaster (`paving_stones`, `sett`, …) | 1,047 |
| Beton | 55 |
| ungebunden | 42 |
| other | 9 |
| no `surface` | 17 |
| Asphalt (sample) | 36 |

The property `gruppe` holds the group (`prone`, `unknown`, `asphalt`), `bezirk` the district number.

## Options and tags

Four buttons, each with a short German text:

| Option | Tags |
| --- | --- |
| Gut | `smoothness=good` |
| Mittel | `smoothness=intermediate` |
| Schlecht | `smoothness=bad` |
| Sehr schlecht | `smoothness=very_bad` |

- Each option also writes `smoothness:mapillary=<image id>`, the newest image of the task.
- For a cycleway mapped on the road line both keys carry the side: `cycleway:left:smoothness`, `cycleway:left:smoothness:mapillary` (the same for `sidewalk:`). The image is then one taken on that side of the road; when none is known, the `:mapillary` tag is left out. The description names the side also by compass ("Südseite").
- No `check_date`: MAID has no placeholder for the day of the answer.
- Wrong `surface`: fix it by hand before the rating. Not to be seen: skip the task.

Each task has up to 20 Mapillary images spread along the way (one per 30 m piece first, last 24 months first, photos before panoramas). 17 tasks have none; their description points to infra3D. 450 tasks are a cycleway mapped on the road line. The overview of example images per value is linked in every task: [osm-surface-smoothness-tagging](https://osm-editor-kit.github.io/osm-surface-smoothness-tagging/).

## How it was made

Generated on 2026-12-07 with [`qa-tools/smoothness/tasks.ts`](../qa-tools/smoothness/tasks.ts) (how it works: [`qa-tools/smoothness/README.md`](../qa-tools/smoothness/README.md)), from the TILDA export of 2026-12-02 (OSM), Datensatz B and C of 2026-12-03 (`processing/output/`) and Mapillary images (Graph API, window of 24 months before 2026-12-02).

```bash
cd osm-cleanup/qa-tools
bun run smoothness-tasks --as-of=2026-12-02
```

Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs, so Maid keeps the progress when a regenerated list is loaded. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA | ODbL, © OpenStreetMap contributors |
| Mapillary images | CC BY-SA 4.0, © Mapillary |

Whoever passes on the list names "© Mapillary".
