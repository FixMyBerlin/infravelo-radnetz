# Ground sett in Berlin (December 2026)

A MAID task list: 39 OSM ways at six places in Berlin where the sett (Kopfsteinpflaster) was ground to make cycling easier. A human looks at Mapillary photos and confirms it way by way; then the way gets a fixed sentence in `description`.

| List | Tasks |
| --- | ---: |
| [`maid/berlin-ground-sett-2026-12.json`](maid/berlin-ground-sett-2026-12.json) (`list_id` `berlin-ground-sett-2026-12`) | 39 (1.9 km) |

## Tagging

```
description=Kopfsteinpflaster geschliffen (<year>)
```

- There is no OSM key for grinding and this list does not invent one. TILDA looks for exactly the words `Kopfsteinpflaster geschliffen`, so the wording must not vary; only the year changes.
- An existing `description` stays and the sentence is appended with `; `. On 2026-12-17 none of the ways had one. An existing `note` is not touched.
- `surface=sett`, `sett:length` and `smoothness` are used as before. Seven ways have no `sett:length` (Corinthstraße and six at Priesterweg): their answers also write it. One way (`way/910870232`) has no `smoothness`.
- No `mapillary=*` or other Mapillary key is written. The only source given to OSM is `mapillary` on the changeset, set by the Maid link (below). The infraVelo pages are for checking and do not go into OSM.

| Answer | Tags |
| --- | --- |
| „Geschliffen (<year>)“ | `description` |
| „Geschliffen (<year>), Großstein“ / „Kleinstein“, only without `sett:length` | `description`, `sett:length=0.15` / `0.1` |
| „Nicht geschliffen“, „Nicht zu erkennen“ | none |

Where only a part is ground, the mapper splits the way and answers for that part. `smoothness` is checked and changed by hand.

## Places

| Place | Ways | Year | Photos from after the works | Source page |
| --- | ---: | --- | ---: | --- |
| Priesterweg | 10 | 2025 (March) | 10 | [infraVelo](https://www.infravelo.de/projekt/pilotprojekt-priesterweg-hans-baluschek-park/), [OSM note 4659483](https://www.openstreetmap.org/note/4659483) |
| Corinthstraße | 1 | 2025 (November) | 1 | [infraVelo](https://www.infravelo.de/projekt/corinthstrasse/) |
| Hufelandstraße | 9 | 2025 for five ways, 2026 or 2025 for four | 9 | [infraVelo](https://www.infravelo.de/projekt/hufelandstrasse/), [OSM note 5010352](https://www.openstreetmap.org/note/5010352) |
| Herrfurthplatz Nord | 8 | 2026 (first half) | 8 | [infraVelo](https://www.infravelo.de/projekt/herrfurthplatz/), [OSM note 5467477](https://www.openstreetmap.org/note/5467477) |
| Grünauer Weg | 3 | 2026 (September, October) | 0 | [infraVelo](https://www.infravelo.de/projekt/gruenauer-weg/), [OSM note 5475630](https://www.openstreetmap.org/note/5475630) |
| Planufer | 8 | 2026 (November, December) | 0 | [infraVelo](https://www.infravelo.de/projekt/projekt-planufer/), [OSM note 5562180](https://www.openstreetmap.org/note/5562180) |

The ways were assigned to the sections by location and tags. Most sources cover a section as a whole; each task says whether one names its very way.

**Hufelandstraße:** infraVelo gives Q4 2025 to Q4 2026, which includes markings and signs. The OSM note and [press reports](https://www.entwicklungsstadt.de/pflaster-fertig-fahrradstrasse-nicht-neues-problem-in-der-hufelandstrasse/) show that most of the sett was ground in October and November 2025 and the missing pieces by August 2026. Four ways were rough in OSM until August 2026, so their year stays open: 2026 is proposed, 2025 is the second answer, and photos from between the two phases are in the task.

### Doubtful ways

These have the property `unsicher` and a line „Genau hinsehen“:

- Priesterweg: the loop at the station (`way/102486201`, `way/1155245760`, `way/22114610`, `way/1155392799`), which no source mentions, and the two northern ways (`way/1100616322`, `way/1485295573`), which lie beyond the start given in the OSM note.
- Corinthstraße (`way/24021390`): 182 m long, infraVelo says 144 m. The ends are probably not ground.
- Hufelandstraße: the year of `way/1133993574`, `way/1133993575`, `way/1411626281` and `way/1411626283`. The last one was ground in two years (numbers 20 to 24 later).
- Herrfurthstraße (`way/400740373`): the seven ways on the square already add up to the 152 m of infraVelo.
- Grünauer Weg (`way/910870232`): the last 8 m at the junction.

### Not in the list

- Lynarstraße: it is unclear which ways were ground.
- Paplitzer Straße: still a building site.
- The southern side of Herrfurthplatz was not ground.

## Photos

Each task has up to 15 Mapillary images from after the works and up to 5 older ones for comparison (within 12 m of the way). Only the first kind proves the grinding. The description lists both by day, with a link. A flat photo at the end of a way counts only when it looks along the way, not along the crossing street. The day from which photos count is `doneFrom` in `scripts/places.ts`: the day a source or an OSM survey reports the sett as ground.

28 tasks have photos from after the works. The 11 tasks at Grünauer Weg and Planufer have none; they say so and ask the mapper to look for newer photos on the map. Build the list again when there are some.

## Effort

About 3 minutes per task with photos from after the works, 1.5 minutes without: about 1.7 hours. One package.

## How it was made

Generated on 2026-12-17 from live OSM data (OSM API) and the Mapillary Graph API (`MAPILLARY_TOKEN` in `qa-tools/.env`). The places, years, sources and doubts are in `scripts/places.ts`.

```bash
cd osm-cleanup/qa-tools
bun ../ground-sett-2026-12/scripts/build_maid.ts --refresh --as-of=2026-12-17
```

`--refresh` reads the OSM tags again. Images are cached in `data/` (not versioned): delete `data/mapillary-coverage/` to find new ones. The script stops when a way is deleted or already has the sentence; take finished ways out of `scripts/places.ts` then.

`bun run serve` in `qa-tools` prints a Maid link for the list that shows the photo layer and sets the changeset comment and `source=mapillary`. Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs, so Maid keeps the progress. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap | ODbL, © OpenStreetMap contributors |
| Mapillary images | CC BY-SA 4.0, © Mapillary |

Whoever passes on the list names "© Mapillary".
