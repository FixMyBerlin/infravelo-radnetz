import { join } from 'node:path'
import { log, today } from '../lib/cli.ts'
import { openDb, query, sqlString, type Db } from '../lib/db.ts'
import { renNetzSpec, resolveInput, tildaSpec } from '../lib/inputs.ts'
import { loadNetwork, waysAlongNetwork } from '../lib/network.ts'
import { crs } from '../lib/params.ts'
import {
  count,
  createTableFromRows,
  geometryInWorkingCrs,
  km,
  roundTo,
  writeGeoJson,
  writeJson,
} from '../lib/sql.ts'
import {
  originValues,
  smoothnessFromSurface,
  smoothnessOrigin,
  surfaceOrigin,
  trafficLight,
} from './origin.ts'

const dataDir = join(import.meta.dir, 'data')
const outputDir = join(dataDir, 'output')

// TILDA layers in this order: a way that is in several layers counts once, in the first.
const layers = ['bikelanes', 'roads', 'roadsPathClasses'] as const

const outputColumns = [
  'id',
  'osm_id',
  'quelle',
  'road',
  'category',
  'name',
  'ampel',
  'surface',
  'surface_herkunft',
  'surface_source',
  'surface_confidence',
  'smoothness',
  'smoothness_herkunft',
  'smoothness_aus_surface',
  'smoothness_source',
  'smoothness_confidence',
  'mapillary_coverage',
  'laenge_m',
  'anteil_am_netz',
  'netz_lfd_nr',
  'netz_element_nr',
  'netz_radverkehrsnetz',
  'netz_strassenklasse',
  'netz_bezirksnummer',
  'netz_strassenname',
  'netz_bearbeitet_2025',
  'osm_link',
]

const wayColumns = [
  'id',
  'osm_id',
  'road',
  'name',
  'surface',
  'surface_source',
  'surface_confidence',
  'smoothness',
  'smoothness_source',
  'smoothness_confidence',
  'mapillary_coverage',
]

/** All ways of the three TILDA layers, a way that is in several layers once. */
async function loadWays(db: Db, paths: Record<(typeof layers)[number], string>) {
  const selects: string[] = []
  for (const [order, layer] of layers.entries()) {
    const path = paths[layer]
    const hasCategory = layer === 'bikelanes'
    selects.push(`
      SELECT ${order} AS layer_order, ${sqlString(layer)} AS quelle, OGC_FID AS fid, ${wayColumns.join(', ')},
             ${hasCategory ? 'category' : 'NULL::VARCHAR AS category'},
             ${await geometryInWorkingCrs(db, path)} AS geom
      FROM ST_Read(${sqlString(path)})`)
  }
  await db.run(`CREATE OR REPLACE TEMP TABLE _all AS ${selects.join(' UNION ALL ')}`)
  await db.run(`
    CREATE OR REPLACE TABLE ways AS
    SELECT row_number() OVER () AS way_id, * EXCLUDE (rn, layer_order, fid)
    FROM (
      SELECT *, row_number() OVER (PARTITION BY id ORDER BY layer_order, fid) AS rn FROM _all
    ) WHERE rn = 1`)
  log('smoothness', `${await count(db, 'SELECT 1 FROM ways')} TILDA ways loaded`)
}

/** Origin and traffic light via lookup tables, so the rules stay in origin.ts. */
async function addOrigins(db: Db) {
  const mappingRows = (mapping: Record<string, string>) =>
    Object.entries(mapping).map(([source, herkunft]) => ({ source, herkunft }))
  const columns = { source: 'VARCHAR', herkunft: 'VARCHAR' }
  await createTableFromRows(db, '_surface_origin', mappingRows(surfaceOrigin), columns)
  await createTableFromRows(db, '_smoothness_origin', mappingRows(smoothnessOrigin), columns)
  await createTableFromRows(
    db,
    '_from_surface',
    [...smoothnessFromSurface].map((source) => ({ source })),
    { source: 'VARCHAR' },
  )
  const ampelRows = originValues.surface.flatMap((surface) =>
    originValues.smoothness.map((smoothness) => ({
      surface,
      smoothness,
      ampel: trafficLight(surface, smoothness),
    })),
  )
  await createTableFromRows(db, '_ampel', ampelRows, {
    surface: 'VARCHAR',
    smoothness: 'VARCHAR',
    ampel: 'VARCHAR',
  })

  // Values that the mapping does not know become `unbekannt`; say so
  for (const [column, mapping] of [
    ['surface_source', surfaceOrigin],
    ['smoothness_source', smoothnessOrigin],
  ] as const) {
    const unknown = await query<{ value: string }>(
      db,
      `SELECT DISTINCT ${column} AS value FROM along
       WHERE ${column} IS NOT NULL AND ${column} <> '' AND ${column} NOT IN (${Object.keys(mapping).map(sqlString).join(', ')})`,
    )
    if (unknown.length > 0) {
      log(
        'smoothness',
        `unknown ${column} values: ${unknown.map((row) => row.value).join(', ')} -> unbekannt`,
      )
    }
  }

  const fallback = (column: string) =>
    `CASE WHEN a.${column} IS NULL OR a.${column} = '' THEN 'fehlt' ELSE 'unbekannt' END`
  await db.run(`
    CREATE OR REPLACE TABLE _origins AS
    SELECT a.*,
           round(ST_Length(a.geom), 1) AS laenge_m,
           coalesce(so.herkunft, ${fallback('surface_source')}) AS surface_herkunft,
           coalesce(mo.herkunft, ${fallback('smoothness_source')}) AS smoothness_herkunft,
           fs.source IS NOT NULL AS smoothness_aus_surface
    FROM along a
    LEFT JOIN _surface_origin so ON so.source = a.surface_source
    LEFT JOIN _smoothness_origin mo ON mo.source = a.smoothness_source
    LEFT JOIN _from_surface fs ON fs.source = a.smoothness_source`)
  await db.run(`
    CREATE OR REPLACE TABLE result AS
    SELECT r.*, l.ampel,
           'https://www.openstreetmap.org/' || split_part(r.id, '/', 1) || '/' || split_part(r.id, '/', 2) AS osm_link
    FROM _origins r
    JOIN _ampel l ON l.surface = r.surface_herkunft AND l.smoothness = r.smoothness_herkunft`)
}

type KmTable = Record<string, Record<string, number>>

/** Kilometres per row key and column key; rows without a key are left out, empty cells are 0. */
async function kmTable(db: Db, table: string, by: string, column = 'ampel'): Promise<KmTable> {
  const rows = await query<{ by: string; col: string; metres: number }>(
    db,
    `SELECT ${by}::VARCHAR AS by, ${column}::VARCHAR AS col, sum(laenge_m)::DOUBLE AS metres
     FROM ${table} WHERE ${by} IS NOT NULL AND ${column} IS NOT NULL GROUP BY 1, 2`,
  )
  const keys = [...new Set(rows.map((row) => row.by))].sort()
  const columns = [...new Set(rows.map((row) => row.col))].sort()
  return Object.fromEntries(
    keys.map((key) => [
      key,
      Object.fromEntries(
        columns.map((col) => [
          col,
          km(rows.find((row) => row.by === key && row.col === col)?.metres ?? 0),
        ]),
      ),
    ]),
  )
}

async function kmBy(db: Db, table: string, by: string) {
  const rows = await query<{ key: string; metres: number }>(
    db,
    `SELECT ${by}::VARCHAR AS key, sum(laenge_m)::DOUBLE AS metres FROM ${table}
     WHERE ${by} IS NOT NULL GROUP BY 1 ORDER BY 1`,
  )
  return Object.fromEntries(rows.map((row) => [row.key, km(row.metres)]))
}

async function totalKm(db: Db, table: string) {
  const [row] = await query<{ metres: number }>(
    db,
    `SELECT sum(laenge_m)::DOUBLE AS metres FROM ${table}`,
  )
  return km(row?.metres ?? 0)
}

export async function run() {
  const db = await openDb()
  const inputs = {
    network: await resolveInput(dataDir, renNetzSpec),
    bikelanes: await resolveInput(dataDir, tildaSpec('bikelanes')),
    roads: await resolveInput(dataDir, tildaSpec('roads')),
    roadsPathClasses: await resolveInput(dataDir, tildaSpec('roadsPathClasses')),
  }
  await loadNetwork(db, inputs.network.path)
  await loadWays(db, {
    bikelanes: inputs.bikelanes.path,
    roads: inputs.roads.path,
    roadsPathClasses: inputs.roadsPathClasses.path,
  })
  await waysAlongNetwork(db, 'ways', 'along')
  await addOrigins(db)

  const select = `SELECT ${outputColumns.join(', ')}, geom FROM result ORDER BY way_id`
  const wege = await writeGeoJson(db, select, join(outputDir, 'wege.geojson'))
  log('smoothness', `wege.geojson: ${wege} features`)
  const fromSurface = await writeGeoJson(
    db,
    `SELECT ${outputColumns.join(', ')}, geom FROM result WHERE smoothness_aus_surface ORDER BY way_id`,
    join(outputDir, 'smoothness_aus_surface.geojson'),
  )
  log('smoothness', `smoothness_aus_surface.geojson: ${fromSurface} features`)

  await db.run(
    'CREATE OR REPLACE TABLE from_surface AS SELECT * FROM result WHERE smoothness_aus_surface',
  )
  const ampelKm = await kmBy(db, 'result', 'ampel')
  const statistik = {
    lauf: today(),
    eingaenge: Object.fromEntries(
      Object.entries(inputs).map(([name, input]) => [name, input.info]),
    ),
    parameter: { crs },
    wege: await count(db, 'SELECT 1 FROM result'),
    km: await totalKm(db, 'result'),
    ampel_km: ampelKm,
    surface_herkunft_km: await kmBy(db, 'result', 'surface_herkunft'),
    smoothness_herkunft_km: await kmBy(db, 'result', 'smoothness_herkunft'),
    ampel_nach_layer_km: await kmTable(db, 'result', 'quelle'),
    ampel_nach_radverkehrsnetz_km: await kmTable(db, 'result', 'netz_radverkehrsnetz'),
    ampel_nach_bezirk_km: await kmTable(db, 'result', 'netz_bezirksnummer'),
    surface_x_smoothness_km: await kmTable(db, 'result', 'surface_herkunft', 'smoothness_herkunft'),
    smoothness_aus_surface: {
      wege: await count(db, 'SELECT 1 FROM from_surface'),
      km: await totalKm(db, 'from_surface'),
      nach_surface_und_geschaetzter_smoothness_km: await kmTable(
        db,
        'from_surface',
        'surface',
        'smoothness',
      ),
      nach_layer_km: await kmBy(db, 'from_surface', 'quelle'),
      nach_radverkehrsnetz_km: await kmBy(db, 'from_surface', 'netz_radverkehrsnetz'),
    },
  }
  await writeJson(statistik, join(outputDir, 'statistik.json'))
  log('smoothness', `ampel km ${JSON.stringify(ampelKm)} (${roundTo(statistik.km, 1)} km in total)`)
}

if (import.meta.main) await run()
