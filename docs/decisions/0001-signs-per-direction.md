# 0001: Signs count per direction of travel

Decided: 2026-12-29

## Question

OSM can tag a sign for one direction only (`traffic_sign:forward`, `traffic_sign:backward`). Does such a sign count for the whole way or only for its direction, in `fuehr` and in `pflicht`?

## Options

Numbers: TILDA export of 2026-12-28, before and after on all ways (`processing/scripts/prepare_tilda_routing.py --output-dir …`).

### A: Per direction

The sign counts only in its direction. The other direction follows its own sign. The result has one row per edge and direction anyway.

- `fuehr`: 23 shared foot and cycle paths (6.0 km) change from "Radweg".
- `pflicht`: 35 ways (8.6 km) change. 30 two-way ways lose it in one direction. 5 one-way ways lose it because the sign stands only against the direction of the line.

### B: One sign counts for the whole way (dropped 2026-12-29)

The first, simple rule for `pflicht`. `fuehr` did not read the directional tags at all. Once `fuehr` was per direction, one row could say "Sonstige Wege" and still have `pflicht` = yes, which contradicts itself.

## Decision

Variant A, for `fuehr` and for `pflicht`:

- `traffic_sign` counts for both directions, `traffic_sign:forward` and `traffic_sign:backward` only for theirs.
- `fuehr` of a shared path: the direction with Z240 is "Gemeinsamer Geh- und Radweg mit Z240". In the other, `none` is "Sonstige Wege", another sign or no tag is "Radweg".
- `pflicht`: yes only in a direction with Z237, Z240 or Z241. A direction without a tag is "no".
- On a one-way way only the direction of the line counts.

## Reason

A sign applies to the direction of travel it faces. We assume the directional tags in OSM describe that correctly. We do not know a reason to treat both directions alike, and the matching already knows the direction of travel.

## Known limits

- A direction without a tag is unknown, but gets `pflicht` = no, the same as a way without any sign tag.
- The directional tags count for `fuehr` only when one of them has Z240. Two ways with `none` in one direction and another sign in the other stay "Radweg" (way/176031365, way/88524860).
- Connecting pieces (`cycleway=link`) take over the signed value for both directions, because their line can run the other way.
- The selection rules of the matching use one `fuehr` per way, the value with Z240. So a bus lane does not go before such a path in the direction without a sign. No affected two-way way has a bus lane within 30 m (export of 2026-12-28).
- The SQL port of the rules (`graph-interface/bikegraph/sql/04_input.sql`) does not have this rule yet.

## Revisit if

Many ways turn out to have a sign tagged in one direction only because the other was not surveyed. Then a missing tag needs its own value instead of "no".

## Affects

`processing/scripts/prepare_tilda_routing.py` (`determine_fuehrung_by_direction`, `determine_pflicht_by_direction`), `processing/map-matching/src/model.rs` (`DIRECTIONAL_ATTRIBUTES`), `processing/REQUIREMENTS.md`. Commits "Sign DE:240 in one direction only counts for `fuehr` in that direction" and "`pflicht` counts per direction of travel".

## History

- 2026-12-29: `fuehr` per direction, then `pflicht` as well.
