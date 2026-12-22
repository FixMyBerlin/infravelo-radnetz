# Speed limits on carriageways of the Radvorrangnetz against the Senate (Berlin, December 2026)

A MAID task list: streets of the Radvorrangnetz where cycling rides in mixed traffic and OSM differs from the speed limit the Senate ordered: the permanent `maxspeed` (or OSM has no value), or the timed `maxspeed:conditional`. A human looks at the Mapillary images and picks the value that is right.

Four packages of neighbouring districts, one list each: 862 tasks (46 km), 607 for the speed and 255 for timed values only (OSM data of 2026-12-22). The first version of 2026-12-13 had 896 tasks in two packages.

| List (`list_id` = file name) | Districts | Tasks | Estimate |
| --- | --- | ---: | ---: |
| `maid/rvn-maxspeed-2026-12-1.json` | Treptow-Köpenick, Marzahn-Hellersdorf, Lichtenberg | 210 (14.8 km): 148 speed, 62 timed | ~9.6 h |
| `maid/rvn-maxspeed-2026-12-2.json` | Friedrichshain-Kreuzberg, Mitte | 206 (7.7 km): 183 speed, 23 timed | ~8.2 h |
| `maid/rvn-maxspeed-2026-12-3.json` | Pankow, Reinickendorf, Spandau | 241 (15.1 km): 124 speed, 117 timed | ~10.6 h |
| `maid/rvn-maxspeed-2026-12-4.json` | Charlottenburg-Wilmersdorf, Steglitz-Zehlendorf, Tempelhof-Schöneberg, Neukölln | 205 (8.4 km): 152 speed, 53 timed | ~8.7 h |

## Work packages

All tasks take about 37 hours (90 s with a sign image, 180 s for looking through images without a sign, 120 s for a living street, 360 s without images). Measured: the first 25 tasks took a little over an hour, about 2.6 minutes each and twice the first assumption. A package is about 10 hours, so there are four: two people do one a week each in about half of 20 hours, one person alone would need two a week. The ring of districts is cut where the packages get about the same time (`lib/packages.ts`, as for the smoothness list). Each task has its district in the property `bezirk`: the Bezirksnummer of Datensatz B over the most length of the way. List 1 holds Treptow-Köpenick, where the mapping began: Maid keeps the progress by `list_id` and `task_id`. Maid's "Next" goes to the nearest open task, so the work runs area by area anyway.

## Selection

- OSM ways of the Radvorrangnetz on the carriageway (`highway` roads, not service roads, pedestrian zones, footways or tracks). The ways of the network are the ways Datensatz B names (`qa-tools/lib/network.ts`), as in the delivery; until 2026-12-13 a buffer around the REN+ network with a minimum length of 20 m chose them, which left out 375 ways that are now in the list.
- Cycling rides in mixed traffic: a segment of Datensatz B (`processing/output/snapping_converted_bikelanes.geojson.gz`) with the type of cycle route (`fuehr`) „Mischverkehr mit motorisiertem Verkehr“ names the way. Only there the speed of the road is the speed of cycling. Fahrradstraßen (always 30), bus lanes, lanes and paths are left out.
- Speed (property `art` `tempo`): the OSM value differs from the Senate's speed limit along the way, or OSM has no value. Without an ordered limit the Senate side is the urban default of 50. Ways that only differ in one direction are not in the list.
- Timed values (`art` `nur_zeitlich`, title „Zeitliches Tempo prüfen“): `maxspeed:conditional` in OSM and the Senate's timed limit differ along most of the way: only the Senate has one, only OSM has one, or the times or values differ. A speed task with such a difference asks for both. Blanks and spelling of days and times do not count as a difference. The property `zeitlich` names the case.
- Service roads, pedestrian zones and roads under construction are not compared, even where cycling rides there in mixed traffic.
- Left out: ways whose points lie far (median over 10 m) from the Detailnetz edge they were matched to, when the Senate side is only the default 50; these are mostly the second carriageway of a dual road.
- One task per OSM way (`task_id` `way-<id>`). Where a way has sections with different value pairs, the pair with the most length counts and the description says so.
- Order: speed tasks first; among them ways where Mapillary signs back the Senate first, then signs for both values, another value, signs backing OSM, no signs; ways with images before ways without, then longest first.

## Checked ways

`geprueft.csv` holds the ways a mapper has checked and that still differ from the Senate. `osm_stimmt`: a sign backs OSM, so there is no task any more. `nochmal`: something is still open; the way stays a task with the note in front and the id `way-<id>-nochmal`, because Maid would show the old id as done. Add a line after each check, then run `maxspeed-tasks` again.

## Options and tags

A value gets `source:maxspeed` only as far as something backs it.

| Option | Tags |
| --- | --- |
| „Senat stimmt: <value>“ with an image of the sign | `maxspeed=<value>`, `source:maxspeed=sign` |
| … with an image of a Zone 30 sign only | `maxspeed=30`, `source:maxspeed=DE:zone30` |
| … default 50, nothing ordered, no sign image | `maxspeed=50`, `source:maxspeed=DE:urban` |
| … otherwise | `maxspeed=<value>` only; the option text says to check the sign in infra3D or on site first |
| „Zeitlich wie Senat: <value>“, where the Senate value can be written exactly in OSM | `maxspeed:conditional=<value>`; on a speed task „Senat stimmt“ sets it too |
| „Kein zeitlicher Wert“, where only OSM has one | removes `maxspeed:conditional`; only when no sign with times is on current images |

- Where OSM only has `maxspeed:forward` or `maxspeed:backward`, the options write that directional key (and `source:maxspeed:forward` / `:backward`).
- A way whose value comes from `highway=living_street` gets no option (62 tasks): the description asks to check the highway type, and the mapper changes it by hand or marks the task done.
- No `check_date`: MAID has no placeholder for the day of the answer.
- The sign check does not see additional signs with times, so tasks for timed values have no Mapillary verdict: the mapper looks through the images.
- No option writes an image id: the mapper picks the image that shows the sign best in MAID's photo panel and takes its id over as `source:traffic_sign:mapillary`, the key TILDA reads. An image named by the list is often not the best one. So there is no „OSM stimmt“: where OSM is right, the mapper adds the image and marks the task done („Erledigt“). Until 2026-12-18 the options wrote the image as `maxspeed:mapillary`, which nothing reads.
- Not clear: „Ignorieren“. The ignored tasks are exported and checked on site.

Each task has up to 20 Mapillary images (`mapillary`): images of the speed signs found within 25 m of the way in the last 24 months first, then images along the way.

## How it was made

First generated on 2026-12-13, again on 2026-12-22 with the OSM data of that day, with [`qa-tools/maxspeed`](../qa-tools/maxspeed/README.md) (method, inputs and numbers there), from the TILDA exports of 2026-12-02 (streets), a minute-updated OSM extract of 2026-12-22 (speed tags, geometry, cut ways), the Senate speed limits, Datensatz B of 2026-12-17 and Mapillary (signs and images up to 2026-11-18, window of 24 months before 2026-12-02). Per point every 50 m along a way, the OSM value is compared with the Senate line on the same Detailnetz edge. Speed signs come from the Mapillary map features (via [vizsim/mapillary_trafficsigns](https://github.com/vizsim/mapillary_trafficsigns) and the Mapillary Graph API).

```bash
cd osm-cleanup/qa-tools
bun run maxspeed-osm                        # OSM state of the local extract berlin-latest.osm.pbf
bun run maxspeed --as-of=2026-12-02
bun run maxspeed-tasks --as-of=2026-12-02   # writes maid/rvn-maxspeed-2026-12-<n>.json
```

Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs, so Maid keeps the progress when a regenerated list is loaded. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA | ODbL, © OpenStreetMap contributors |
| Senate speed limits (Geoportal Berlin, WFS `tempolimits:hoechstgeschwindigkeit`) and Straßenabschnitte Detailnetz | dl-de/zero-2.0 |
| Mapillary images and map features | CC BY-SA 4.0, © Mapillary |

Whoever passes on the list names "© Mapillary".
