import { join } from 'node:path'
import { log } from '../lib/cli.ts'
import { query, sqlString, type Db } from '../lib/db.ts'
import { count, createTableFromRows } from '../lib/sql.ts'
import {
  fetchBbox,
  mapParallel,
  needsDirection,
  objectValues,
  signLabel,
  signSpeed,
  summarizeSigns,
  tileBbox,
  tilesFor,
  verdict,
  windowStart,
  type ApiFeature,
  type SegmentSigns,
  type SignPair,
  type Verdict,
} from './mapillary.ts'
import { checkStatuses, mapillaryParams, params, sqlList } from './params.ts'

type SegmentRecord = {
  seg: number
  oneway: string | null
  osm_maxspeed: number | null
  senat_maxspeed: number | null
}

export type EvidenceOptions = {
  dataDir: string
  vizsimPath: string
  asOf: Date
  useApi: boolean
  refreshApi: boolean
  token: () => string
}

const signColumns = `sign_id, object_value, schild, tempo, first_seen_at, last_seen_at, aligned_direction, quelle, link, geom`

async function createSignLookup(db: Db) {
  await createTableFromRows(
    db,
    '_sign_lookup',
    objectValues.map((value) => ({
      object_value: value,
      schild: signLabel(value),
      tempo: signSpeed(value),
    })),
    { object_value: 'VARCHAR', schild: 'VARCHAR', tempo: 'INTEGER' },
  )
}

/** Every Berlin speed sign of the vizsim file that Mapillary saw since `since`. The file has no direction. */
async function loadVizsimSigns(db: Db, path: string, since: string) {
  await db.run(`
    CREATE OR REPLACE TABLE signs_vizsim AS
    SELECT CAST(v.id AS VARCHAR) AS sign_id, v.value AS object_value, l.schild, l.tempo,
           v.first_seen_at, v.last_seen_at, NULL::DOUBLE AS aligned_direction, 'vizsim' AS quelle,
           'https://www.mapillary.com/app/?lat=' || printf('%.6f', ST_Y(v.geometry))
             || '&lng=' || printf('%.6f', ST_X(v.geometry)) || '&z=19' AS link,
           ST_Transform(v.geometry, 'EPSG:4326', 'EPSG:25833', always_xy := true) AS geom
    FROM read_parquet(${sqlString(path)}) v
    JOIN _sign_lookup l ON l.object_value = v.value
    WHERE substr(v.last_seen_at, 1, 10) >= ${sqlString(since)}`)
  const [row] = await query<{ n: number }>(db, 'SELECT count(*)::INTEGER AS n FROM signs_vizsim')
  log('mapillary', `vizsim: ${row?.n} speed signs since ${since}`)
}

/** Signs from the API as a table in the working CRS. */
async function createApiSigns(db: Db, features: ApiFeature[], since: string) {
  const seen = new Set<string>()
  const rows = []
  for (const feature of features) {
    if (seen.has(feature.id) || feature.last_seen_at.slice(0, 10) < since) continue
    seen.add(feature.id)
    const [lon, lat] = feature.geometry.coordinates
    rows.push({
      sign_id: String(feature.id),
      object_value: feature.object_value,
      schild: signLabel(feature.object_value),
      tempo: signSpeed(feature.object_value),
      first_seen_at: feature.first_seen_at,
      last_seen_at: feature.last_seen_at,
      aligned_direction: feature.aligned_direction ?? null,
      quelle: 'api',
      link: `https://www.mapillary.com/app/?lat=${lat.toFixed(6)}&lng=${lon.toFixed(6)}&z=19`,
      lon,
      lat,
    })
  }
  await createTableFromRows(db, '_api_rows', rows, {
    sign_id: 'VARCHAR',
    object_value: 'VARCHAR',
    schild: 'VARCHAR',
    tempo: 'INTEGER',
    first_seen_at: 'VARCHAR',
    last_seen_at: 'VARCHAR',
    aligned_direction: 'DOUBLE',
    quelle: 'VARCHAR',
    link: 'VARCHAR',
    lon: 'DOUBLE',
    lat: 'DOUBLE',
  })
  await db.run(`
    CREATE OR REPLACE TABLE signs_api AS
    SELECT sign_id, object_value, schild, tempo, first_seen_at, last_seen_at, aligned_direction, quelle, link,
           ST_Transform(ST_Point(lon, lat), 'EPSG:4326', 'EPSG:25833', always_xy := true) AS geom
    FROM _api_rows`)
  log('mapillary', `API: ${rows.length} speed signs since ${since}`)
}

/**
 * Signs within `signDistanceM` of a section. With a direction (API only) the sign must be turned by at most
 * `signMaxAngleDeg` from the road; signs without a direction always count.
 */
async function matchSigns(db: Db, segments: string, signs: string, result: string) {
  await db.run(`
    CREATE OR REPLACE TABLE ${result} AS
    SELECT seg, sign_id, schild, tempo, last_seen_at FROM (
      SELECT s.seg, g.sign_id, g.schild, g.tempo, g.last_seen_at,
             axis_diff(axis_at(s.geom, s.len, ST_LineLocatePoint(s.geom, g.geom) * s.len),
                       g.aligned_direction % 180.0) AS angle
      FROM ${segments} s JOIN ${signs} g ON ST_DWithin(s.geom, g.geom, ${mapillaryParams.signDistanceM})
    ) WHERE angle IS NULL OR angle <= ${mapillaryParams.signMaxAngleDeg}`)
  return query<SignPair>(
    db,
    `SELECT seg::INTEGER AS seg, sign_id, schild, tempo::INTEGER AS tempo, last_seen_at FROM ${result}`,
  )
}

async function loadApiSigns(db: Db, subset: string, options: EvidenceOptions, since: string) {
  const bounds = await query<{ x0: number; y0: number; x1: number; y1: number }>(
    db,
    `SELECT ST_XMin(b) AS x0, ST_YMin(b) AS y0, ST_XMax(b) AS x1, ST_YMax(b) AS y1
     FROM (SELECT ST_Transform(ST_Buffer(geom, ${mapillaryParams.signDistanceM}, 16), 'EPSG:25833', 'EPSG:4326',
                               always_xy := true) AS b FROM ${subset})`,
  )
  const tiles = tilesFor(bounds)
  log('mapillary', `${tiles.length} tiles of ${mapillaryParams.tileDeg} degrees`)
  const cacheDir = join(options.dataDir, 'mapillary')
  const results = await mapParallel(tiles, mapillaryParams.workers, (tile) =>
    fetchBbox(tileBbox(tile), cacheDir, { token: options.token, refresh: options.refreshApi }),
  )
  await createApiSigns(db, results.flat(), since)
}

type Evidence = {
  seg: number
  signs?: SegmentSigns
  urteil: Verdict
  urteilVizsim: Verdict
  quelle: 'vizsim' | 'api_richtung'
}

/**
 * Mapillary evidence for the deviating sections of the table `segments` (columns seg, geom, len, oneway,
 * osm_maxspeed, senat_maxspeed). Creates `evidence` (one row per section) and `used_signs`.
 */
export async function addEvidence(db: Db, options: EvidenceOptions) {
  const since = windowStart(params.mapillaryMonths, options.asOf)
  await createSignLookup(db)
  await loadVizsimSigns(db, options.vizsimPath, since)

  await db.run(`
    CREATE OR REPLACE TABLE _check AS
    SELECT seg, geom, len, oneway, osm_maxspeed, senat_maxspeed FROM segments WHERE status IN (${sqlList(checkStatuses)})`)
  const checked = await query<SegmentRecord>(
    db,
    'SELECT seg::INTEGER AS seg, oneway, osm_maxspeed::INTEGER AS osm_maxspeed, senat_maxspeed::INTEGER AS senat_maxspeed FROM _check ORDER BY seg',
  )
  const verdictFor = (segment: SegmentRecord, signs?: SegmentSigns) =>
    verdict(segment.osm_maxspeed, segment.senat_maxspeed, signs?.speeds ?? new Set())

  const vizsimSigns = summarizeSigns(
    await matchSigns(db, '_check', 'signs_vizsim', '_pairs_vizsim'),
  )
  const evidence = new Map<number, Evidence>()
  for (const segment of checked) {
    const signs = vizsimSigns.get(segment.seg)
    const urteil = verdictFor(segment, signs)
    evidence.set(segment.seg, {
      seg: segment.seg,
      signs,
      urteil,
      urteilVizsim: urteil,
      quelle: 'vizsim',
    })
  }

  // Direction check with the API only where the direction can decide
  const recheck = checked.filter((segment) =>
    needsDirection(segment.oneway, evidence.get(segment.seg)!.urteil),
  )
  await db.run('CREATE OR REPLACE TABLE _recheck (seg INTEGER)')
  let apiUsed = 0
  if (options.useApi && recheck.length > 0) {
    log('mapillary', `API with direction for ${recheck.length} sections`)
    await db.run(
      `INSERT INTO _recheck VALUES ${recheck.map((segment) => `(${segment.seg})`).join(', ')}`,
    )
    await db.run(
      'CREATE OR REPLACE TABLE _subset AS SELECT * FROM _check WHERE seg IN (SELECT seg FROM _recheck)',
    )
    await loadApiSigns(db, '_subset', options, since)
    const apiPairs = await matchSigns(db, '_subset', 'signs_api', '_pairs_api')
    apiUsed = new Set(apiPairs.map((pair) => pair.sign_id)).size
    const apiSigns = summarizeSigns(apiPairs)
    // An empty API answer is no evidence: the vizsim result stays
    const apiAnswered = (await count(db, 'SELECT 1 FROM signs_api')) > 0
    for (const segment of apiAnswered ? recheck : []) {
      const signs = apiSigns.get(segment.seg)
      evidence.set(segment.seg, {
        ...evidence.get(segment.seg)!,
        signs,
        urteil: verdictFor(segment, signs),
        quelle: 'api_richtung',
      })
    }
  } else {
    await db.run('CREATE OR REPLACE TABLE _pairs_api (seg INTEGER, sign_id VARCHAR)')
    await db.run('CREATE OR REPLACE TABLE signs_api AS SELECT * FROM signs_vizsim WHERE false')
  }
  log('mapillary', `${apiUsed} API signs matched`)

  await createTableFromRows(
    db,
    'evidence',
    [...evidence.values()].map((item) => ({
      seg: item.seg,
      mapillary_schilder: item.signs?.schilder ?? null,
      mapillary_ids: item.signs?.ids ?? null,
      mapillary_zuletzt: item.signs?.zuletzt ?? null,
      mapillary_urteil: item.urteil,
      mapillary_urteil_vizsim: item.urteilVizsim,
      mapillary_quelle: item.quelle,
      pruefen: item.urteil === 'stuetzt_osm' || item.urteil === 'stuetzt_senat' ? 'nein' : 'ja',
    })),
    {
      seg: 'INTEGER',
      mapillary_schilder: 'VARCHAR',
      mapillary_ids: 'VARCHAR',
      mapillary_zuletzt: 'VARCHAR',
      mapillary_urteil: 'VARCHAR',
      mapillary_urteil_vizsim: 'VARCHAR',
      mapillary_quelle: 'VARCHAR',
      pruefen: 'VARCHAR',
    },
  )
  // The signs that were assigned to a section, vizsim first when an ID is in both sources
  await db.run(`
    CREATE OR REPLACE TABLE used_signs AS
    SELECT ${signColumns} FROM (
      SELECT *, row_number() OVER (PARTITION BY sign_id ORDER BY priority) AS rn FROM (
        SELECT 1 AS priority, ${signColumns} FROM signs_vizsim
        WHERE sign_id IN (SELECT sign_id FROM _pairs_vizsim)
        UNION ALL
        SELECT 2, ${signColumns} FROM signs_api WHERE sign_id IN (SELECT sign_id FROM _pairs_api)
      )
    ) WHERE rn = 1`)
}
