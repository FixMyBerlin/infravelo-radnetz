import { copyFile } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, hasFlag, log, refresh, today } from '../lib/cli.ts'
import { openDb, query, type Db } from '../lib/db.ts'
import {
  exists,
  fetchToFile,
  newestDated,
  renNetzSpec,
  resolveInput,
  senatSpec,
  tildaApiKey,
  tildaSpec,
  exportFileName,
  type InputSpec,
} from '../lib/inputs.ts'
import { loadNetwork } from '../lib/network.ts'
import { crs } from '../lib/params.ts'
import { radnetzFiles, radnetzPath } from '../lib/paths.ts'
import {
  count,
  createTableFromRows,
  km,
  keyValue,
  roundTo,
  writeCsv,
  writeGeoJson,
  writeJson,
} from '../lib/sql.ts'
import { classifyDeviation } from './classify.ts'
import { comparePoint, type PointInput } from './compare.ts'
import { addEvidence } from './evidence.ts'
import {
  checkStatuses,
  mapillaryParams,
  params,
  recordingStatuses,
  routingUrl,
  sqlList,
} from './params.ts'
import { buildSegments, median, type PointRow } from './segments.ts'
import {
  defineMacros,
  loadLines,
  loadParts,
  loadRoadWays,
  matchDetailnetzAndSenat,
  readPoints,
  readSenatLines,
  samplePoints,
} from './spatial.ts'

const dataDir = join(import.meta.dir, 'data')
const outputDir = join(dataDir, 'output')

const routingSpec: InputSpec = {
  name: 'routing.gpkg',
  load: async (target) => {
    const response = await fetchToFile(`${routingUrl}?format=gpkg&apiKey=${tildaApiKey()}`, target)
    return `TILDA export ${exportFileName(response) ?? 'routing'}`
  },
}

/** The Detailnetz (reference network of the Senate data set) is a local file of this repository (`data/`). */
const detailnetzSpec: InputSpec = {
  name: 'detailnetz.fgb',
  load: async (target) => {
    const folder = radnetzPath(radnetzFiles.detailnetzFolder)
    const name = await newestDated(folder, 'Berlin Straßenabschnitte Detailnetz', 'fgb')
    if (!name || !(await exists(join(folder, name))))
      throw new Error(`No Detailnetz file in ${folder}`)
    await copyFile(join(folder, name), target)
    return name
  },
}

const vizsimSpec: InputSpec = {
  name: 'vizsim/mapillary_traffic-signs_DE-BE_latest.parquet',
  load: async (target) => {
    await fetchToFile(mapillaryParams.vizsimUrl, target)
    return mapillaryParams.vizsimUrl
  },
}

const pointStatusColumns = {
  pt_id: 'INTEGER',
  status: 'VARCHAR',
  status_einfach: 'VARCHAR',
  erfassung: 'VARCHAR',
  osm_maxspeed: 'INTEGER',
  senat_maxspeed: 'INTEGER',
  diff_kmh: 'INTEGER',
  senat_quelle: 'VARCHAR',
  senat_werte: 'VARCHAR',
  senat_grund: 'VARCHAR',
  osm_bedingung: 'VARCHAR',
  senat_bedingung: 'VARCHAR',
  bedingung_status: 'VARCHAR',
  senat_gisid: 'VARCHAR',
}

const segmentColumns = {
  seg: 'INTEGER',
  part: 'INTEGER',
  von: 'DOUBLE',
  bis: 'DOUBLE',
  punkte: 'INTEGER',
  status: 'VARCHAR',
  tilda_id: 'VARCHAR',
  osm_id: 'BIGINT',
  name: 'VARCHAR',
  road: 'VARCHAR',
  art: 'VARCHAR',
  oneway: 'VARCHAR',
  osm_maxspeed: 'INTEGER',
  osm_quelle: 'VARCHAR',
  osm_bedingung: 'VARCHAR',
  senat_maxspeed: 'INTEGER',
  senat_quelle: 'VARCHAR',
  senat_grund: 'VARCHAR',
  senat_bedingung: 'VARCHAR',
  senat_gisid: 'VARCHAR',
  element_nr: 'VARCHAR',
  diff_kmh: 'INTEGER',
  erfassung: 'VARCHAR',
  netz_lfd_nr: 'BIGINT',
  netz_radverkehrsnetz: 'VARCHAR',
  netz_bezirksnummer: 'BIGINT',
  netz_bearbeitet_2025: 'VARCHAR',
  netz_hauptverkehrsstrasse: 'VARCHAR',
  abstand_median_m: 'DOUBLE',
}

/** Compares every point in TypeScript and writes the result to the table `point_results`. */
async function comparePoints(db: Db, classify: boolean) {
  const records = await readPoints(db)
  const senatByPoint = await readSenatLines(db)
  const rows: PointRow[] = []
  const results: Record<string, unknown>[] = []
  // Median distance of the points of a way to the Detailnetz edges they matched: a way far from its edge
  // is probably not in the Detailnetz itself (see `params.farFromEdgeM`)
  const edgeDistances = new Map<string, number[]>()
  for (const record of records) {
    if (record.edge_dist === null) continue
    const key = String(record.osm_id ?? record.id)
    edgeDistances.set(key, [...(edgeDistances.get(key) ?? []), record.edge_dist])
  }
  const edgeMedian = new Map(
    [...edgeDistances].map(([key, values]) => [key, roundTo(median(values)!, 1)]),
  )
  for (const record of records) {
    const input: PointInput = {
      elementNr: record.element_nr,
      maxspeed: record.maxspeed,
      forward: record.forward,
      backward: record.backward,
      conditional: record.conditional,
      senatLines: senatByPoint.get(record.pt_id) ?? [],
    }
    const comparison = comparePoint(input)
    const { status, erfassung } = classify
      ? classifyDeviation(input, comparison)
      : { status: comparison.basisStatus, erfassung: null }
    const result = {
      pt_id: record.pt_id,
      status,
      status_einfach: comparison.basisStatus,
      erfassung,
      osm_maxspeed: comparison.osmMaxspeed,
      senat_maxspeed: comparison.senatMaxspeed,
      diff_kmh: comparison.diffKmh,
      senat_quelle: comparison.senatQuelle,
      senat_werte: comparison.senatValues.length > 0 ? comparison.senatValues.join(';') : null,
      senat_grund: comparison.senatGrund,
      osm_bedingung: comparison.osmBedingung,
      senat_bedingung: comparison.senatBedingung,
      bedingung_status: comparison.bedingungStatus,
      senat_gisid: comparison.senatGisid,
    }
    results.push(result)
    rows.push({
      ptId: record.pt_id,
      part: record.part,
      dist: record.dist,
      status,
      osmMaxspeed: comparison.osmMaxspeed,
      senatMaxspeed: comparison.senatMaxspeed,
      attributes: {
        tilda_id: record.id,
        osm_id: record.osm_id,
        name: record.name,
        road: record.road,
        art: record.art,
        oneway: record.oneway,
        osm_maxspeed: comparison.osmMaxspeed,
        osm_quelle: record.maxspeed_source,
        osm_bedingung: comparison.osmBedingung,
        senat_maxspeed: comparison.senatMaxspeed,
        senat_quelle: comparison.senatQuelle,
        senat_grund: comparison.senatGrund,
        senat_bedingung: comparison.senatBedingung,
        senat_gisid: comparison.senatGisid,
        element_nr: record.element_nr,
        diff_kmh: comparison.diffKmh,
        erfassung,
        netz_lfd_nr: record.netz_lfd_nr,
        netz_radverkehrsnetz: record.netz_radverkehrsnetz,
        netz_bezirksnummer: record.netz_bezirksnummer,
        netz_bearbeitet_2025: record.netz_bearbeitet_2025,
        netz_hauptverkehrsstrasse: record.netz_hauptverkehrsstrasse,
        abstand_median_m: edgeMedian.get(String(record.osm_id ?? record.id)) ?? null,
      },
    })
  }
  await createTableFromRows(db, 'point_results', results, pointStatusColumns)
  return rows
}

/** Sections as lines: the stretch around the first to the last point of a section, half a step on each side. */
async function createSegments(db: Db, rows: PointRow[]) {
  const segments = buildSegments(rows, [...checkStatuses, ...recordingStatuses])
  await createTableFromRows(
    db,
    'seg_rows',
    segments.map((segment) => ({
      seg: segment.seg,
      part: segment.part,
      von: segment.von,
      bis: segment.bis,
      punkte: segment.punkte,
      status: segment.status,
      ...segment.attributes,
    })),
    segmentColumns,
  )
  const half = params.stepM / 2
  await db.run(`
    CREATE OR REPLACE TABLE segments AS
    SELECT s.seg, s.punkte, s.status, s.tilda_id, s.osm_id, s.name, s.road, s.art, s.oneway, s.osm_maxspeed,
           s.osm_quelle, s.osm_bedingung, s.senat_maxspeed, s.senat_quelle, s.senat_grund, s.senat_bedingung,
           s.senat_gisid, s.element_nr, s.diff_kmh, s.erfassung, s.netz_lfd_nr, s.netz_radverkehrsnetz,
           s.netz_bezirksnummer, s.netz_bearbeitet_2025, s.netz_hauptverkehrsstrasse, s.abstand_median_m,
           round(ST_Length(g.geom)) AS laenge_m,
           s.tilda_id || '@' || CAST(CAST(floor(s.von) AS INTEGER) AS VARCHAR) AS id,
           'https://www.openstreetmap.org/way/' || CAST(s.osm_id AS VARCHAR) AS osm_link,
           'https://www.mapillary.com/app/?lat=' || printf('%.6f', ST_Y(c.geom))
             || '&lng=' || printf('%.6f', ST_X(c.geom)) || '&z=18' AS mapillary_link,
           g.geom, ST_Length(g.geom) AS len
    FROM seg_rows s
    JOIN parts p USING (part)
    CROSS JOIN LATERAL (
      SELECT ST_LineSubstring(p.geom, frac(greatest(0.0, s.von - ${half}), p.len), frac(s.bis + ${half}, p.len)) AS geom
    ) g
    CROSS JOIN LATERAL (
      SELECT ST_LineInterpolatePoint(ST_Transform(g.geom, ${`'${crs}'`}, 'EPSG:4326', always_xy := true), 0.5) AS geom
    ) c
    ORDER BY s.seg`)
}

const segmentOutput = `
  punkte, status, tilda_id, osm_id, name, road, art, oneway, osm_maxspeed, osm_quelle, osm_bedingung,
  senat_maxspeed, senat_quelle, senat_grund, senat_bedingung, senat_gisid, element_nr, diff_kmh,
  netz_lfd_nr, netz_radverkehrsnetz, netz_bezirksnummer, netz_bearbeitet_2025, netz_hauptverkehrsstrasse,
  abstand_median_m, laenge_m, id, osm_link, mapillary_link`

const evidenceOutput = `
  mapillary_schilder, mapillary_ids, mapillary_zuletzt, mapillary_urteil, mapillary_urteil_vizsim,
  mapillary_quelle, pruefen`

/** Kilometres per group of a table with `laenge_m`. */
function groupKm(table: string, key: string, where = 'true') {
  return `SELECT ${key}::VARCHAR AS key, round(sum(laenge_m) / 1000, 1)::DOUBLE AS value
          FROM ${table} WHERE ${where} AND ${key} IS NOT NULL GROUP BY 1 ORDER BY 1`
}

async function radvorrangnetz(db: Db) {
  const groups: [string, string][] = [
    ['gesamt', 'true'],
    ...(
      await query<{ key: string }>(
        db,
        `
      SELECT DISTINCT CASE netz_hauptverkehrsstrasse WHEN 'ja' THEN 'hauptstrasse' WHEN 'nein' THEN 'nebenstrasse'
                                                    ELSE 'unbekannt' END AS key
      FROM abweichungen WHERE netz_radverkehrsnetz = 'Radvorrangnetz' ORDER BY 1`,
      )
    ).map(({ key }): [string, string] => [
      key,
      key === 'unbekannt'
        ? "netz_hauptverkehrsstrasse IS DISTINCT FROM 'ja' AND netz_hauptverkehrsstrasse IS DISTINCT FROM 'nein'"
        : `netz_hauptverkehrsstrasse = '${key === 'hauptstrasse' ? 'ja' : 'nein'}'`,
    ]),
  ]
  const out: Record<string, unknown> = {}
  for (const [name, where] of groups) {
    const filter = `netz_radverkehrsnetz = 'Radvorrangnetz' AND ${where}`
    const [total] = await query<{ km: number; n: number }>(
      db,
      `SELECT round(coalesce(sum(laenge_m), 0) / 1000, 1)::DOUBLE AS km, count(*)::INTEGER AS n
       FROM abweichungen WHERE ${filter}`,
    )
    out[name] = {
      km: total?.km,
      abschnitte: total?.n,
      urteil_km: await keyValue(db, groupKm('abweichungen', 'mapillary_urteil', filter)),
      pruefen_km: await keyValue(db, groupKm('abweichungen', 'pruefen', filter)),
    }
  }
  return out
}

async function statistics(
  db: Db,
  inputs: Record<string, { info: unknown }>,
  withMapillary: boolean,
) {
  const perPointKm = params.stepM / 1000
  const statusKm = async (column: string) => {
    const rows = await query<{ key: string; n: number }>(
      db,
      `SELECT ${column} AS key, count(*)::INTEGER AS n FROM point_results GROUP BY 1 ORDER BY n DESC`,
    )
    return Object.fromEntries(rows.map((row) => [row.key, roundTo(row.n * perPointKm, 1)]))
  }
  const [totals] = await query<{ points: number; derived: number }>(
    db,
    `SELECT count(*)::INTEGER AS points,
            sum((w.maxspeed_source = 'inferred_from_highway')::INTEGER)::INTEGER AS derived
     FROM points p JOIN parts w USING (part)`,
  )
  const [deviations] = await query<{ n: number; metres: number }>(
    db,
    'SELECT count(*)::INTEGER AS n, coalesce(sum(laenge_m), 0)::DOUBLE AS metres FROM abweichungen',
  )
  const pairs = await keyValue(
    db,
    `SELECT coalesce(osm_maxspeed::VARCHAR, 'fehlt') || ' (OSM) / ' || senat_maxspeed || ' (Senat)' AS key,
            round(sum(laenge_m) / 1000, 1)::DOUBLE AS value
     FROM abweichungen GROUP BY 1 ORDER BY value DESC, key LIMIT 15`,
  )
  // Ways far from their Detailnetz edge that only deviate because the edge says "50" (no Senate line):
  // probably a second carriageway that is not in the Detailnetz. The task list leaves them out.
  const farFilter = `abstand_median_m > ${params.farFromEdgeM} AND senat_quelle = 'implizit_50'`
  const far = async (extra: string) => {
    const [row] = await query<{ sections: number; ways: number; km: number }>(
      db,
      `SELECT count(*)::INTEGER AS sections, count(DISTINCT osm_id)::INTEGER AS ways,
              round(coalesce(sum(laenge_m), 0) / 1000, 1)::DOUBLE AS km
       FROM abweichungen WHERE ${farFilter} AND ${extra}`,
    )
    return { abschnitte: row?.sections, wege: row?.ways, km: row?.km }
  }
  const abweichungen: Record<string, unknown> = {
    abschnitte: deviations?.n,
    km: km(deviations?.metres ?? 0),
    // Median distance to the Detailnetz edge over `farFromEdgeM`, Senate side implicit 50
    weit_vom_detailnetz_implizit_50: {
      gesamt: await far('true'),
      radvorrangnetz_fahrbahn: await far(
        "netz_radverkehrsnetz = 'Radvorrangnetz' AND art = 'fahrbahn'",
      ),
    },
    nach_werten_km: pairs,
    bedingung_km: await keyValue(
      db,
      `SELECT bedingung_status AS key, round(count(*) * ${perPointKm}, 1)::DOUBLE AS value
       FROM point_results WHERE bedingung_status IS NOT NULL GROUP BY 1 ORDER BY value DESC`,
    ),
  }
  if (withMapillary) {
    abweichungen.mapillary_km = await keyValue(db, groupKm('abweichungen', 'mapillary_urteil'))
    abweichungen.mapillary_abschnitte = await keyValue(
      db,
      `SELECT mapillary_urteil AS key, count(*)::INTEGER AS value FROM abweichungen GROUP BY 1 ORDER BY value DESC`,
    )
    abweichungen.mapillary_quelle_km = await keyValue(
      db,
      groupKm('abweichungen', 'mapillary_quelle'),
    )
    abweichungen.pruefen_km = await keyValue(db, groupKm('abweichungen', 'pruefen'))
  }
  const statusBasis = await statusKm('status_einfach')
  const status = await statusKm('status')
  return {
    lauf: today(),
    eingaenge: Object.fromEntries(
      Object.entries(inputs).map(([name, input]) => [name, input.info]),
    ),
    parameter: { ...params, ...mapillaryParams, crs },
    punkte: totals?.points,
    km_nach_status: status,
    // The plain comparison without the two classes `richtungsbezogen` and `zeitlich_begrenzt`
    km_nach_status_einfach: statusBasis,
    km_osm_abgeleitet: roundTo((totals?.derived ?? 0) * perPointKm, 1),
    erfassung: {
      richtungsbezogen_km: status['richtungsbezogen'] ?? 0,
      zeitlich_begrenzt_km: status['zeitlich_begrenzt'] ?? 0,
      grund_km: await keyValue(
        db,
        `SELECT erfassung AS key, round(count(*) * ${perPointKm}, 1)::DOUBLE AS value
         FROM point_results WHERE erfassung IS NOT NULL GROUP BY 1 ORDER BY value DESC`,
      ),
    },
    abweichungen,
    ...(withMapillary ? { radvorrangnetz: await radvorrangnetz(db) } : {}),
  }
}

export async function run() {
  const useMapillary = !hasFlag('no-mapillary')
  const classify = !hasFlag('no-classify')
  const asOf = new Date(flagValue('as-of') ?? today())

  const inputs = {
    network: await resolveInput(dataDir, renNetzSpec),
    roads: await resolveInput(dataDir, tildaSpec('roads')),
    senat: await resolveInput(dataDir, senatSpec),
    routing: await resolveInput(dataDir, routingSpec),
    detailnetz: await resolveInput(dataDir, detailnetzSpec),
    ...(useMapillary ? { vizsim: await resolveInput(dataDir, vizsimSpec) } : {}),
  }

  const db = await openDb()
  await defineMacros(db)
  await loadNetwork(db, inputs.network.path)
  await loadLines(db, 'senat', inputs.senat.path, [
    'gisid',
    'elem_nr',
    'wert_ves',
    'zeit_t',
    'tag_t',
    'durch_t',
    'dann_t',
  ])
  await loadLines(db, 'detailnetz', inputs.detailnetz.path, ['element_nr'])
  await loadRoadWays(db, inputs.routing.path, inputs.roads.path)
  await loadParts(db)
  await samplePoints(db)
  await matchDetailnetzAndSenat(db)

  const rows = await comparePoints(db, classify)
  await createSegments(db, rows)
  const nSegments = await count(
    db,
    `SELECT 1 FROM segments WHERE status IN (${sqlList(checkStatuses)})`,
  )
  log('maxspeed', `${nSegments} deviating sections`)

  if (useMapillary) {
    await addEvidence(db, {
      dataDir,
      vizsimPath: inputs.vizsim!.path,
      asOf,
      useApi: !hasFlag('no-mapillary-api'),
      refreshApi: refresh,
      token: () => {
        const token = process.env.MAPILLARY_TOKEN
        if (!token) throw new Error('MAPILLARY_TOKEN is missing in .env')
        return token
      },
    })
    await db.run(`
      CREATE OR REPLACE TABLE abweichungen AS
      SELECT s.*, e.* EXCLUDE (seg) FROM segments s JOIN evidence e USING (seg)
      WHERE s.status IN (${sqlList(checkStatuses)}) ORDER BY s.seg`)
  } else {
    await db.run(
      `CREATE OR REPLACE TABLE abweichungen AS
       SELECT * FROM segments WHERE status IN (${sqlList(checkStatuses)}) ORDER BY seg`,
    )
  }

  // Output
  const pointSelect = `
    SELECT r.status, r.status_einfach, r.erfassung, r.osm_maxspeed, r.senat_maxspeed, r.diff_kmh, r.senat_quelle,
           r.senat_werte, r.senat_grund, r.osm_bedingung, r.senat_bedingung, r.bedingung_status,
           w.maxspeed_source AS osm_quelle, w.id AS tilda_id, w.osm_id, w.name, w.road, w.art, b.element_nr,
           r.senat_gisid, w.netz_lfd_nr, w.netz_radverkehrsnetz, w.netz_hauptverkehrsstrasse,
           w.netz_bezirksnummer, w.netz_bearbeitet_2025, p.geom
    FROM points p
    JOIN point_results r USING (pt_id)
    JOIN parts w USING (part)
    LEFT JOIN detail_best db ON db.pt_id = p.pt_id
    LEFT JOIN detailnetz b ON b.lid = db.lid
    ORDER BY p.pt_id`
  log(
    'maxspeed',
    `punkte.geojson: ${await writeGeoJson(db, pointSelect, join(outputDir, 'punkte.geojson'))} points`,
  )
  const columns = `${segmentOutput}${useMapillary ? `, ${evidenceOutput}` : ''}`
  log(
    'maxspeed',
    `abweichungen.geojson: ${await writeGeoJson(db, `SELECT ${columns}, geom FROM abweichungen ORDER BY seg`, join(outputDir, 'abweichungen.geojson'))} sections`,
  )
  await writeCsv(
    db,
    `SELECT ${columns} FROM abweichungen ORDER BY seg`,
    join(outputDir, 'abweichungen.csv'),
  )
  // Cases that come from how OSM records the value: not errors, listed for reference
  const erfassungColumns = `${segmentOutput}, erfassung`
  await writeGeoJson(
    db,
    `SELECT ${erfassungColumns}, geom FROM segments WHERE status IN (${sqlList(recordingStatuses)}) ORDER BY seg`,
    join(outputDir, 'erfassung.geojson'),
  )
  await writeCsv(
    db,
    `SELECT ${erfassungColumns} FROM segments WHERE status IN (${sqlList(recordingStatuses)}) ORDER BY seg`,
    join(outputDir, 'erfassung.csv'),
  )
  if (useMapillary) {
    const signs = await writeGeoJson(
      db,
      `SELECT sign_id AS id, schild, tempo, object_value, first_seen_at, last_seen_at, aligned_direction,
              quelle, link, geom FROM used_signs ORDER BY sign_id`,
      join(outputDir, 'mapillary_schilder.geojson'),
    )
    log('maxspeed', `mapillary_schilder.geojson: ${signs} signs`)
  }

  const statistik = await statistics(db, inputs, useMapillary)
  await writeJson(statistik, join(outputDir, 'statistik.json'))
  log('maxspeed', 'done')
}

if (import.meta.main) await run()
