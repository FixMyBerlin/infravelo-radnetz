# Traffic signs on foot and cycle paths of the Radvorrangnetz (Berlin, December 2026)

A checklist in a GitHub issue (no MAID list: there are only a few ways): shared and segregated foot and cycle paths of the Radvorrangnetz whose OSM way has no `traffic_sign` at all ("keine Angabe": the tag is missing, not `traffic_sign=none`). A human looks up the sign and sets the tag.

| List | Ways |
| --- | ---: |
| Issue checklist (`issue-list.md`, generated, not versioned) | 19: 1 with a gap-closing proposal, 18 to research (9 of them with sign images on Mapillary) |
| `ways.csv` | the 26 ways of the run of 2026-12-09, with the reason why 7 dropped out |

## Status

Done: all 19 ways of this list are fixed in OSM (changeset [193151975](https://www.openstreetmap.org/changeset/193151975)) and checked against OSM of 2026-12-13; issue [FixMyBerlin/infravelo-radnetz#30](https://github.com/FixMyBerlin/infravelo-radnetz/issues/30) is closed.

The check keeps running. The rule is [`processing/helpers/verkehrszeichen.py`](../../processing/helpers/verkehrszeichen.py), shared by the validation and this script:

- The validation check `B-VERKEHRSZEICHEN` runs after every processing run (`processing/2_process_tilda.sh`, per delivery) and shows how many pieces lack a sign.
- `scripts/build_list.py` is run by hand when the count is not 0, and turns the hits into a new list and a new issue. Fixed ways drop out by themselves.

## Why

The signs decide `fuehr` and `pflicht` in Datensatz B and C (`processing/scripts/prepare_tilda_routing.py`): a shared path with Z 240 is "Gemeinsamer Geh- und Radweg mit Z240", without a sign it stays "Radweg". Whether a shared path without Z 240 stays "Radweg" is decided in FixMyBerlin/private-issues#3936, maybe by telling an explicit `traffic_sign=none` from a missing tag; for that the missing tags have to be filled in.

## Selection

- The rule of `processing/helpers/verkehrszeichen.py`: pieces of Datensatz B (`processing/output/snapping_converted_bikelanes.fgb`) with a TILDA category starting with `footAndCyclewayShared` or `footAndCyclewaySegregated`, not a crossing (`fuehr` Kreuzungsweg …), whose OSM way has no sign in any direction: `traffic_sign`, `traffic_sign:forward` and `traffic_sign:backward` are all empty. `traffic_sign=none` is a value. Datensatz B carries only `tilda_traffic_sign`; the directional signs and `lifecycle` come from the TILDA export (`processing/data-raw-tilda/bikelanes.fgb`). Ways under construction (`lifecycle` construction*) are left out.
- The script then asks the OSM API for the current tags and drops ways that got a sign since the export.
- One entry per OSM way. A cycleway mapped on the road line (TILDA id `way/<id>/cycleway/right`) names the road; the tag to set there is `cycleway:right:traffic_sign`.
- The list of issue #30 (run of 2026-12-09) had 19 ways on 13 edges with shared and 9 with segregated paths. Seven more ways from Datensatz B were not in it: six with a sign per direction (Fürstenwalder Damm ×2, KGA Am Hohenzollernkanal way/201687946 and way/1007431584, way/823191140, Waltershauser Straße WG way/88524860) and one under construction (way/1168938183). The rule now leaves them out from the start.

## Gap check

At each end of a way the script looks for the TILDA way that continues it: one of its ends lies within 1.5 m of the end of the way, it turns by at most 45°, and it is not a part of the same OSM way. When the way is at most 150 m long and both continuing ways are of the same family (shared or segregated) and carry the same `traffic_sign` (and no directional one), the entry proposes that value: "Lückenschluss: davor und dahinter <value>" with both way ids. Otherwise the entry asks to research the sign and names the neighbours it saw (other kind of way, no tag, a sign per direction, nothing).

Only one way gets a proposal (Lessingbrücke, `none`). Most neighbours are of another kind (footways with "Radfahrer frei", crossings) or have no `traffic_sign` either.

## Mapillary

- Signs: Mapillary map features from [vizsim/mapillary_trafficsigns](https://github.com/vizsim/mapillary_trafficsigns) (the file the maxspeed list loads, `qa-tools/maxspeed/data/vizsim/`), the cycling signs within 25 m of the way, seen in the 24 months before the TILDA export: Z 237, Z 240, Z 241, Z 239, Zusatzzeichen 1022-10, Z 250, Z 254 and the end signs. Up to three images of these signs per way, newest sign first, from the Graph API (`images` of the map feature).
- Each entry links the Mapillary web app at the middle of the way with only the cycling signs shown (`focus=map&showNerf=false&trafficSign[]=…`, the filter TILDA uses, plus Z 239 and Z 250).
- Order: proposals, then ways with sign images, then the rest, longest first.

## How it was made

Generated on 2026-12-09 with [`scripts/build_list.py`](scripts/build_list.py), from Datensatz B and the TILDA export of 2026-12-09, OSM tags from the OSM API on 2026-12-09 and Mapillary signs up to the vizsim file of 2026-12-07.

```bash
.venv/bin/python -I osm-cleanup/traffic-sign-2026-12/scripts/build_list.py \
  processing osm-cleanup/qa-tools/maxspeed/data/vizsim/mapillary_traffic-signs_DE-BE_latest.parquet \
  osm-cleanup/traffic-sign-2026-12
```

The Graph API needs `MAPILLARY_TOKEN` in `osm-cleanup/qa-tools/.env`; its answers are cached in `data/mapillary-features/` (not versioned). The texts of the list are German on purpose: they are read by mappers in Berlin.

## Sources and licences

| Source | Licence |
| --- | --- |
| OpenStreetMap, via TILDA and the OSM API | ODbL, © OpenStreetMap contributors |
| Mapillary images and map features | CC BY-SA 4.0, © Mapillary |
