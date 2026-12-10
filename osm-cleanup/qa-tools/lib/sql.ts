import { mkdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { query, sqlString, type Db } from './db.ts'
import { crs } from './params.ts'

/**
 * SQL expression for the geometry of a vector file in the working CRS.
 * ST_Read hands out the coordinates as stored, so the CRS comes from the file's metadata.
 */
export async function geometryInWorkingCrs(db: Db, path: string, column = 'geom') {
  const [meta] = await query<{
    layers: { geometry_fields: { crs?: { auth_name: string; auth_code: string } }[] }[]
  }>(db, `SELECT layers FROM ST_Read_Meta(${sqlString(path)})`)
  const source = meta?.layers[0]?.geometry_fields[0]?.crs
  const sourceCrs = source ? `${source.auth_name}:${source.auth_code}` : crs
  if (sourceCrs === crs) return column
  return `ST_Transform(${column}, ${sqlString(sourceCrs)}, ${sqlString(crs)}, always_xy := true)`
}

/** Creates a table from objects. `columns` gives the DuckDB type of every column. */
export async function createTableFromRows(
  db: Db,
  table: string,
  rows: Record<string, unknown>[],
  columns: Record<string, string>,
) {
  const spec = Object.entries(columns)
    .map(([name, type]) => `${sqlString(name)}: ${sqlString(type)}`)
    .join(', ')
  if (rows.length === 0) {
    const empty = Object.entries(columns)
      .map(([name, type]) => `NULL::${type} AS "${name}"`)
      .join(', ')
    await db.run(`CREATE OR REPLACE TABLE ${table} AS SELECT ${empty} WHERE false`)
    return
  }
  const tmp = join(tmpdir(), `rows-${crypto.randomUUID()}.ndjson`)
  await writeFile(tmp, rows.map((row) => JSON.stringify(row)).join('\n'))
  try {
    await db.run(
      `CREATE OR REPLACE TABLE ${table} AS
       SELECT * FROM read_json(${sqlString(tmp)}, format = 'newline_delimited', columns = {${spec}})`,
    )
  } finally {
    await rm(tmp, { force: true })
  }
}

/**
 * Writes a query with a `geom` column (working CRS) as GeoJSON in WGS84 with 7 decimals.
 * Returns the number of features.
 */
export async function writeGeoJson(db: Db, select: string, path: string) {
  await mkdir(dirname(path), { recursive: true })
  await rm(path, { force: true })
  await db.run(
    `COPY (
       SELECT * EXCLUDE (geom), ST_Transform(geom, ${sqlString(crs)}, 'EPSG:4326', always_xy := true) AS geom
       FROM (${select})
     ) TO ${sqlString(path)} WITH (FORMAT GDAL, DRIVER 'GeoJSON', LAYER_CREATION_OPTIONS ('COORDINATE_PRECISION=7'))`,
  )
  return count(db, select)
}

export async function writeCsv(db: Db, select: string, path: string) {
  await mkdir(dirname(path), { recursive: true })
  await db.run(`COPY (${select}) TO ${sqlString(path)} (FORMAT csv, HEADER)`)
}

export async function writeJson(data: unknown, path: string) {
  await mkdir(dirname(path), { recursive: true })
  await writeFile(path, `${JSON.stringify(data, null, 2)}\n`)
}

export async function count(db: Db, select: string) {
  const [row] = await query<{ n: number }>(db, `SELECT count(*)::INTEGER AS n FROM (${select})`)
  return row?.n ?? 0
}

export function roundTo(value: number, digits = 1) {
  const factor = 10 ** digits
  return Math.round(value * factor) / factor
}

/** Kilometres of a metre sum, rounded to 0.1. */
export function km(metres: number) {
  return roundTo(metres / 1000, 1)
}

/** `{ key: value }` from a query with two columns `key` and `value`. */
export async function keyValue(db: Db, select: string) {
  const rows = await query<{ key: string | null; value: number }>(db, select)
  return Object.fromEntries(rows.map((row) => [String(row.key), row.value]))
}
