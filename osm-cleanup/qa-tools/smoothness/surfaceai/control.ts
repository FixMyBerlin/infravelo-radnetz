import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, log, today } from '../../lib/cli.ts'
import { openDb, query, sqlString } from '../../lib/db.ts'
import { mergeIds } from '../../lib/image-selection.ts'
import { hashString, imageIdsFromColumn, maxImages } from '../../lib/maid.ts'
import { imageDates } from '../../lib/mapillary-images.ts'
import { writeJson } from '../../lib/sql.ts'
import { imagesForWays, lineFromGeometry, type WayQuery } from '../../lib/way-images.ts'
import { radnetzInputs, tildaPath } from '../inputs.ts'
import { loadSegments, type Segment } from '../segments.ts'
import { parseTildaId, pickTildaRow, surfaceInfo, taskIdOf, type SurfaceGroup } from '../tasks.ts'
import { surfaceAiDir } from './aggregate.ts'
import { modelSurfaceOf } from './suggest.ts'

// Control set for the evaluation: ways of the same three types as the task list that DO have an own
// `smoothness` tag in OSM, with images found the same way as for the tasks. Written in the shape of the
// task list, so `classify.py` and `aggregate.ts` treat it the same.
//
//   bun smoothness/surfaceai/control.ts [--size=300]

const smoothnessData = join(import.meta.dir, '..', 'data')
export const controlFile = join(surfaceAiDir, 'control.geojson')

/** Ways per group in the control set (of `--size`, default 300): mostly the surfaces of the task list. */
export const controlShares: Record<SurfaceGroup, number> = {
  prone: 0.5,
  unknown: 0.1,
  asphalt: 0.4,
}

type TildaRow = {
  tilda_table: string
  id: string
  surface: string | null
  smoothness: string | null
  smoothness_source: string | null
  mapillary: string | null
  mapillary_forward: string | null
  mapillary_backward: string | null
  geometry: string
}

const ownSources = new Set(['tag', 'tag_normalized'])

async function main() {
  const size = Number(flagValue('size') ?? 300)
  const db = await openDb()
  const { segments } = await loadSegments(db, radnetzInputs)
  const segmentsByWay = new Map<string, Segment[]>()
  for (const segment of segments) {
    segmentsByWay.set(segment.tilda_id, [...(segmentsByWay.get(segment.tilda_id) ?? []), segment])
  }
  const ids = [...segmentsByWay.keys()].map(sqlString).join(', ')
  const tilda: TildaRow[] = []
  for (const table of ['bikelanes', 'roads', 'roadsPathClasses']) {
    const found = await query<Omit<TildaRow, 'tilda_table'>>(
      db,
      `SELECT id, surface, smoothness, smoothness_source, mapillary, mapillary_forward, mapillary_backward,
         ST_AsGeoJSON(geom) AS geometry
       FROM ST_Read(${sqlString(await tildaPath(table))}) WHERE id IN (${ids})`,
    )
    tilda.push(...found.map((row) => ({ ...row, tilda_table: table })))
  }
  const tildaById = new Map<string, TildaRow[]>()
  for (const row of tilda) tildaById.set(row.id, [...(tildaById.get(row.id) ?? []), row])

  // Ways with an own smoothness, surface known to the models or missing
  type Candidate = {
    tildaId: string
    row: TildaRow
    type: string
    group: SurfaceGroup
  }
  const byGroup = new Map<SurfaceGroup, Candidate[]>()
  for (const [tildaId, segments] of segmentsByWay) {
    const id = parseTildaId(tildaId)
    const row = pickTildaRow(tildaById.get(tildaId) ?? [], segments[0]!.data_source)
    if (!id || !row || !row.smoothness_source || !ownSources.has(row.smoothness_source)) continue
    if (modelSurfaceOf(row.surface) === undefined) continue
    const group = surfaceInfo(row.surface).group
    byGroup.set(group, [
      ...(byGroup.get(group) ?? []),
      { tildaId, row, type: segments[0]!.type, group },
    ])
  }
  log(
    'control',
    `ways with own smoothness: ${JSON.stringify(Object.fromEntries([...byGroup].map(([group, list]) => [group, list.length])))}`,
  )
  const picked: Candidate[] = []
  for (const [group, share] of Object.entries(controlShares) as [SurfaceGroup, number][]) {
    const list = (byGroup.get(group) ?? []).toSorted(
      (a, b) => hashString(`control:${a.tildaId}`) - hashString(`control:${b.tildaId}`),
    )
    picked.push(...list.slice(0, Math.round(size * share)))
  }

  // Images: the same search as for the task list
  const sideRoadIds = [
    ...new Set(
      picked
        .map((candidate) => parseTildaId(candidate.tildaId)!)
        .filter((id) => id.prefix)
        .map((id) => `way/${id.osmId}`),
    ),
  ]
  const sideRoads = await query<{ id: string; geometry: string }>(
    db,
    `SELECT id, ST_AsGeoJSON(geom) AS geometry
     FROM ST_Read(${sqlString(await tildaPath('roads'))})
     WHERE id IN (${sideRoadIds.map(sqlString).join(', ') || "''"})`,
  )
  const sideRoadLines = new Map(sideRoads.map((road) => [road.id, lineFromGeometry(road.geometry)]))
  const ways: WayQuery[] = picked.map((candidate) => {
    const id = parseTildaId(candidate.tildaId)!
    const road = id.prefix ? sideRoadLines.get(`way/${id.osmId}`) : undefined
    return {
      key: candidate.tildaId,
      line: road ?? lineFromGeometry(candidate.row.geometry),
      side: road ? id.side : null,
    }
  })
  const asOf = new Date(`${flagValue('as-of') ?? today()}T00:00:00Z`)
  const run = await imagesForWays(ways, {
    cacheDir: join(smoothnessData, 'mapillary-coverage'),
    asOf,
  })
  const tildaImages = new Map(
    picked.map((candidate) => [
      candidate.tildaId,
      imageIdsFromColumn(
        candidate.row.mapillary,
        candidate.row.mapillary_forward,
        candidate.row.mapillary_backward,
      ),
    ]),
  )
  const dates = await imageDates(
    [...tildaImages.values()].flat(),
    join(smoothnessData, 'mapillary-images'),
  )

  const features = picked.map((candidate) => {
    const id = parseTildaId(candidate.tildaId)!
    const fromTilda = (tildaImages.get(candidate.tildaId) ?? [])
      .filter((imageId) => dates.has(imageId))
      .toSorted((a, b) => dates.get(b)! - dates.get(a)!)
    const images = mergeIds([run.images.get(candidate.tildaId)?.ids ?? [], fromTilda], maxImages)
    return {
      type: 'Feature' as const,
      geometry: JSON.parse(candidate.row.geometry) as unknown,
      properties: {
        task_id: taskIdOf(id),
        title: `Kontrolle: ${surfaceInfo(candidate.row.surface).label}, ${candidate.type}`,
        description: '',
        mapillary: images,
        oberflaeche: candidate.row.surface,
        typ: candidate.type,
        gruppe: candidate.group,
        smoothness_osm: candidate.row.smoothness,
      },
    }
  })
  await mkdir(surfaceAiDir, { recursive: true })
  await writeJson({ type: 'FeatureCollection', features }, controlFile)
  const withFive = features.filter((feature) => feature.properties.mapillary.length >= 5).length
  log('control', `${features.length} ways, ${withFive} with at least 5 images -> ${controlFile}`)
}

if (import.meta.main) await main()
