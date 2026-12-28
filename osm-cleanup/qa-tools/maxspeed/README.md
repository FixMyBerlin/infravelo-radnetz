# maxspeed against the Senate speed limits

Compares OSM `maxspeed` and `maxspeed:conditional` (via TILDA) on carriageways and bicycle roads along the REN+ network with the speed limits ordered by the Senate, looks for speed signs on Mapillary, and builds the MAID task lists `osm-cleanup/maxspeed-2026-12/maid/rvn-maxspeed-2026-12-<n>.json`, one per package of about 10 hours (README of the list: `osm-cleanup/maxspeed-2026-12/README.md`). Output columns, values and the MAID texts are German: they are read by mappers in Berlin.

```bash
cd osm-cleanup/qa-tools
bun run maxspeed-osm                  # speed tags, geometry and cut ways from ~/Development/_osm-pbfs/berlin-latest.osm.pbf
bun run maxspeed                      # comparison; inputs are reused when they are already there
bun run maxspeed --refresh            # load routing, roads, Senate data, Detailnetz, vizsim and the Mapillary cache again
bun run maxspeed --no-mapillary-api   # vizsim file only, no direction check through the API
bun run maxspeed --no-mapillary       # skip Mapillary
bun run maxspeed --no-classify        # plain comparison without `richtungsbezogen` and `zeitlich_begrenzt`
bun run maxspeed --base               # the state of the TILDA exports, without the extract
bun run maxspeed --as-of=2026-12-02   # date for the 24-month window of the signs (default: today)
bun run maxspeed-tasks --as-of=2026-12-02   # task list from the comparison
# check the list in the Maid repository (absolute path)
bun run tasks-check /path/to/infravelo-radnetz/osm-cleanup/maxspeed-2026-12/maid/rvn-maxspeed-2026-12-1.json
```

## Inputs

All inputs end up in `maxspeed/data/` (not versioned). A file that is already there is used as it is, so a file placed there by hand pins an input. `data/sources.json` records where each loaded file came from. Keys in `osm-cleanup/qa-tools/.env`.

| File                                                  | Source                                                                                |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `ren-netz.gpkg`                                       | copy of `ren-network/output/ren_netz.gpkg`                                            |
| `tilda-roads.fgb`                                     | TILDA export `roads` for Berlin (`ATLAS_API_KEY_PRODUCTION`)                          |
| `senat-maxspeed.geojson`                              | WFS `tempolimits:hoechstgeschwindigkeit` of the Senate                                |
| `routing.gpkg`                                        | TILDA routing network of the region infravelo (same key)                              |
| `detailnetz.fgb`                                      | newest `Berlin Straßenabschnitte Detailnetz <date>.fgb` in `data/` of this repository |
| `vizsim/mapillary_traffic-signs_DE-BE_latest.parquet` | [vizsim/mapillary_trafficsigns](https://github.com/vizsim/mapillary_trafficsigns)     |
| `mapillary/`                                          | cache of the Graph API `map_features` (`MAPILLARY_TOKEN`), one JSON file per tile     |

The task list also reads Datensatz B (`processing/output/snapping_converted_bikelanes.geojson.gz`) in place.

`tilda-roads.fgb` must be an export from before 2026-12-07. Since tilda-geo 614addd72 the export's `maxspeed` is the day speed on workdays (timed values included) and the raw `osm_maxspeed_*` columns are gone; comparing that with the Senate's permanent limit gives false deviations. `run.ts` refuses such an export. Before loading a new one, switch the comparison to the raw tags (from OSM or a new TILDA column).

### Newer OSM data (`update-osm.ts`)

`maxspeed-osm` brings the two TILDA exports to the state of a local OSM extract (`--pbf=`, by default `berlin-latest.osm.pbf` in the shared PBF folder; update it to the minute first). It writes `tilda-roads-current.fgb`, `routing-current.fgb` and `osm-current.json` to `data/`; `run.ts` and `tasks.ts` read them when they are there.

- `osm-speed.ts` derives the permanent speed from the raw tags as TILDA did before 2026-12-07. Checked with the extract of 2026-12-01 against the export of 2026-12-02 (108,257 streets): the only difference is 567 pedestrian zones, which are not compared.
- A way that mappers cut off an older one is found by its nodes (`--old-pbf=`, the extract closest to the exports). Datensatz B does not name it, so it takes the network, district and type of cycle route of the older way.
- Streets that were deleted or are now under construction, service roads or pedestrian zones leave the comparison.

## Comparison (`run.ts`)

1. Compared are carriageways (`source_table = roads`, without `service*`, `pedestrian*`, `track*`) and bicycle roads of the routing network, without `lifecycle`. `maxspeed`, `maxspeed_source` and the directional and conditional values come from the roads export (joined by `source_id`).
2. Ways of the network: the ways Datensatz B of the REN+ names (`tilda_id`, `tilda_ids`; `lib/network.ts`), with the attributes of B with the most length on the way (prefix `netz_`).
3. One point every 50 m, in the middle of each piece.
4. Per point the nearest Detailnetz edge within 20 m that is turned by at most 30 degrees, and the Senate lines within 20 m, also at most 30 degrees turned. A Senate line that has an `elem_nr` belongs to the Detailnetz edge with the same `element_nr` (sanity distance 15 m, `senatElemMaxM`); the Senate draws it a few metres beside the edge. Only Senate lines without `elem_nr` are matched by distance: at most 4 m farther away than the edge (`senatExtraM`). Without a permanent Senate line the Senate value is 50.
5. Status per point:

| `status`            | Meaning                                                                                                                                                                                 |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `gleich`            | `maxspeed` or a directional value is one of the Senate values (walking speed 3/5/7 counts as 7)                                                                                         |
| `abweichend`        | no match                                                                                                                                                                                |
| `osm_fehlt`         | no OSM value; goes to the check list like a deviation                                                                                                                                   |
| `kein_detailnetz`   | no Detailnetz edge in reach, nothing to compare                                                                                                                                         |
| `richtungsbezogen`  | OSM and the Senate share a value, but at least one of them has several (Senate per direction, or OSM `maxspeed:forward/backward`) and the sets differ: they agree in one direction only |
| `zeitlich_begrenzt` | a deviation that only comes from `maxspeed:conditional`                                                                                                                                 |

The last two are not errors. They stay out of `abweichungen.*`; `erfassung.*` lists them with the reason.

6. Consecutive points of one way with the same status and values form a section (a section reaches 25 m beyond its first and last point).
7. Mapillary for the sections in `abweichungen`: speed signs (limit, zone, living street, their ends) within 25 m, seen within the last 24 months. The vizsim file covers all sections. The API with `aligned_direction` (sign at most 45 degrees from the road) only replaces the result where the direction can decide: conflicting signs, and one-way roads.

`mapillary_urteil`: `stuetzt_osm`, `stuetzt_senat`, `beide_werte`, `anderer_wert`, `keine_schilder`. A missing sign proves nothing, and a supporting sign is a hint, not proof.

Output in `data/output/`: `abweichungen.csv|geojson` (deviating sections with the Mapillary verdict), `erfassung.csv|geojson`, `punkte.geojson` (all sample points with status), `mapillary_schilder.geojson`, `statistik.json`. `abweichungen.*` has `abstand_median_m`: the median distance of the points of the way to the Detailnetz edges they matched.

## Task list (`tasks.ts`)

What goes in:

- Only ways in mixed traffic: a segment of Datensatz B with `fuehr` „Mischverkehr mit motorisiertem Verkehr“ names the way in `tilda_id` or `tilda_ids` (`mixedTrafficWays()`). Only there the speed of the road is the speed cycling rides with. Fahrradstraßen (always 30), bus lanes, lanes and everything beside the carriageway are left out.
- Speed tasks (`art` `tempo`): sections of `abweichungen` in the Radvorrangnetz on the carriageway (`art` `fahrbahn`), with `status` `abweichend` or `osm_fehlt` ("Tempo fehlt in OSM").
- Timed values: per way the pair of OSM and Senate `maxspeed:conditional` that most of its points (Radvorrangnetz, carriageway, on a Detailnetz edge) have (`wayCondition()`). When that pair is `nur_senat`, `nur_osm`, `zeit_abweichend` or `wert_abweichend`, a speed task also asks for the timed value, and a way without a speed task gets a task of its own (`art` `nur_zeitlich`, title "Zeitliches Tempo prüfen"). Conditions are compared after normalising blanks, day names and times (`normCondition()`), so `Mo-Fr06:00-18:00` and `Mo-Fr 06:00-18:00` agree. The property `zeitlich` names the status.
- One task per OSM way, `task_id` `way-<id>`. Sections of one way are merged; when their value pairs differ, the pair with the most length counts and the description says so.
- Not a task: a way whose points have a median distance of more than 10 m (`farFromEdgeM`) to the Detailnetz edge they matched, when the Senate side is the implicit 50. That is usually the second carriageway of a dual road that is not in the Detailnetz and took the edge, and the 50, of the main one.
- Order: speed tasks before tasks for timed values only; then Mapillary verdict (`stuetzt_senat`, `beide_werte`, `anderer_wert`, `stuetzt_osm`, then `keine_schilder`), inside ways with images before ways without, then by length, longest first.
- `assertPublic()` stops the run when the list contains one of `privateWords`.

Options. The rules for the kind of limit are in `limit-kind.ts`, after Maid (its ADR 0036). A value gets `maxspeed:type` only as far as something backs it or a tagged kind fits the new speed; old kinds that do not fit go:

- an image of a sign with that value: `maxspeed=<value>`, `maxspeed:type=sign`; the option text names the newest such image;
- a value that only a Zone 30 sign backs: `maxspeed:type=DE:zone30` instead of `sign`;
- the implicit 50 (the Senate ordered nothing) without a sign image: `maxspeed=50` and `maxspeed:type=DE:urban`;
- otherwise only `maxspeed=<value>`, and the option text says that the sign has to be checked in infra3D or on site.

„OSM stimmt: Art des Limits verschieben“ frees `source:maxspeed` for the source and changes no speed. No option writes an image id: the mapper picks the best image in Maid and takes its id over as `source:traffic_sign:mapillary` (TILDA reads that key). So no option settles that OSM is right: where OSM is right, the mapper adds evidence (image, infra3D month or `check_date:maxspeed`, read by `check-evidence.ts`) and marks the task done. Where only `maxspeed:forward` or `maxspeed:backward` is tagged, the options set that directional tag. A living street (walking speed from `highway=living_street`) gets no option; the text asks to check the highway type. Timed values: "Zeitlich wie Senat" sets `maxspeed:conditional` to the Senate value, offered only where that value has an exact OSM form (`isOsmCondition()`); on a speed task "Senat stimmt" writes it too. Where only OSM has a timed value, "Kein zeitlicher Wert" removes `maxspeed:conditional` (Maid `remove`); the text says to pick it only when no sign with times is on current images. The sign check does not see additional signs (Zusatzzeichen), so tasks for timed values have no verdict and the mapper looks through the images. No `check_date`: Maid has no placeholder for the day the mapper answers. "Unklar" is not an option: the mapper ignores the task; ignored tasks are exported and checked on site. `source:traffic_sign:mapillary` is the key TILDA reads for the image of a sign; until 2026-12-18 the options wrote `maxspeed:mapillary`, which nothing reads.

Images (`mapillary`, at most 20): `mapillary_ids` in the comparison output are Mapillary map feature ids (signs), not image ids. The images that saw a sign come from the Graph API (`/<feature id>?fields=images{id,captured_at}`), cached per feature in `data/mapillary-images/` (fetched again after 90 days). Per way up to 6 sign features (one for the Senate value, one for the OSM value, then the newest) with their 3 newest images each, newest first. The slots that are left are filled with images along the way (Graph API `GET /images` with `bbox`, within 15 m of the way, in pieces of about 30 m, the last 24 months first, photos before panoramas; cache in `data/mapillary-coverage/`), then with the image ids that TILDA has for the way.

Time estimate (`estimateKinds`, in `data/output/rvn-maxspeed-2026-12.statistik.json`): 90 s for a task with a sign image, 180 s for looking through images without a sign (also every task for timed values only), 360 s without images (infra3D), 120 s for a living street. The first assumption was half of that; the first 25 tasks took about 2.6 minutes each.

## Run of 2026-12-22, new OSM data

OSM data until 2026-12-22 09:25 UTC, Datensatz B of 2026-12-17, the other inputs as before. **862 tasks** (46 km) instead of 896: 36 ways left the list, 2 are new. 20 of the 36 are in `geprueft.csv` as `osm_stimmt`, 15 agree with the Senate after an edit, one short piece of Landsberger Allee no longer reaches a Detailnetz edge. New are a piece cut off Bruno-Bürgel-Weg and, through the new Datensatz B, a piece of Kladower Damm. 3 ways are to be checked again. Time: about 37 hours in four packages (9.6, 8.2, 10.6 and 8.7).

## Run of 2026-12-13, ways from Datensatz B

Same inputs as below, but the comparison ran again with the ways of the network taken from Datensatz B of the REN+ (`lib/network.ts`) instead of the buffer around `ren_netz.gpkg` with 20 m minimum length: 24,938 carriageway ways, 42,137 points, 2,587 deviating sections. **897 tasks** (48.5 km): 620 speed, 277 timed values only; 522 of the 523 earlier tasks stay, 375 are new (mostly short ways at junctions that the 20 m rule had left out). 887 tasks have images, 247 images of a sign; 62 living streets without options; 32 ways left out far from the Detailnetz edge. Time: about 19.3 hours by task. Two Mapillary boxes did not answer; a new run fills them from the API.

The second run of `maxspeed-tasks` (with Datensatz B of 2026-12-13 21:36) has 896 tasks: Buntzelstraße (way 1573763461) is now a Radfahrstreifen in B. They are split into two packages of neighbouring districts (`cutRing()` in `lib/packages.ts`): 451 tasks, about 9.6 hours (Treptow-Köpenick to Mitte), and 445 tasks, about 9.7 hours (Pankow to Neukölln). Two Mapillary boxes still did not answer (HTTP 500).

## Run of 2026-12-13 (buffer selection, replaced)

Inputs: TILDA roads (before the new `maxspeed`), Senate data and REN+ network of 2026-12-02, TILDA routing export of 2026-12-02, Detailnetz 2026-10-06, Datensatz B of 2026-12-13, vizsim and Mapillary caches of 2026-11-18, `--as-of=2026-12-02`. Only `maxspeed-tasks` ran again; the comparison is the one of 2026-12-09.

|                                                                                |              Ways |
| ------------------------------------------------------------------------------ | ----------------: |
| Sections in the Radvorrangnetz on the carriageway, `abweichend` or `osm_fehlt` |    926 (sections) |
| of these in mixed traffic                                                      |               355 |
| left out: far from the Detailnetz edge, implicit 50                            |                18 |
| Speed tasks                                                                    |               337 |
| Tasks for timed values only                                                    |               186 |
| **Tasks**                                                                      | **523** (38.7 km) |

Speed tasks by verdict: 208 without signs, 63 supporting OSM, 36 supporting the Senate, 25 with both values, 5 other value. Timed values that differ (all tasks): 108 only in OSM, 78 only from the Senate, 7 different times. 518 tasks have images, 130 images of a sign; 40 living streets without options. Time: about 11.3 hours by task (mean 78 s), 9.7 hours by length at 4 km per hour. Against the run of 2026-12-09 the new Datensatz B (other `fuehr` on some edges) took 12 ways out and brought 11 in.

Check against the Kantenrichtungen of `processing/output/aggregated_rvn_final_ren.gpkg` (2026-12-13) in the Radvorrangnetz with `fuehr` „Mischverkehr mit motorisiertem Verkehr“ and no `tempolimit_nach_osm`: 68 Kantenrichtungen (34 Kanten, 8.9 km). Their OSM ways are

- in the list: 8 (Neukirchstraße, Am Bahnhof Grunewald);
- service roads: 50 (7.4 km), not compared (see Open questions);
- under construction (`lifecycle`): 6 (Friedrich-List-Ufer, Dunckerbrücke, one Kante at Alexanderplatz), not compared;
- pedestrian zones: 4 (Dresdener Straße), not compared.

So no carriageway without a speed value is missing from the list.

## Maid view

A task file cannot switch layers, photos or the background. Maid's URL parameters can, so `bun run serve` prints a link with this view: lens `maxspeed`, background `Berlin-2026` without overlays, everything but the streets hidden or read-only (`filters`), the Radvorrangnetz as a data layer (`data`), Mapillary on the map with the sign dots (`photo_overlay=mapillary,mapillary-signs`), photos of the last 24 months, photos and panoramas, changeset `comment=Höchstgeschwindigkeit mit Mapillary-Bildern geprüft #fmc-nebennetz` and `source=mapillary`. Maid's "Next" goes to the nearest open task, so the order of the file does not decide the route on the map.

## Open questions

- Service roads and pedestrian zones are not compared (`roadExcludePrefixes`): the Senate rarely orders a limit there, and checking the few signs would cost much for little.
- The Mapillary caches are from 2026-11-18; deleting `data/mapillary-coverage/` loads newer images again (hours of API requests).

## Code

| File                                                     | Purpose                                                             |
| -------------------------------------------------------- | ------------------------------------------------------------------- |
| `run.ts`                                                 | comparison, entry point                                             |
| `spatial.ts`                                             | DuckDB spatial SQL: lines, ways, points, nearest edge, angle filter |
| `compare.ts`, `classify.ts`, `speed.ts`, `conditions.ts` | status logic, with tests                                            |
| `segments.ts`                                            | joins points to sections                                            |
| `evidence.ts`, `mapillary.ts`                            | signs: vizsim file, API with cache, verdict                         |
| `tasks.ts`                                               | MAID task list                                                      |
| `params.ts`                                              | parameters                                                          |
| `update-osm.ts`, `osm-speed.ts`, `current.ts`            | newer OSM data from a local extract                                 |
| `reviews.ts`                                             | checked ways (`maxspeed-2026-12/geprueft.csv`)                      |

Mapillary: CC BY-SA 4.0, "© Mapillary". Senate data: dl-de/zero-2.0. OSM/TILDA: ODbL.
