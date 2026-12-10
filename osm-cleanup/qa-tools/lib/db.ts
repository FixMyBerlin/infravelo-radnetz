import { DuckDBInstance, type DuckDBConnection } from '@duckdb/node-api'

export type Db = DuckDBConnection

/** In-memory DuckDB with the spatial extension loaded. */
export async function openDb() {
  const instance = await DuckDBInstance.create(':memory:')
  const db = await instance.connect()
  await db.run('INSTALL spatial; LOAD spatial;')
  // Coordinates are always [easting, northing] / [longitude, latitude]
  await db.run('SET geometry_always_xy = true')
  return db
}

/** Rows as plain objects. Cast BIGINT/DECIMAL columns in SQL, they arrive as strings otherwise. */
export async function query<T = Record<string, unknown>>(db: Db, sql: string) {
  const reader = await db.runAndReadAll(sql)
  return reader.getRowObjectsJson() as T[]
}

export function sqlString(value: string) {
  return `'${value.replaceAll("'", "''")}'`
}
