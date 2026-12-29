# Connections between bus lanes open to cycling and sidepaths (Berlin, December 2026)

A MAID task list: places in the Radvorrangnetz and Radergänzungsnetz where a bus lane open to cycling starts or ends, cycling continues before or after it on a separate sidepath, and no way in OSM connects the road centerline with the sidepath. A router, and a matcher that walks the OSM graph, cannot change between the bus lane and the sidepath there. A human checks where cyclists really change and draws the connection.

| List (`list_id` = file name) | Tasks |
| --- | ---: |
| `maid/berlin-busspur-verbindung-2026-12.json` | 77: 36 Radvorrangnetz, 41 Radergänzungsnetz |

43 tasks are at the start of a bus lane (sidepath → bus lane), 34 at its end (bus lane → sidepath). 51 tasks suggest a line. At 8 minutes per task (look at the spot, draw and connect a short way, set the kerb) the list is about 10.3 hours (`MINUTES_PER_TASK`).

This list is part of the quality assurance and is worked in-house: it is not handed to the mapping team and not split into work packages for it. Otherwise it is treated like the other lists (status, checks, regenerating). `spots.csv` lists every task with its edge (`element_nr`), network, district, end, OSM ways, position and riding direction; it also keeps the task ids (see "Task ids").

## Why

The bus lane is mapped on the road (`cycleway:<side>=share_busway`), the sidepath as its own way. Where cycling changes between them and no way joins the two, the graph has a gap: a route coming along the sidepath cannot reach the bus lane, so a graph-based matcher stays on the sidepath (or finds nothing) while a matcher that follows the geometry picks the bus lane. Since commit 5448cfc the processing gives a link (`cycleway=link`) the attributes of the way it comes from, so a drawn link does not show up as a gap of its own.

## Selection

From the local Berlin extract (`scripts/build_maid.py`, shared PBF cache, never a public API):

- A road side with `cycleway:right|left|both=share_busway` (in the riding direction of that side) whose bus lane starts or ends at a node: no other `share_busway` way of the same side continues there.
- The road of the same name that continues the riding direction there says `cycleway:<side>=separate`: cycling goes on on a sidepath.
- A rideable path (`highway=cycleway`, or `path`/`footway` with `bicycle=yes|designated|permissive`, crossings left out) lies within 25 m.
- No rideable way that stays on the right of the riding direction shares a node with the road within 40 m of that node (a `cycleway=link`, a cycleway or a crossing that leads onto the sidepath counts as a connection).
- A REN+ edge (Datensatz C, REN file) lies within 20 m; the network and district of the nearest edge go into the task. 15 more places away from the Radvorrangnetz and Radergänzungsnetz are left out.

One task per end of a bus lane. Order: Radvorrangnetz first, then by district and street.

Left out on purpose: bus-lane ends where the road before or after it has no `cycleway:<side>=separate` although a path lies within 25 m (about as many places again, mostly where the bus lane ends at a junction and the road beyond it says `cycleway=no`, or where the road lacks `separate`). Whether cyclists change there is not clear from OSM; they need a look at the tags of the road first.

## Task ids

MAID stores "done" and "ignored" per `list_id` and `task_id`, so an id always means the same place. A new place gets the id `node-<id>-<side>`, but the node changes when the road is split elsewhere, and the side when the way is reversed. The script therefore takes the ids from `spots.csv` (`scripts/task_ids.py`):

- A place found again keeps its id: same street, same kind of end (`ende`), same riding direction (`richtung`, up to 45° off), at most 20 m away (`lon`, `lat`).
- A place that left the list, because the connection was drawn, keeps its row with `in_liste` False. Its id is never given to another place, and it gets the same id if it comes back.
- When more than one assignment is possible, the script stops and writes nothing.
- The output names new ids (`new_ids`), places that left the list (`left_the_list`) and new places within 100 m of a known one (`check`): these may be a known place that moved further than 20 m.

Always run the script on this folder with its `spots.csv`. Tests: `.venv/bin/python osm-cleanup/bus-lane-links-2026-12/scripts/test_task_ids.py`.

## Geometry

A MAID option can create a new way (`"action": "create"` with a `LineString`); its nodes are not joined to anything. Where the bus lane starts or ends between two road ways (not at a junction) and the sidepath is within 15 m, the task suggests a straight line between the node on the road and the point of the sidepath 12 m before (start) or after (end), drawn in the riding direction. Elsewhere (26 tasks) the task is a point at the end of the bus lane and has no create option. In every case the text says that the mapper draws or moves the connection to where it is on the ground (lowered kerb, marked transition, start of the bus lane, or beyond the junction) and connects both ends.

## Options and tags

| Option | Effect |
| --- | --- |
| „Verbindung anlegen (Vorschlag anpassen)“ | creates `highway=cycleway`, `cycleway=link`, `oneway=yes` on the suggested line; the mapper moves and connects it |
| „Verbindung selbst gezeichnet“ | none; the mapper drew the connection by hand |
| „Kein Übergang vor Ort“ | none; cyclists do not change here (or the sidepath is no cycleway any more and its tags were fixed) |

The task text asks for a kerb node where the connection crosses the kerb: `barrier=kerb` with `kerb=lowered`, `flush` or `raised`.

Tagging follows the OSM wiki ([Tag:cycleway=link](https://wiki.openstreetmap.org/wiki/Tag:cycleway%3Dlink)): `cycleway=link` goes with `highway=cycleway`, is a short routing connection between a cycleway and a road, and is used with `barrier=kerb` + `kerb=*`. tilda-geo reads `highway=cycleway` + `cycleway=link` as the category `cyclewayLink`.

## The 14 edges that started the list

On 14 edges of the Radvorrangnetz (15 edge directions) the HMM/Viterbi matcher says „Bussonderfahrstreifen mit Radverkehr frei“ and the graph-based matcher something else. OSM shows two kinds of cause:

- **A sidepath runs next to the bus lane, without a connection** (9 edge directions: Kurfürstendamm 38520044_38520052.01; Otto-Suhr-Allee 40540011_40540024.01, 40540023_40540011.02 both directions, 40540024_41540024.01; Dominicusstraße 43500004_43500005.01; Fennstraße 43570016_43570007.01; Bülowstraße 44520011_44520014.01; Potsdamer Platz 44530033_44530002.02). The sidepaths are mostly not compulsory (`traffic_sign=none`, roads with `bicycle=optional_sidepath`) and run along the whole bus lane. Missing connections at the ends of the bus lane are in the list (Kurfürstendamm, Otto-Suhr-Allee, Dominicusstraße, Bülowstraße). Fennstraße already has a `cycleway=link` and crossings that join road and sidepath, and Potsdamer Platz a crossing; there the graph-based matcher still prefers the parallel sidepath, which is a question of the matcher, not of OSM.
- **No sidepath at all** (6 edge directions: Oranienburger Straße 42630015_42620014.01, Holzmarktstraße 47540034_48540018.01, Sonnenallee 48500071_48500023.01, Storkower Straße 49570009_49570020.02, Frankfurter Allee 52540024_53530041.01 and 53530041_53530039.01). The road goes from a cycle lane to the bus lane and back, or has the bus lane along the whole edge; nothing is missing in OSM. The difference comes from the graph-based matcher.

## How it was made

```bash
PBF_DIR="${OSM_PBFS_DIR:-$HOME/Development/_osm-pbfs}"
.venv/bin/python -I osm-cleanup/bus-lane-links-2026-12/scripts/build_maid.py "$PBF_DIR/berlin-latest.osm.pbf" \
  processing/output/aggregated_rvn_final_ren.gpkg osm-cleanup/bus-lane-links-2026-12
```

Generated on 2026-12-21 from the Berlin extract of 2026-12-21 09:33 UTC and Datensatz C (REN file) of 2026-12-17. Check the list with `bun run tasks-check <file>` in the [Maid](https://github.com/osm-editor-kit/maid) repository (format: `packages/tasks/FORMAT.md`). `list_id` and `task_id` stay the same across runs (see "Task ids"), so Maid keeps the progress when a regenerated list is loaded; drawn connections drop out by themselves. The MAID texts are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap | ODbL, © OpenStreetMap contributors |
| REN+ network (Straßenabschnitte Detailnetz Berlin) | dl-de/zero-2.0 |
