# Missing and wrong `dual_carriageway=yes` (Berlin, December 2026)

Roads with a median are mapped as two one-way ways, one per direction. [`dual_carriageway=yes`](https://wiki.openstreetmap.org/wiki/Tag:dual_carriageway%3Dyes) says that such a way is one carriageway of a road with a physical separation between the directions (grass, kerb, tram track bed, barrier). Without the tag, a one-way carriageway cannot be told apart from a one-way street. The wiki leaves out `highway=motorway` (implied) and says nothing about links and junction pieces.

In Berlin 11,057 one-way roads carry the tag (632 km), but many streets with a median have none, or only on some of their ways, and some ways carry it by mistake. This folder finds both and puts them into MAID lists, where one click adds or removes the tag on all ways of a task. Every list exists twice: for the RVN and for the rest of Berlin. Only the RVN list with wrong tags (`4-entfernen`) is published in `maid/`; the script writes the others to `output/maid/`.

## Rules for the tag

- A carriageway of a road with a physical median gets `dual_carriageway=yes`. Lines only are not enough.
- Islands: where a road splits for a short stretch around an island in the middle, for example at a pedestrian crossing, both one-way sides get the tag.
- Deltas: where a road splits before it meets another road, like a river delta (T-junction), both branches get the tag.
- Junction pieces: where the dual carriageway goes on through a junction and its geometry does not change, the short pieces inside the junction get the tag as well.
- A street that runs as one row of one-way ways around a square or garden, in a U or a ring (Saaleckplatz, Ceciliengärten, Breitenbachplatz), is no dual carriageway, and neither is a roundabout, a turning circle or a loop around a car park.
- A one-way way with no other carriageway next to it that is none of the above is no dual carriageway.

Islands and deltas are a decision of the project; the wiki calls the tag wrong on a split around a traffic island.

## What is there (extract 2026-12-29 11:40 UTC)

| One-way roads (trunk … living_street, no roundabouts, links, bus roads) | Ways | km |
| --- | ---: | ---: |
| `dual_carriageway=yes` | 11,057 | 632.3 |
| `dual_carriageway=no` | 70 | 5.0 |
| no tag | 13,500 | 823.4 |

96 % of the tagged ways have the other carriageway next to them by the rule below, 13 m away (median). 1,472 tagged ways are part of an island (520) or a delta (952). The tag also sits on 85 two-way ways, 83 links, 3 roundabout ways and 1 motorway.

`dual_carriageway=no` is mostly used on streets around a square (Wexstraße at Bundesplatz, Saaleckplatz).

## Method

`scripts/detect.py` reads every road (`trunk`, `primary`, `secondary`, `tertiary`, `unclassified`, `residential`, `living_street`, `road`). Candidates are the one-way roads among them (`oneway=yes|-1`) that are not a roundabout, not a link and not only for buses (`highway=busway`, or `access|vehicle|motor_vehicle=no` with `bus|psv=yes|designated`). `motorway` is left out: it implies the tag.

**Partner.** Points every 10 m along each candidate look for the other carriageway: the nearest parallel road (angle below 30°) on the left (right-hand traffic), at least 2 m to the side and within 60 m. Two-way roads count as well. The point finds a partner only when that nearest road is a one-way road running against the candidate. A side road (Nebenfahrbahn) next to a dual carriageway therefore does not pair with the far carriageway: its own carriageway lies between. A way is *paired* when at least half of its points find a partner. Its distance is the median over the points; the street of the partner is the most common name (else `ref`) among them.

**Context.** A way is next to a tag when its main partner has `dual_carriageway=yes`, or a way of the same street with the tag ends where this way starts (before) or starts where it ends (after), in the direction of travel.

**Tram.** When the point halfway to the partner is within 6 m of a `railway=tram`, the task text says so (the track bed is the median).

**Ring around a square.** From each paired way the chain of one-way ways of the same street is followed in the direction of travel, always along the continuation with the smallest turn and never turning more than 120° in one step (where a dual carriageway ends, its other carriageway starts at the same node, turned by about 180°). The way is part of a ring when the chain reaches its own partner within 400 m, the ways on the chain without a partner of their own (the closing side) are at least 30 m long, and all connected one-way ways of the street are 800 m long or less. The piece that joins the ends of a real dual carriageway is about as short as its median is wide, and the street is longer.

**Islands and deltas** (`splits` in `detect.py`) are found by their shape on the road graph, with or without a partner next to them:

- *Island:* one-way ways of the same street form a loop of at most 400 m that leaves a node and comes back to it, its two sides less than 12 m apart on average (twice the area over the perimeter), with other roads at two of its nodes or more. A loop is no island but a ring when it is round (4πA/P² of 0.8 or more; a circle has 1, a square 0.785), when it has only one exit (car park, dead end), or when it is wider than 12 m, compact (0.5 or more) and the street's one-way row is 800 m or less. Loops of more than two ways without a name are the inside of a junction and are left out.
- *Delta:* a two-way road splits into a one-way branch that leaves and one that arrives, both of its own street, at most 100 m long, less than 100° apart and without a detour (at most 1.3 times the straight line); both meet the same other road at different nodes.
- *End piece:* a way up to 60 m without a partner that joins the end of a paired carriageway to another street. It may be one branch of such a delta or a slip road, so it is only class C.

285 ways count as part of a ring, 7 of them tagged `yes` and 2 `no`.

**Classes per way** (the way's own `dual_carriageway` tag is not read):

| Class | Rule |
| --- | --- |
| A, high | paired with a partner of the same street, 7 to 45 m apart, and next to a tag; or a way up to 60 m between two tagged ways of its street (junction piece) |
| B, medium | paired with a partner of the same street, 7 to 45 m apart, nothing tagged next to it; or part of an island or a delta |
| A or B | a way up to 60 m without a partner between two ways of its street that are tagged or A/B (junction piece of a street without tags): A when one of them is tagged or A |
| C, low | paired 7–45 m with no name on either side; paired with the same street but 45–55 m apart, or under 7 m apart on a way longer than 60 m; or an end piece |
| none | rings around a square, and everything else |

Below 7 m two carriageways are often only split by lines, unless they go around an island. A partner of another name is no reason for a class: in a sample of 5 such tasks all were slip roads next to a dual carriageway.

**Tasks.** `scripts/build_maid.py` takes the ways without any `dual_carriageway` tag and not in `false_positives.csv`. Ways of class A/B (and separately of class C) are joined when one follows the other on the same street, or when one is the partner of the other. Each group is a section (at most 40 ways). Sections with a C way, or with carriageways more than 35 m apart on average, go to list 3. Sections made only of islands and deltas go to list 2, where those of one street within 250 m of each other share a task. All others go to list 1. A task belongs to the RVN when one of its ways does.

**Wrong tags (list 4).** Two kinds of tagged ways:

- Ways that are no one-way carriageway: two-way roads, links, roundabouts and motorways. Those of one street that touch each other share a task. A link that is a branch of an island or delta of its own street keeps the tag.
- One-way ways without another carriageway. A tagged way counts as *paired* when at least half of its own points find a partner, or when it is part of an island or a delta. The other tagged ways that touch each other form a run. A run up to 60 m next to a paired way is a junction piece or the end of the dual carriageway and keeps the tag. Every other run is a task: „hoch“ when no paired way touches it (a lone piece, or the ring around the garden of Monopolstraße), „mittel“ when one does, since the other carriageway may lie farther than 60 m (Adlergestell beside a forest) or in a tunnel. The „mittel“ tasks come last and need a look each.

## Validation

`scripts/validate.py` checks the rules against the tagged ways (`output/validation.json`).

**Hidden tags (recall).** The 11,057 tagged ways are split into 5 groups. For each group the tags are hidden, as if the ways were gaps, the context is computed again from the other tags, and the hidden ways are classified:

| Class of the hidden ways | Ways | Share of length |
| --- | ---: | ---: |
| A | 10,282 (93.0 %) | 94.9 % |
| B | 146 (1.3 %) | 1.4 % |
| C | 102 (0.9 %) | 1.5 % |
| not found | 527 (4.8 %) | 2.3 % |

Recall: 94.3 % of the ways in A or B, 95.2 % in A, B or C. This test covers the carriageway rules only; the shape rules for islands and deltas do not read tags. With all rules and the real tags, 229 tagged ways are not found: 132 have a partner of another name, 63 are short pieces (≤ 60 m) without a partner, 25 longer ways without a partner, 9 lie at another distance.

**Known negatives.** Of the 70 ways with `dual_carriageway=no`, 3 are A, 13 B and 2 C; 9 of them are islands or deltas that a mapper tagged `no`. They are not in the lists, since only ways without any tag are. On the known cases (yes or no) class A is right for 10,646 of 10,649 ways (99.97 %).

**Precision on the untagged ways (image check).** The known cases say nothing about the untagged ways, so samples of tasks were checked against Esri World Imagery:

| Tasks | Checked | Right | Unclear | Wrong |
| --- | ---: | ---: | ---: | ---: |
| List 1, high (gaps in tagged streets) | 20 | 20 | 0 | 0 |
| List 1, medium, 400 m and longer | 20 | 18 | 2 | 0 |
| List 1, medium, shorter than 400 m | 10 | 7 | 2 | 1 |
| List 2, islands and deltas | 15 | 12 | 0 | 3 |

The first two rows come from the extract of 2026-12-02. The wrong short section is a U around a green (Lauterplatz). The 3 wrong tasks of list 2 were a loop around a car park and the inside of two junctions; the rules for exits and for ways without a name leave them out, and the lists were not sampled again after that. List 3 holds what the rules cannot decide; expect to ignore most of its tasks.

## Lists

| List | RVN: tasks | ways | km | Rest: tasks | ways | km |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `1-fahrbahnen`: add the tag, dual carriageways (first gaps in tagged streets, then streets without the tag) | 145 | 2,702 | 153.4 | 368 | 4,244 | 300.6 |
| `2-inseln-deltas`: add the tag, islands and deltas | 57 | 254 | 7.4 | 224 | 786 | 24.6 |
| `3-pruefen`: special cases, often „Ignorieren“ | 11 | 41 | 1.6 | 80 | 168 | 8.1 |
| `4-entfernen`: remove the tag | 12 | 40 | 1.8 | 70 | 205 | 9.4 |

Published: `maid/berlin-dual-carriageway-rvn-4-entfernen.json`. The others are `output/maid/berlin-dual-carriageway-<rvn|rest>-<list>.json`; km count both directions. RVN: one of the task's ways is in `osm-cleanup/oneway-2026-11/rvn_way_ids.txt`. In the rest, tasks in the REN come first (at least 70 % of a way within 25 m of `ren_netz.gpkg`), long ones first.

Each task lists its ways, those to add with the reason (partner, distance, tram, island, delta, tagged neighbours, junction piece), and the confidence.

The task texts are German on purpose: they are read by mappers in Berlin.

## Answers and false positives

| Answer in Maid | Lists | What happens |
| --- | --- | --- |
| „Ja, getrennte Richtungsfahrbahn“ | 1, 2, 3 | sets `dual_carriageway=yes` on all ways of the task in one step; the next run leaves them out because they are tagged |
| „dual_carriageway entfernen“ | 4 | removes the tag on all ways of the task |
| status „Ignorieren“ | all | changes nothing in OSM: no split (1–3), or the tag is right (4) |

„Nein“ is the status „Ignorieren“ and not an answer button, because Maid can only export ignored tasks: an answer that changes nothing (`"action": "none"`) only marks the task done, and Maid keeps that in the browser.

`false_positives.csv` lists ways that were checked and need no change (way id, date of the check, note). `detect.py` marks them and `build_maid.py` leaves them out of all lists (`false_positives_skipped` in `summary.json`). The file is fed from the results of the lists:

1. Work through a list in Maid. For „Nein“ / „Das Tag stimmt“ press „Ignorieren“.
2. In the list's „⋯“ menu, „Herunterladen“ saves the ignored tasks as a JSON file (`list_id`, and per task `task_id`, `title`, `osm`).
3. `scripts/add_false_positives.py <file.json>` appends every way of these tasks with today's date and the task title. Ways already in the file are skipped, so the same export can be read twice.
4. Commit `false_positives.csv`. The next run leaves the ways out.

Where one carriageway is closed for construction, the other one carries both directions (`oneway=no`) and looks like a two-way road with a wrong tag. The tag is right there. Gneisenaustraße and Landsberger Allee (36 ways) are in `false_positives.csv` for this reason; the rules do not look for `highway=construction`.

## Run

```bash
PBF_DIR="${OSM_PBFS_DIR:-$HOME/Development/_osm-pbfs}"
OUT=osm-cleanup/dual-carriageway-2026-12/output
.venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/detect.py "$PBF_DIR/berlin-latest.osm.pbf" ren-network/output/ren_netz.gpkg "$OUT"
.venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/validate.py "$OUT"
.venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/build_maid.py "$OUT"
cp "$OUT"/maid/berlin-dual-carriageway-rvn-4-entfernen.json osm-cleanup/dual-carriageway-2026-12/maid/
```

```bash
.venv/bin/python -I osm-cleanup/dual-carriageway-2026-12/scripts/add_false_positives.py ~/Downloads/<ignored export>.json
```

Run from the project root, after `ren-network` has built `ren_netz.gpkg`. Update the extract to the minute first (skill `osm-pbfs`). `detect.py` takes about 3 minutes. `output/` is not versioned: `ways.csv` has one row per one-way road with all measures, its class and the flags `ring`, `split`, `end_piece` and `junction_piece`; `ways.pkl` the same with geometry and the other tagged ways; `validation.json` and `summary.json` the numbers. Check the lists with `bun run tasks-check <file>` in the Maid repository.

**Ids stay the same.** Maid stores what is done or ignored under `list_id` and `task_id`, so a new build must not move them. `build_maid.py` reads the lists in `maid/` first. A task there keeps its list, its `task_id` and its ways; ways that no longer need the answer drop out, and a task without any is gone. A way that would be sorted into another list or section now stays where it is; only the text changes. New ways, also the new parts of a way that was split in OSM, never join an existing task but form new ones (`dc-<smallest way id>`, `dc-other-<way id>`, `dc-lone-<smallest way id>`; with a suffix when the id is taken). `list_id` ends in `2026-12` for good. Therefore always build on the lists committed last.

**Why Python and not Rust.** The other cleanups read the PBF with `osmium` (Python) and use shapely's vectorised STRtree queries; one pass over the 24,631 one-way roads takes about 90 seconds. The Rust map-matching (`processing/map-matching/`) matches TILDA ways onto the REN with an HMM and reads GDAL layers, not OSM; its parts (rstar, geo) would give the same nearest-line search, but not more.

## Open questions

- A real dual carriageway shorter than 800 m whose ends are joined by a piece of its own name at least 30 m long would count as a ring and be left out. So would a short one drawn as a U around a green. Few ring ways carry `yes`, so this looks rare.
