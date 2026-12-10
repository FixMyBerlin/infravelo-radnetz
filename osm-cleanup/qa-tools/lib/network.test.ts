import { afterAll, beforeAll, expect, test } from 'bun:test'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openDb, query, sqlString, type Db } from './db.ts'
import { loadNetwork, waysAlongNetwork } from './network.ts'

// Two network edges in EPSG:25833: A is class III (buffer 15 m), B has no class (buffer 10 m)
const networkSql = `
  SELECT * FROM (VALUES
    (1, 'A', 'III', 'Radvorrangnetz', ST_GeomFromText('LINESTRING(0 0, 100 0)')),
    (2, 'B', NULL, 'Radergänzungsnetz', ST_GeomFromText('LINESTRING(0 1000, 100 1000)'))
  ) t(lfd_nr, element_nr, strassenklasse, radverkehrsnetz, geom)`

const ways = [
  [1, 'along', 'LINESTRING(0 5, 100 5)'],
  [2, 'far away', 'LINESTRING(0 500, 100 500)'],
  [3, 'too short', 'LINESTRING(0 5, 10 5)'],
  [4, 'leaves the buffer', 'LINESTRING(0 0, 0 60)'],
  [5, 'crosses, 75 % inside', 'LINESTRING(50 -20, 50 20)'],
  [6, 'beside B', 'LINESTRING(0 1005, 100 1005)'],
  [7, 'just outside the 15 m buffer', 'LINESTRING(0 16, 100 16)'],
]

let db: Db
let folder: string

beforeAll(async () => {
  db = await openDb()
  folder = await mkdtemp(join(tmpdir(), 'qa-network-'))
  const path = join(folder, 'network.gpkg')
  await db.run(
    `COPY (SELECT lfd_nr, element_nr, strassenklasse, radverkehrsnetz, NULL::BIGINT AS bezirksnummer,
                  NULL::VARCHAR AS strassenname, NULL::VARCHAR AS hauptverkehrsstrasse,
                  NULL::VARCHAR AS bearbeitet_2025, geom FROM (${networkSql}))
     TO ${sqlString(path)} WITH (FORMAT GDAL, DRIVER 'GPKG', SRS 'EPSG:25833')`,
  )
  await loadNetwork(db, path)
  const values = ways
    .map(
      ([id, name, wkt]) =>
        `(${id}, ${sqlString(String(name))}, ST_GeomFromText(${sqlString(String(wkt))}))`,
    )
    .join(', ')
  await db.run(`CREATE TABLE test_ways AS SELECT * FROM (VALUES ${values}) t(way_id, name, geom)`)
  await waysAlongNetwork(db, 'test_ways', 'test_along')
})

afterAll(async () => {
  await rm(folder, { recursive: true, force: true })
})

test('the buffer width follows the street class, edges without a class get 10 m', async () => {
  const rows = await query<{ element_nr: string; puffer_m: number }>(
    db,
    'SELECT element_nr, puffer_m FROM network ORDER BY element_nr',
  )
  expect(rows).toEqual([
    { element_nr: 'A', puffer_m: 15 },
    { element_nr: 'B', puffer_m: 10 },
  ])
})

test('ways that lie mostly inside the buffers and are long enough are selected', async () => {
  const rows = await query<{ way_id: number }>(
    db,
    'SELECT way_id::INTEGER AS way_id FROM test_along ORDER BY way_id',
  )
  expect(rows.map((row) => row.way_id)).toEqual([1, 5, 6])
})

test('the share inside the buffers is reported', async () => {
  const rows = await query<{ way_id: number; anteil_am_netz: number }>(
    db,
    'SELECT way_id::INTEGER AS way_id, anteil_am_netz FROM test_along ORDER BY way_id',
  )
  expect(rows.map((row) => row.anteil_am_netz)).toEqual([1, 0.75, 1])
})

test('a way gets the attributes of the network edge nearest to its midpoint', async () => {
  const rows = await query<{
    way_id: number
    netz_element_nr: string
    netz_radverkehrsnetz: string
  }>(
    db,
    'SELECT way_id::INTEGER AS way_id, netz_element_nr, netz_radverkehrsnetz FROM test_along ORDER BY way_id',
  )
  expect(rows.map((row) => row.netz_element_nr)).toEqual(['A', 'A', 'B'])
  expect(rows[2]?.netz_radverkehrsnetz).toBe('Radergänzungsnetz')
})
