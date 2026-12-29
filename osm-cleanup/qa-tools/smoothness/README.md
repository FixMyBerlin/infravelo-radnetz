# smoothness: surface condition of cycleways

Two scripts on the surface and smoothness of the OSM ways of the network. The list and what it asks of the mapper: [`../../smoothness-2026-12/README.md`](../../smoothness-2026-12/README.md).

```bash
cd osm-cleanup/qa-tools
bun run smoothness-tasks --refresh            # updates the MAID lists ../smoothness-2026-12/maid/rvn-smoothness-2026-12-<n>.json
bun run smoothness                            # coverage of surface and smoothness along the REN+ network
bun run serve                                 # serves the lists and prints the Maid links
```

Inputs in `data/` (not versioned): `tilda-bikelanes.fgb`, `tilda-roads.fgb`, `tilda-roadsPathClasses.fgb` (TILDA export, loaded when missing, `--refresh` loads them again) and the Mapillary caches. Datensatz B and C are read in place from `processing/output/` (`inputs.ts`).

## Task list (`tasks.ts`)

What goes in (`segments.ts`):

- Segments of Datensatz B (the snapped segments with their TILDA way, `tilda_id`) on edge directions of Datensatz C whose `fuehr` (with `verkehrsri`) is a track, a two-way track or another path: Hochbordradweg (`Radweg`), Zweirichtungsradweg (`Radweg`, `Radfahrstreifen` or `Geschützter Radfahrstreifen` in both directions), Sonstige Wege (`Gemeinsamer Geh- und Radweg`, `Gehweg mit Zusatzzeichen`, `Fußgängerzone`, `Sonstige Wege`). The segment's own `fuehr` has to be one of these as well; crossings (`Kreuzungsweg`) are left out (`cyclewayType()`).
- Ways whose TILDA row has no own `smoothness` (`smoothness_source` is not `tag` or `tag_normalized`). The row comes from the TILDA table that the segment was matched from (`data_source`).
- One task per OSM way and side. A `tilda_id` like `way/123/cycleway/left` is a cycleway mapped on the road: the task selects the road `way/123` and the options write `cycleway:left:smoothness` (TILDA reads `cycleway:<side>:`, `cycleway:both:` and `cycleway:` keys, `sidewalk:` the same way). `task_id` is `way-<id>` or `way-<id>-cycleway-left`.
- Order: all ways with a surface that is often uneven (paving stones, concrete, sett, cobblestone, unpaved, other non-asphalt), then ways without `surface`, then the asphalt ways. Inside a group ways with images come first, then by surface and id.
- Packages (`lib/packages.ts`, shared with maxspeed): the time estimate (`lib/estimate.ts`, 45 s per task with images, 150 s without) is summed per district (`Bezirksnummer` of the edge, the longest one of the way). The districts lie in a ring of neighbours (Spandau, Charlottenburg-Wilmersdorf, Steglitz-Zehlendorf, … Pankow, Reinickendorf); the ring is cut into runs so that each package has about 12 hours (`packageHours`) and the longest one as few as possible. One MAID file per package, `list_id` `rvn-smoothness-2026-12-<n>`. Only the first run cuts packages, see below.
- Description: kind of way, OSM `surface`, the value TILDA estimated and where it comes from, the side of the road (also by compass, "Südseite"), the link to the [overview of surface and smoothness images](https://osm-editor-kit.github.io/osm-surface-smoothness-tagging/).
- Options `smoothness` good / intermediate / bad / very_bad. A way that holds a cycleway and a footway side by side (`isDivided()`: `segregated=yes` or `cycleway:surface`) gets `cycleway:smoothness`; a side cycleway gets the side key. The TILDA export has neither tag and its category is no substitute (it counts a cycleway line of its own as segregated too), so the tags come from the OSM API (`lib/osm-tags.ts`). No `:mapillary` tag, the mapper adds it by hand. No `check_date`: Maid has no placeholder for the day the mapper answers.

### A new run updates the lists (`merge.ts`)

Maid keeps "done" and "ignored" per `list_id` and `task_id`. So a new run reads the lists that are out and changes only what has to change; file names and list headers stay.

- A task stays in its list, unchanged, also when it is done or when the district or the estimate of its way changes.
- A way that is not in the lists yet and has no value in live OSM is added to the list that has its district, behind the last task of its group.
- An open task goes when the way is deleted or the cycleway is now drawn as its own line (`cycleway:<side>=separate`).
- A divided way answered with `smoothness` counts as done. Only when `cycleway:surface` and `footway:surface` differ, `way-<id>-umtragen` replaces its task: one button moves the value to `cycleway:smoothness`. It needs an id of its own, because the old one is done for the mapper.
- What is done comes from live OSM tags, loaded again on every run. A second run with the same data changes nothing.

`merge.test.ts` checks that no task changes its list or its way.

Images (`mapillary`, at most 20): searched along the way in the Mapillary Graph API (`GET /images` with `bbox`), because the TILDA columns have few. The parameters are `imageParams` in `lib/image-selection.ts`, the choice is `selectImages()` there:

1. The line of the way: the geometry of its TILDA row. For a cycleway mapped on a road it is the centre line of the road from `tilda-roads.fgb`, where the direction is the OSM way's direction.
2. Images within 12 m of the line. The way is cut into pieces of about 30 m (at most 20); each piece gives its newest image, then the rest fills up, new sequences first, then newest.
3. Images of the last 24 months count; older ones only when there are fewer than 5 recent ones.
4. Photos before panoramas.
5. For a cycleway on a road only images of its side of the centre line; images within 1 m of the line count for both sides. The camera position tells the side, which is rough (GPS noise).
6. The ids of the TILDA columns `mapillary`, `mapillary_forward`, `mapillary_backward` only fill what is left (not for a cycleway on a road: those ids have no position).

How the API is used: the ways are covered by cells of 0.00125 degrees; a cell with 2,000 images or a 5xx error is split into four (down to 0.0004 degrees). Every answer is stored in `data/mapillary-coverage/`, so a second run makes no request. Requests run six at a time, at most four per second; after six failed boxes in a row the run keeps what it has and writes the list with a warning. Running it again loads the rest. `--as-of=` sets the day for the 24 months (default: today).

Time per task (`estimateKinds`): 45 s with images, 150 s without (infra3D). Measure the first 50 tasks.

`data/surfaceai.csv` (optional, `way_id,value,confidence`) adds a SurfaceAI suggestion to the description and sorts by its confidence. The experiment is stopped: [`surfaceai/README.md`](surfaceai/README.md).

## Coverage of surface and smoothness (`run.ts`)

For all OSM ways along the REN+ network: whether `surface` and `smoothness` are missing and whether TILDA took them from OSM, from the road, or only derived them. Output columns and values are German.

1. All ways of the three TILDA tables; a way in several tables counts once (bikelanes before roads before roadsPathClasses).
2. Ways of the network: the ways Datensatz B of the REN+ names (`tilda_id`, `tilda_ids`; `lib/network.ts`). Every way gets the attributes of B with the most length on it, prefix `netz_`.
3. Origin (`origin.ts`) per value: `osm`, `von_strasse`, `abgeleitet`, `von_strasse_abgeleitet`, `fehlt`, `unbekannt`; traffic light `ampel`: `gruen` (both on the way), `blau` (one from the road), `gelb` (smoothness missing or derived), `rot` (surface missing).

Output in `data/output/`: `wege.geojson`, `smoothness_aus_surface.geojson` and `statistik.json` (km per traffic light, origin, layer, network and district).

## Maid view

A task file cannot set layers, photos or the background; `bun run serve` prints a link with: Mapillary on the map without sign dots, photos of the last 24 months, photos only, the TILDA lens `bike-infrastructure`, changeset `comment=Oberflächenzustand (smoothness) mit Mapillary-Bildern bewertet`, `source=mapillary`.

## Proposals for Maid

1. **Task images in Maid's photo viewer** instead of links to mapillary.com, with a strip to step through them.
2. **Placeholders in option tags**: `{{today}}` for `check_date`, `{{photo}}` for the image open in the viewer.
3. **View in the list header** (`lens`, `photo_overlay`, `photo_type`, `photo_dates`, `bg`), so that a file loaded by hand opens with the same view as the link.
4. **Priority in "Next"**, so that likely-bad surfaces stay first while the route stays short.
5. **Number keys for options** (1 to 4).
