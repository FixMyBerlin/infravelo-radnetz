import { log } from '../lib/cli.ts'
import { query, sqlString, type Db } from '../lib/db.ts'
import { datensatzBIds, waysInDatensatzB } from '../lib/network.ts'
import { createTableFromRows, geometryInWorkingCrs, km } from '../lib/sql.ts'
import type { SenatLine } from './compare.ts'
import { bicycleRoadPrefix, params, roadExcludePrefixes } from './params.ts'

/** SQL helpers for directions of lines. Angles are axis angles (0 to 180 degrees, no travel direction). */
export async function defineMacros(db: Db) {
  await db.run(`
    CREATE OR REPLACE MACRO frac(m_dist, m_len) AS
      CASE WHEN m_len > 0 THEN least(1.0, greatest(0.0, m_dist / m_len)) ELSE 0.0 END;
    CREATE OR REPLACE MACRO axis_at(m_line, m_len, m_dist) AS
      (degrees(atan2(
        ST_X(ST_LineInterpolatePoint(m_line, frac(m_dist + 2.0, m_len)))
          - ST_X(ST_LineInterpolatePoint(m_line, frac(m_dist - 2.0, m_len))),
        ST_Y(ST_LineInterpolatePoint(m_line, frac(m_dist + 2.0, m_len)))
          - ST_Y(ST_LineInterpolatePoint(m_line, frac(m_dist - 2.0, m_len)))
      )) % 180.0 + 180.0) % 180.0;
    CREATE OR REPLACE MACRO axis_diff(m_a, m_b) AS
      least(abs(m_a - m_b) % 180.0, 180.0 - abs(m_a - m_b) % 180.0)`)
}

/** Lines of a layer as single line strings (connected pieces merged, multi-lines split). */
export async function loadLines(db: Db, table: string, path: string, columns: string[]) {
  const geom = await geometryInWorkingCrs(db, path)
  await db.run(`
    CREATE OR REPLACE TABLE ${table} AS
    SELECT row_number() OVER () AS lid, * EXCLUDE (d), d.geom AS geom, ST_Length(d.geom) AS len
    FROM (
      SELECT ${columns.join(', ')}, unnest(ST_Dump(ST_LineMerge(${geom}))) AS d
      FROM ST_Read(${sqlString(path)})
    )
    WHERE ST_GeometryType(d.geom) = 'LINESTRING' AND ST_Length(d.geom) > 0`)
  const [row] = await query<{ n: number }>(db, `SELECT count(*)::INTEGER AS n FROM ${table}`)
  log('maxspeed', `${table}: ${row?.n} line pieces`)
}

/**
 * Roads to compare: carriageways and bicycle roads from the TILDA routing network, speed attributes from
 * the roads export (routing has only `maxspeed`). Result table `ways` with `way_id`.
 */
export async function loadRoadWays(db: Db, routingPath: string, roadsPath: string) {
  const excluded = roadExcludePrefixes
    .map((prefix) => `starts_with(coalesce(r.road, ''), ${sqlString(prefix)})`)
    .join(' OR ')
  const routingGeom = await geometryInWorkingCrs(db, routingPath)
  // Since tilda-geo 614addd72 (2026-12-07) the export's `maxspeed` is the day speed on workdays, timed
  // values included, and the raw `osm_maxspeed_*` columns are gone. Comparing that with the Senate's
  // permanent limit gives false deviations, so such an export is refused.
  const columns = await query<{ column_name: string }>(
    db,
    `DESCRIBE SELECT * FROM ST_Read(${sqlString(roadsPath)})`,
  )
  if (!columns.some((column) => column.column_name === 'osm_maxspeed_conditional')) {
    throw new Error(
      `${roadsPath} has no osm_maxspeed_conditional: it is a TILDA export with the new maxspeed (day speed on workdays). The comparison needs the permanent maxspeed; use an export from before 2026-12-07 or read the raw tags from OSM.`,
    )
  }
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _roads AS
    SELECT id AS source_id, maxspeed, maxspeed_source, osm_maxspeed_forward, osm_maxspeed_backward,
           osm_maxspeed_conditional, lifecycle, mapillary_coverage
    FROM ST_Read(${sqlString(roadsPath)})`)
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _routing AS
    SELECT r.id, r.osm_id, r.name, r.road, r.oneway, r.source_id,
           coalesce(r.category, '') LIKE ${sqlString(`${bicycleRoadPrefix}%`)} AS is_bicycle_road,
           coalesce(r.source_table = 'roads', false) AND NOT (${excluded}) AS is_road,
           ${routingGeom} AS geom
    FROM ST_Read(${sqlString(routingPath)}) r`)
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _joined AS
    SELECT r.*, x.maxspeed, x.maxspeed_source, x.osm_maxspeed_forward, x.osm_maxspeed_backward,
           x.osm_maxspeed_conditional, x.lifecycle, x.mapillary_coverage
    FROM _routing r LEFT JOIN _roads x USING (source_id)
    WHERE r.is_road OR r.is_bicycle_road`)
  const [stats] = await query<{ roads: number; bicycle: number; missing: number }>(
    db,
    `SELECT sum((NOT is_bicycle_road)::INTEGER)::INTEGER AS roads,
            sum(is_bicycle_road::INTEGER)::INTEGER AS bicycle,
            sum((maxspeed_source IS NULL AND maxspeed IS NULL)::INTEGER)::INTEGER AS missing
     FROM _joined`,
  )
  log(
    'maxspeed',
    `routing: ${stats?.roads} carriageways, ${stats?.bicycle} bicycle roads; without a match in the roads export or without maxspeed: ${stats?.missing}`,
  )
  await db.run(`
    CREATE OR REPLACE TABLE ways AS
    SELECT row_number() OVER () AS way_id, id, osm_id, name, road,
           CASE WHEN is_bicycle_road THEN 'fahrradstrasse' ELSE 'fahrbahn' END AS art,
           oneway, maxspeed, maxspeed_source, osm_maxspeed_forward, osm_maxspeed_backward,
           osm_maxspeed_conditional, mapillary_coverage, geom
    FROM _joined WHERE lifecycle IS NULL`)
}

/** Ways of the network (named in Datensatz B), split into line pieces (`parts`) with the network attributes. */
export async function loadParts(db: Db, pieces: Map<number, number> = new Map()) {
  // A piece cut off a way since the delivery is not named in Datensatz B: it takes the network of that way
  const known = await datensatzBIds(db)
  await createTableFromRows(
    db,
    'pieces',
    [...pieces]
      .filter(([id]) => !known.has(`way/${id}`))
      .map(([id, from]) => ({ id: `way/${id}`, from_id: `way/${from}` })),
    { id: 'VARCHAR', from_id: 'VARCHAR' },
  )
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _named AS
    SELECT w.*, coalesce(p.from_id, w.id) AS network_id FROM ways w LEFT JOIN pieces p USING (id)`)
  await waysInDatensatzB(db, '_named', 'along', 'network_id')
  await db.run(`
    CREATE OR REPLACE TABLE parts AS
    SELECT row_number() OVER (ORDER BY way_id) AS part, * EXCLUDE (d), d.geom AS geom, ST_Length(d.geom) AS len
    FROM (SELECT a.* EXCLUDE (geom), unnest(ST_Dump(ST_LineMerge(a.geom))) AS d FROM along a)
    WHERE ST_GeometryType(d.geom) = 'LINESTRING'`)
  const [row] = await query<{ n: number; metres: number }>(
    db,
    'SELECT count(*)::INTEGER AS n, sum(len)::DOUBLE AS metres FROM parts',
  )
  log('maxspeed', `${row?.n} carriageway pieces of the network, ${km(row?.metres ?? 0)} km`)
}

/** One point every `stepM` metres in the middle of each piece; short pieces get one point in the middle. */
export async function samplePoints(db: Db) {
  const half = params.stepM / 2
  await db.run(`
    CREATE OR REPLACE TABLE points AS
    WITH s AS (
      SELECT part, geom, len,
             unnest(CASE WHEN len >= ${params.stepM}
                         THEN list_transform(range(0, CAST(ceil((len - ${half}) / ${params.stepM}) AS BIGINT)),
                                             lambda i: ${half}::DOUBLE + ${params.stepM}::DOUBLE * i)
                         ELSE [len / 2] END) AS dist
      FROM parts)
    SELECT row_number() OVER (ORDER BY part, dist) AS pt_id, part, dist,
           ST_LineInterpolatePoint(geom, frac(dist, len)) AS geom,
           axis_at(geom, len, dist) AS bearing
    FROM s`)
  const [row] = await query<{ n: number }>(db, 'SELECT count(*)::INTEGER AS n FROM points')
  log('maxspeed', `${row?.n} points every ${params.stepM} m`)
}

/** All lines within `maxDistanceM` of a point that are turned by at most `maxAngleDeg`. */
export async function matchParallel(db: Db, result: string, lines: string) {
  await db.run(`
    CREATE OR REPLACE TABLE ${result} AS
    SELECT pt_id, lid, dist, angle FROM (
      SELECT p.pt_id, l.lid, ST_Distance(p.geom, l.geom) AS dist,
             axis_diff(p.bearing, axis_at(l.geom, l.len, ST_LineLocatePoint(l.geom, p.geom) * l.len)) AS angle
      FROM points p JOIN ${lines} l ON ST_DWithin(p.geom, l.geom, ${params.maxDistanceM})
    ) WHERE angle <= ${params.maxAngleDeg}`)
}

/** Detailnetz edge per point (nearest parallel one) and the Senate lines that belong to the same place. */
export async function matchDetailnetzAndSenat(db: Db) {
  await matchParallel(db, '_detail_pairs', 'detailnetz')
  await db.run(`
    CREATE OR REPLACE TABLE detail_best AS
    SELECT pt_id, lid, dist FROM _detail_pairs
    QUALIFY row_number() OVER (PARTITION BY pt_id ORDER BY dist, lid) = 1`)
  await matchParallel(db, '_senat_pairs', 'senat')
  // A Senate line with an `elem_nr` belongs to the Detailnetz edge with that `element_nr` (the Senate draws
  // it a few metres beside the edge, so the distance does not tell). Only lines without an `elem_nr` are
  // matched by distance: not farther away than the Detailnetz edge plus the offset of the second direction.
  await db.run(`
    CREATE OR REPLACE TABLE senat_at_point AS
    SELECT s.pt_id, l.wert_ves, l.zeit_t, l.tag_t, l.dann_t, l.durch_t, l.gisid
    FROM _senat_pairs s
    JOIN detail_best d USING (pt_id)
    JOIN detailnetz e ON e.lid = d.lid
    JOIN senat l ON l.lid = s.lid
    WHERE CASE WHEN l.elem_nr IS NOT NULL
               THEN l.elem_nr = e.element_nr AND s.dist <= ${params.senatElemMaxM}
               ELSE s.dist <= d.dist + ${params.senatExtraM} END`)
}

export type PointRecord = {
  pt_id: number
  part: number
  dist: number
  /** Distance to the matched Detailnetz edge, null without an edge. */
  edge_dist: number | null
  element_nr: string | null
  maxspeed: number | null
  forward: string | null
  backward: string | null
  conditional: string | null
  id: string
  osm_id: number | null
  name: string | null
  road: string | null
  art: string
  oneway: string | null
  maxspeed_source: string | null
  netz_radverkehrsnetz: string | null
  netz_bezirksnummer: number | null
  netz_hauptverkehrsstrasse: string | null
}

export async function readPoints(db: Db) {
  return query<PointRecord>(
    db,
    `SELECT p.pt_id::INTEGER AS pt_id, p.part::INTEGER AS part, p.dist, b.dist AS edge_dist, d.element_nr,
            w.maxspeed, w.osm_maxspeed_forward AS forward, w.osm_maxspeed_backward AS backward,
            w.osm_maxspeed_conditional AS conditional, w.id, w.osm_id::DOUBLE AS osm_id, w.name, w.road, w.art,
            w.oneway, w.maxspeed_source, w.netz_radverkehrsnetz,
            TRY_CAST(w.netz_bezirksnummer AS DOUBLE) AS netz_bezirksnummer,
            w.netz_hauptverkehrsstrasse
     FROM points p
     JOIN parts w USING (part)
     LEFT JOIN detail_best b USING (pt_id)
     LEFT JOIN detailnetz d ON d.lid = b.lid
     ORDER BY p.pt_id`,
  )
}

export async function readSenatLines(db: Db) {
  const rows = await query<SenatLine & { pt_id: number }>(
    db,
    `SELECT pt_id::INTEGER AS pt_id, wert_ves::INTEGER AS wert_ves, zeit_t, tag_t, dann_t, durch_t,
            gisid::INTEGER AS gisid
     FROM senat_at_point`,
  )
  const byPoint = new Map<number, SenatLine[]>()
  for (const { pt_id, ...line } of rows) {
    byPoint.set(pt_id, [...(byPoint.get(pt_id) ?? []), line])
  }
  return byPoint
}
