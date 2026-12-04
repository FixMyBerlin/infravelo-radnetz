# Separate cycleways with the footway right next to them: protected lane or side space? (Berlin, December 2026)

tilda-geo read a separate `highway=cycleway` with bollards or parking towards the road as a protected cycle lane (PBL), even with the footway right next to it (`traffic_mode:right=foot`, no separation on that side). Only `segregated` ended that reading. From the next tilda-geo release on (branch `pbl-two-lines-foot`, mirrored in `@tilda-geo/bicycle-infrastructure`) such a way is the cycle half of a segregated foot and cycle path mapped as two lines: `traffic_mode:right=foot` is enough, no `segregated`. A PBL lies on the carriageway and has the kerb on the footway side, so it needs no `traffic_mode:right`. Road sides (`cycleway:<side>=*`) keep their reading.

`way_ids.txt` holds the 19 separate ways that change from PBL to segregated (tilda-geo DEV data, mid November 2026). Two of them (Theodor-Heuss-Platz) no longer have any protection towards the road and are skipped, so the list has 17 tasks.

## MAID list

`maid/berlin-radweg-gehweg-daneben.json`, two answers per task:

- "Radweg im Seitenraum, Gehweg direkt daneben": the tags are right; sets `check_date`.
- "Geschützter Radfahrstreifen auf der Fahrbahn": removes `traffic_mode:right` and a `separation:right=no` or `separation:both=no`.

```bash
PBF_DIR="${OSM_PBFS_DIR:-$HOME/Development/_osm-pbfs}"
.venv/bin/python -I osm-cleanup/pbl-two-lines-2026-12/scripts/build_maid.py "$PBF_DIR/berlin-latest.osm.pbf" osm-cleanup/pbl-two-lines-2026-12/way_ids.txt osm-cleanup/pbl-two-lines-2026-12/maid
```

The script reads tags and geometry from the local Berlin extract of the shared PBF cache (update it to the minute first), never from the OSM API or a public Overpass server. The street name is `is_sidepath:of:name`, else the nearest named road within 50 m. Check the list with `bun run tasks-check <file>` in the Maid repository. The MAID texts are German on purpose: they are read by mappers in Berlin.
