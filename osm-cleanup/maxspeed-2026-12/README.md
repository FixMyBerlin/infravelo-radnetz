# Speed limits on carriageways of the Radvorrangnetz against the Senate (Berlin, December 2026)

A MAID task list: streets of the Radvorrangnetz where cycling rides in mixed traffic and OSM differs from the speed limit the Senate ordered: the permanent `maxspeed` (or OSM has no value), or the timed `maxspeed:conditional`. A human looks at the Mapillary images and picks the value that is right.

Four packages of neighbouring districts, one list each, and a fifth list for what has to be checked again. The mapper finished packages 1 and 2 on 2026-12-28; their files stay as they were published on 2026-12-22 (862 tasks in all four). Lists 3 to 5 are from the OSM data of 2026-12-28. The first version of 2026-12-13 had 896 tasks in two packages.

| List (`list_id` = file name) | Districts | Tasks | Estimate |
| --- | --- | ---: | ---: |
| `maid/rvn-maxspeed-2026-12-1.json` | Treptow-Köpenick, Marzahn-Hellersdorf, Lichtenberg | 210 (14.8 km): 148 speed, 62 timed | ~9.6 h |
| `maid/rvn-maxspeed-2026-12-2.json` | Friedrichshain-Kreuzberg, Mitte | 206 (7.7 km): 183 speed, 23 timed | ~8.2 h |
| `maid/rvn-maxspeed-2026-12-3.json` | Pankow, Reinickendorf, Spandau | 246 (15.6 km) | ~10.9 h |
| `maid/rvn-maxspeed-2026-12-4.json` | Charlottenburg-Wilmersdorf, Steglitz-Zehlendorf, Tempelhof-Schöneberg, Neukölln | 203 (8.4 km) | ~8.7 h |
| `maid/rvn-maxspeed-2026-12-5.json` | all: tasks to check again (62) and new ways of finished packages (14) | 76 (4.1 km) | ~3.4 h |

## Work packages

All tasks take about 37 hours (90 s with a sign image, 180 s for looking through images without a sign, 120 s for a living street, 360 s without images). Measured: the first 25 tasks took a little over an hour, about 2.6 minutes each and twice the first assumption. A package is about 10 hours, so there are four: two people do one a week each in about half of 20 hours, one person alone would need two a week. The districts were cut on 2026-12-22 where the packages got about the same time. Each task has its district in the property `bezirk`: the Bezirksnummer of Datensatz B over the most length of the way. The cut is fixed (`packageDistricts` in `qa-tools/maxspeed/tasks.ts`): Maid keeps the progress in the browser by `list_id` and `task_id`, so a new run must not move a task. A published way stays in its list, a new way goes to the list of its district, and the id stays `way-<id>`; only a line `nochmal` in `geprueft.csv` changes it, so that the task opens again.

When a package is finished, add its number to `closedPackages`. Its file is no longer written, and what it leaves open goes to list 5, run after run: ways that still differ without evidence („Noch einmal“ in the title) and new ways of its districts. Each task there begins with the reason. Maid's "Next" goes to the nearest open task, so the work runs area by area anyway.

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

Evidence in OSM settles a way without a line in the file, because Maid keeps „Erledigt“ only in the browser of the mapper. One of these tags on the way is enough, when it is new since 2026-12-01 (`qa-tools/maxspeed/check-evidence.ts`):

| Seen on | Tag |
| --- | --- |
| Mapillary, the sign | `source:traffic_sign:mapillary=<image id>` |
| infra3D, the sign | `source:maxspeed=infra3D YYYY-MM` |
| images without a sign of its own on this way, for example inside a zone | `check_date:maxspeed=YYYY-MM` |

`YYYY-MM` is a placeholder for the date of the image, not of the edit: the list does not know it, the mapper sees it. A tag with the placeholder left in does not count.

`source:maxspeed` is free text for the source, like `source:width` („Luftbild 2026“). The kind of limit (`sign`, `DE:zone30`), which often stands there, belongs in `maxspeed:type`; TILDA reads it there and in `zone:maxspeed` too and ignores other text in `source:maxspeed`. The rules are those of Maid (its ADR 0036). `zone:maxspeed` is only needed where a sign with another speed stands inside a zone; elsewhere it may stay as long as it fits. Tags that contradict each other are named in the task, for the mapper to correct. In packages 1 and 2 this rule did not exist yet; ways that were edited themselves or lie in a street with an edit are in `geprueft.csv`.

`ignoriert/` holds the files with the ignored tasks, as the mapper exports them from Maid and attaches them to the ticket, one per package. `maxspeed-tasks` reads every JSON file there: these ways get no task and stay open for a check on site. Ignored does not mean that OSM is right. After the check on site, correct OSM or add the way to `geprueft.csv`; a line there wins over the ignored task.

## Options and tags

A value gets `maxspeed:type` only as far as something backs it or a tagged kind fits the new speed. „Senat stimmt“ removes a kind of limit from `source:maxspeed`, and `maxspeed:type` and `zone:maxspeed` that do not fit the new speed.

| Option | Tags |
| --- | --- |
| „Senat stimmt: <value>“ with an image of the sign | `maxspeed=<value>`, `maxspeed:type=sign` |
| … with an image of a Zone 30 sign only | `maxspeed=30`, `maxspeed:type=DE:zone30` |
| … default 50, nothing ordered, no sign image | `maxspeed=50`, `maxspeed:type=DE:urban` |
| … otherwise | `maxspeed=<value>` only; the option text says to check the sign in infra3D or on site first |
| „OSM stimmt: Art des Limits verschieben“, where `source:maxspeed` names the kind | moves it to `maxspeed:type`, `maxspeed` stays; evidence is still needed |
| „Zeitlich wie Senat: <value>“, where the Senate value can be written exactly in OSM | `maxspeed:conditional=<value>`; on a speed task „Senat stimmt“ sets it too |
| „Kein zeitlicher Wert“, where only OSM has one | removes `maxspeed:conditional`; only when no sign with times is on current images |

- Where OSM only has `maxspeed:forward` or `maxspeed:backward`, the options write that directional key and leave the kind of limit alone.
- A way whose value comes from `highway=living_street` gets no option (62 tasks): the description asks to check the highway type, and the mapper changes it by hand or marks the task done.
- No option writes `check_date:maxspeed`: it holds the month of the image, which only the mapper knows.
- The sign check does not see additional signs with times, so tasks for timed values have no Mapillary verdict: the mapper looks through the images.
- No option writes an image id: the mapper picks the image that shows the sign best in MAID's photo panel and takes its id over as `source:traffic_sign:mapillary`, the key TILDA reads. An image named by the list is often not the best one. So there is no „OSM stimmt“: where OSM is right, the mapper adds evidence (see above) and marks the task done („Erledigt“). Until 2026-12-18 the options wrote the image as `maxspeed:mapillary`, which nothing reads.
- Not clear: „Ignorieren“. The ignored tasks are exported to `ignoriert/` and checked on site.

Each task has up to 20 Mapillary images (`mapillary`): images of the speed signs found within 25 m of the way in the last 24 months first, then images along the way.

## How it was made

First generated on 2026-12-13, again on 2026-12-22 and 2026-12-28 with the OSM data of that day, with [`qa-tools/maxspeed`](../qa-tools/maxspeed/README.md) (method, inputs and numbers there), from the TILDA exports of 2026-12-02 (streets), a minute-updated OSM extract of 2026-12-22 (speed tags, geometry, cut ways), the Senate speed limits, Datensatz B of 2026-12-17 and Mapillary (signs and images up to 2026-11-18, window of 24 months before 2026-12-02). Per point every 50 m along a way, the OSM value is compared with the Senate line on the same Detailnetz edge. Speed signs come from the Mapillary map features (via [vizsim/mapillary_trafficsigns](https://github.com/vizsim/mapillary_trafficsigns) and the Mapillary Graph API).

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
