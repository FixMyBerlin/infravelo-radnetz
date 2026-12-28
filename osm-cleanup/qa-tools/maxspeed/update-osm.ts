import { homedir } from 'node:os'
import { join } from 'node:path'
import { flagValue, log } from '../lib/cli.ts'
import { openDb, query, sqlString } from '../lib/db.ts'
import { extractTimestamp, readStreets, type OsmWay } from '../lib/opl.ts'
import { createTableFromRows, writeJson } from '../lib/sql.ts'
import { newEvidence, type Evidence } from './check-evidence.ts'
import { currentFiles } from './current.ts'
import { limitTags, type LimitTags } from './limit-kind.ts'
import { osmSpeed } from './osm-speed.ts'
import { roadExcludePrefixes } from './params.ts'

// Brings the pinned TILDA exports to the state of a local OSM extract: speed tags and geometry of every
// street, and the new pieces of streets that mappers cut. The exports stay as they are; the result lies
// beside them (`*-current.fgb`) and `run.ts` and `tasks.ts` read it (`--base` reads the exports).

const dataDir = join(import.meta.dir, 'data')

/**
 * New ways that are pieces of older ones: a way that is not in the old extract, and the old way most of
 * its pieces (pairs of neighbouring nodes) belonged to.
 */
export function cutPieces(oldWays: Iterable<OsmWay>, newWays: Iterable<OsmWay>) {
  const pairs = (way: OsmWay) =>
    way.nodes.slice(1).map((node, i) => [way.nodes[i]!, node].toSorted((a, b) => a - b).join('-'))
  const owner = new Map<string, number>()
  const known = new Set<number>()
  for (const way of oldWays) {
    known.add(way.id)
    for (const pair of pairs(way)) owner.set(pair, way.id)
  }
  const pieces = new Map<number, number>()
  for (const way of newWays) {
    if (known.has(way.id)) continue
    const counts = new Map<number, number>()
    for (const pair of pairs(way)) {
      const id = owner.get(pair)
      if (id !== undefined) counts.set(id, (counts.get(id) ?? 0) + 1)
    }
    const [best] = [...counts].toSorted((a, b) => b[1] - a[1] || a[0] - b[0])
    if (best) pieces.set(way.id, best[0])
  }
  return pieces
}

/** Kinds of street that are not compared; a street that became one leaves the comparison. */
export function isComparedHighway(highway: string | undefined) {
  return (
    highway !== undefined &&
    highway !== 'construction' &&
    !roadExcludePrefixes.some((prefix) => highway.startsWith(prefix))
  )
}

async function main() {
  const cache = process.env.OSM_PBFS_DIR ?? join(homedir(), 'Development/_osm-pbfs')
  const newPbf = flagValue('pbf') ?? join(cache, 'berlin-latest.osm.pbf')
  // The extract closest to the exports (2026-12-02), to find pieces of streets that were cut since then
  const oldPbf = flagValue('old-pbf') ?? join(cache, 'berlin-261201.osm.pbf')
  const timestamp = await extractTimestamp(newPbf)
  const [oldWays, newWays] = await Promise.all([readStreets(oldPbf), readStreets(newPbf)])
  log('osm', `${newWays.size} streets and paths, data until ${timestamp}`)

  const db = await openDb()
  for (const [table, file] of [
    ['roads', 'tilda-roads.fgb'],
    ['routing', 'routing.gpkg'],
  ] as const) {
    await db.run(
      `CREATE TABLE ${table} AS SELECT * FROM ST_Read(${sqlString(join(dataDir, file))})`,
    )
  }
  const compared = new Set(
    (
      await query<{ id: number }>(
        db,
        `SELECT DISTINCT osm_id::DOUBLE AS id FROM routing WHERE source_table = 'roads'`,
      )
    ).map((row) => row.id),
  )

  const pieces = new Map(
    [...cutPieces(oldWays.values(), newWays.values())].filter(
      ([id, from]) => !compared.has(id) && compared.has(from),
    ),
  )
  const rows: Record<string, unknown>[] = []
  const evidence: Record<string, Evidence> = {}
  const limits: Record<string, LimitTags> = {}
  let dropped = 0
  for (const [id, from] of [...[...compared].map((id) => [id, id] as const), ...pieces]) {
    const way = newWays.get(id)
    // Outside the extract (Brandenburg) nothing is known: the exports count
    if (!way && !oldWays.has(id)) continue
    const old = oldWays.get(from)
    if (!way || (isComparedHighway(old?.tags.highway) && !isComparedHighway(way.tags.highway))) {
      dropped++
      rows.push({ osm_id: id, from_id: from, gone: true })
      continue
    }
    const found = newEvidence(way.tags, old?.tags)
    if (found) evidence[id] = found
    const limit = limitTags(way.tags)
    if (limit) limits[id] = limit
    rows.push({
      osm_id: id,
      from_id: from,
      gone: false,
      ...osmSpeed(way.tags),
      wkt:
        way.coordinates.length > 1
          ? `LINESTRING(${way.coordinates.map(([x, y]) => `${x} ${y}`).join(', ')})`
          : null,
    })
  }
  await createTableFromRows(db, 'osm', rows, {
    osm_id: 'BIGINT',
    from_id: 'BIGINT',
    gone: 'BOOLEAN',
    maxspeed: 'DOUBLE',
    maxspeed_source: 'VARCHAR',
    osm_maxspeed_forward: 'VARCHAR',
    osm_maxspeed_backward: 'VARCHAR',
    osm_maxspeed_conditional: 'VARCHAR',
    wkt: 'VARCHAR',
  })

  const geometry = `coalesce(ST_SetCRS(ST_GeomFromText(o.wkt), 'EPSG:4326'), t.geom) AS geom`
  const name = `CASE WHEN o.osm_id <> o.from_id THEN 'way/' || o.osm_id ELSE t.id END`
  await db.run(`
    COPY (
      SELECT t.* EXCLUDE (OGC_FID) REPLACE (
        ${name} AS id, coalesce(o.osm_id, t.osm_id) AS osm_id,
        CASE WHEN o.osm_id IS NULL THEN t.maxspeed ELSE o.maxspeed END AS maxspeed,
        CASE WHEN o.osm_id IS NULL THEN t.maxspeed_source ELSE o.maxspeed_source END AS maxspeed_source,
        CASE WHEN o.osm_id IS NULL THEN t.osm_maxspeed_forward ELSE o.osm_maxspeed_forward END AS osm_maxspeed_forward,
        CASE WHEN o.osm_id IS NULL THEN t.osm_maxspeed_backward ELSE o.osm_maxspeed_backward END AS osm_maxspeed_backward,
        CASE WHEN o.osm_id IS NULL THEN t.osm_maxspeed_conditional ELSE o.osm_maxspeed_conditional END AS osm_maxspeed_conditional,
        ${geometry})
      FROM roads t LEFT JOIN osm o ON o.from_id = t.osm_id
      WHERE NOT coalesce(o.gone, false)
    ) TO ${sqlString(currentFiles.roads)} WITH (FORMAT GDAL, DRIVER 'FlatGeobuf', SRS 'EPSG:4326')`)
  await db.run(`
    COPY (
      SELECT ${name} AS id, coalesce(o.osm_id, t.osm_id) AS osm_id, t.name, t.road, t.oneway, t.category,
             t.source_table,
             CASE WHEN o.osm_id <> o.from_id THEN 'way/' || o.osm_id ELSE t.source_id END AS source_id,
             ${geometry}
      FROM routing t LEFT JOIN osm o ON o.from_id = t.osm_id AND t.source_table = 'roads'
      WHERE NOT coalesce(o.gone, false)
    ) TO ${sqlString(currentFiles.routing)} WITH (FORMAT GDAL, DRIVER 'FlatGeobuf', SRS 'EPSG:4326')`)
  await writeJson(
    { timestamp, pieces: Object.fromEntries(pieces), evidence, limits },
    currentFiles.info,
  )
  log('osm', `${Object.keys(evidence).length} streets with new evidence of a check`)
  log('osm', `${rows.length} streets updated, ${pieces.size} new pieces, ${dropped} left out`)
}

if (import.meta.main) await main()
