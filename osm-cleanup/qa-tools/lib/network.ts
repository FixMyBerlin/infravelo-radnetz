import { log } from './cli.ts'
import { query, sqlString, type Db } from './db.ts'
import { bufferMByClass, bufferMDefault, minLengthM, minShare, networkColumns } from './params.ts'
import { geometryInWorkingCrs, roundTo } from './sql.ts'

/** Loads the REN+ network into the table `network` with the buffer width per edge. */
export async function loadNetwork(db: Db, path: string) {
  const geom = await geometryInWorkingCrs(db, path)
  const widths = Object.entries(bufferMByClass)
    .map(([klass, width]) => `WHEN ${sqlString(klass)} THEN ${width}`)
    .join(' ')
  await db.run(`
    CREATE OR REPLACE TABLE network AS
    SELECT row_number() OVER () AS nid, ${networkColumns.join(', ')}, ${geom} AS geom,
           COALESCE(CASE strassenklasse ${widths} END, ${bufferMDefault})::DOUBLE AS puffer_m
    FROM ST_Read(${sqlString(path)})`)
  const [row] = await query<{ n: number; km: number }>(
    db,
    'SELECT count(*)::INTEGER AS n, sum(ST_Length(geom)) / 1000 AS km FROM network',
  )
  log('network', `${row?.n} edges, ${roundTo(row?.km ?? 0, 0)} km`)
}

/**
 * Ways along the network: at least `minShare` of the length inside the buffers of the network
 * (width by street class) and at least `minLengthM` long. The same rule as the Befahrungsbedarf.
 *
 * `ways` needs the columns `way_id` (unique) and `geom` (working CRS, lines). The result table has all
 * columns of `ways`, the share `anteil_am_netz` and the attributes of the nearest network edge (at the
 * way's midpoint) with the prefix `netz_`.
 */
export async function waysAlongNetwork(db: Db, ways: string, result: string) {
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _buffers AS
    SELECT nid, ST_Buffer(geom, puffer_m, 16) AS geom FROM network`)
  // Per way the union of the buffers it touches, then the share of its length inside
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _merged AS
    SELECT w.way_id, ST_Union_Agg(b.geom) AS geom
    FROM ${ways} w JOIN _buffers b ON ST_Intersects(w.geom, b.geom)
    GROUP BY w.way_id`)
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _selected AS
    SELECT way_id, round(inside / len, 2) AS anteil_am_netz
    FROM (
      SELECT w.way_id, ST_Length(w.geom) AS len, ST_Length(ST_Intersection(w.geom, m.geom)) AS inside
      FROM ${ways} w JOIN _merged m USING (way_id)
    )
    WHERE round(inside / len, 2) >= ${minShare} AND len >= ${minLengthM}`)
  await addNearestNetworkAttributes(db, ways, result)
  const [row] = await query<{ n: number }>(db, `SELECT count(*)::INTEGER AS n FROM ${result}`)
  log('network', `${row?.n} ways along the network`)
}

/** Search radii in metres: most midpoints are within a few metres of an edge. */
const nearestRadii = [100, 2000, 100000]

async function addNearestNetworkAttributes(db: Db, ways: string, result: string) {
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _nearest (way_id BIGINT, nid BIGINT)`)
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _mid AS
    SELECT s.way_id, ST_LineInterpolatePoint(w.geom, 0.5) AS p
    FROM _selected s JOIN ${ways} w USING (way_id)`)
  for (const radius of nearestRadii) {
    await db.run(`
      CREATE OR REPLACE TEMP TABLE _open AS
      SELECT * FROM _mid WHERE way_id NOT IN (SELECT way_id FROM _nearest)`)
    if ((await query<{ n: number }>(db, 'SELECT count(*)::INTEGER AS n FROM _open'))[0]?.n === 0)
      break
    await db.run(`
      INSERT INTO _nearest
      SELECT way_id, nid FROM (
        SELECT m.way_id, n.nid,
               row_number() OVER (PARTITION BY m.way_id ORDER BY ST_Distance(m.p, n.geom), n.nid) AS rank
        FROM _open m JOIN network n ON ST_DWithin(m.p, n.geom, ${radius})
      ) WHERE rank = 1`)
  }
  const prefixed = networkColumns.map((column) => `n.${column} AS netz_${column}`).join(', ')
  await db.run(`
    CREATE OR REPLACE TABLE ${result} AS
    SELECT w.*, s.anteil_am_netz, ${prefixed}
    FROM ${ways} w
    JOIN _selected s USING (way_id)
    LEFT JOIN _nearest x USING (way_id)
    LEFT JOIN network n ON n.nid = x.nid
    ORDER BY w.way_id`)
}
