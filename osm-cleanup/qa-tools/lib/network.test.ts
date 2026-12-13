import { afterAll, beforeAll, expect, test } from 'bun:test'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { openDb, query, sqlString, type Db } from './db.ts'
import { waysInDatensatzB } from './network.ts'

// Segments of Datensatz B: way 1 lies on two edges (longer on A), way 2 only in the `tilda_ids` of a merged segment
const segmentsSql = `
  SELECT * FROM (VALUES
    ('A', 'Radvorrangnetz', '05', 'Astraße', 'ja', 80.0, 'way/1', NULL),
    ('B', 'Radergänzungsnetz', '04', 'Bstraße', 'nein', 20.0, 'way/1', NULL),
    ('B', 'Radergänzungsnetz', '04', 'Bstraße', 'nein', 30.0, 'way/3', 'way/3;way/2'),
    ('C', 'Radvorrangnetz', '05', NULL, 'nein', 10.0, 'way/4/cycleway/left', NULL)
  ) t(element_nr, radverkehrsnetz, "Bezirksnummer", strassenname, hauptverkehrsstrasse, "Länge", tilda_id, tilda_ids)`

let db: Db
let folder: string

beforeAll(async () => {
  db = await openDb()
  folder = await mkdtemp(join(tmpdir(), 'qa-network-'))
  const path = join(folder, 'b.fgb')
  await db.run(
    `COPY (SELECT *, ST_GeomFromText('LINESTRING(0 0, 1 1)') AS geom FROM (${segmentsSql}))
     TO ${sqlString(path)} WITH (FORMAT GDAL, DRIVER 'FlatGeobuf', SRS 'EPSG:25833')`,
  )
  await db.run(`CREATE TABLE test_ways AS SELECT * FROM (VALUES
    (1, 'way/1'), (2, 'way/2'), (3, 'way/3'), (4, 'way/4/cycleway/left'), (5, 'way/5')) t(way_id, id)`)
  await waysInDatensatzB(db, 'test_ways', 'test_b', 'id', path)
})

afterAll(async () => {
  await rm(folder, { recursive: true, force: true })
})

test('the ways of the network are the ways Datensatz B names, in tilda_id or tilda_ids', async () => {
  const rows = await query<{ way_id: number }>(
    db,
    'SELECT way_id::INTEGER AS way_id FROM test_b ORDER BY way_id',
  )
  expect(rows.map((row) => row.way_id)).toEqual([1, 2, 3, 4])
})

test('a way gets the attributes of B with the most length on it', async () => {
  const rows = await query<{ way_id: number; netz_element_nr: string; netz_bezirksnummer: string }>(
    db,
    'SELECT way_id::INTEGER AS way_id, netz_element_nr, netz_bezirksnummer FROM test_b ORDER BY way_id',
  )
  expect(rows[0]).toEqual({ way_id: 1, netz_element_nr: 'A', netz_bezirksnummer: '05' })
  expect(rows[1]).toEqual({ way_id: 2, netz_element_nr: 'B', netz_bezirksnummer: '04' })
})
