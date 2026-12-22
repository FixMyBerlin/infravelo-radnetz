import { log } from './cli.ts'
import { query, sqlString, type Db } from './db.ts'
import { networkColumns } from './params.ts'
import { radnetzFiles, radnetzPath } from './paths.ts'

/**
 * The OSM ways of the network are the ways Datensatz B names: the processing matched them to the network, and B is
 * what is delivered. A segment names its way in `tilda_id`, merged segments name more in `tilda_ids` (`;`).
 *
 * `ways` needs the columns `way_id` (unique) and `idColumn` with the TILDA id (`way/<id>` or
 * `way/<id>/cycleway/<side>`). The result table has all columns of `ways` and the attributes of the way in B with the
 * prefix `netz_` (`networkColumns`): those of the combination with the most length on the way.
 */
export async function waysInDatensatzB(
  db: Db,
  ways: string,
  result: string,
  idColumn = 'id',
  datensatzB = radnetzPath(radnetzFiles.datensatzBRen),
) {
  const attributes = networkColumns.map((column) => `"${bColumn[column]}" AS ${column}`).join(', ')
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _b_ids AS
    SELECT trim(t.tilda_id) AS tilda_id, s.* EXCLUDE (ids)
    FROM (
      SELECT ${attributes}, "Länge"::DOUBLE AS laenge,
             list_distinct(list_concat([tilda_id], string_split(coalesce(tilda_ids, ''), ';'))) AS ids
      FROM ST_Read(${sqlString(datensatzB)})
    ) s, unnest(s.ids) AS t(tilda_id)
    WHERE t.tilda_id IS NOT NULL AND trim(t.tilda_id) <> ''`)
  const columns = networkColumns.join(', ')
  await db.run(`
    CREATE OR REPLACE TEMP TABLE _b_ways AS
    SELECT tilda_id, ${columns} FROM (
      SELECT tilda_id, ${columns},
             row_number() OVER (PARTITION BY tilda_id ORDER BY sum(laenge) DESC, ${columns}) AS rank
      FROM _b_ids GROUP BY tilda_id, ${columns}
    ) WHERE rank = 1`)
  const prefixed = networkColumns.map((column) => `b.${column} AS netz_${column}`).join(', ')
  await db.run(`
    CREATE OR REPLACE TABLE ${result} AS
    SELECT w.*, ${prefixed}
    FROM ${ways} w JOIN _b_ways b ON b.tilda_id = w.${idColumn}
    ORDER BY w.way_id`)
  const [row] = await query<{ n: number }>(db, `SELECT count(*)::INTEGER AS n FROM ${result}`)
  log('network', `${row?.n} ways named in Datensatz B`)
}

/** All TILDA ids Datensatz B names. */
export async function datensatzBIds(db: Db, datensatzB = radnetzPath(radnetzFiles.datensatzBRen)) {
  const rows = await query<{ id: string }>(
    db,
    `SELECT DISTINCT trim(id) AS id FROM (
       SELECT unnest(list_concat([tilda_id], string_split(coalesce(tilda_ids, ''), ';'))) AS id
       FROM ST_Read(${sqlString(datensatzB)}))
     WHERE id IS NOT NULL`,
  )
  return new Set(rows.map((row) => row.id))
}

/** Column of Datensatz B per network attribute. */
const bColumn: Record<(typeof networkColumns)[number], string> = {
  element_nr: 'element_nr',
  radverkehrsnetz: 'radverkehrsnetz',
  bezirksnummer: 'Bezirksnummer',
  strassenname: 'strassenname',
  hauptverkehrsstrasse: 'hauptverkehrsstrasse',
}
