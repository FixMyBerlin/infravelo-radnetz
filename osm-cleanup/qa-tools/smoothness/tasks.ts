import { mkdir, readdir, readFile, unlink } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, log, today } from '../lib/cli.ts'
import { openDb, query, sqlString } from '../lib/db.ts'
import { districtNames, loadDistricts } from '../lib/districts.ts'
import { estimate, estimateLine, type EstimateKind } from '../lib/estimate.ts'
import { mergeIds, sideCompass } from '../lib/image-selection.ts'
import { exists } from '../lib/inputs.ts'
import {
  imageIdsFromColumn,
  maidFile,
  maxImages,
  roundCoordinates,
  type MaidOption,
  type MaidTask,
} from '../lib/maid.ts'
import { imageDates } from '../lib/mapillary-images.ts'
import { osmWayTags, type OsmTags } from '../lib/osm-tags.ts'
import { cutRing, districtRing, packageCount, packageName } from '../lib/packages.ts'
import { toolsRoot } from '../lib/paths.ts'
import { writeJson } from '../lib/sql.ts'
import {
  imageBands,
  imagesForWays,
  lineFromGeometry,
  type WayImages,
  type WayQuery,
} from '../lib/way-images.ts'
import { radnetzInputs, tildaPath } from './inputs.ts'
import { cyclewayTypes, loadSegments, type Segment } from './segments.ts'

// Maid task list "Oberfläche bewerten": tracks, two-way tracks and other paths of the Radvorrangnetz
// that have no own `smoothness` tag (see README.md).

const dataDir = join(import.meta.dir, 'data')
export const listId = 'rvn-smoothness-2026-12'
/** The lists are committed next to their README, one per package; the statistics stay local. */
export const outputDir = join(toolsRoot, '..', 'smoothness-2026-12', 'maid')
export function packageListId(number: number) {
  return `${listId}-${number}`
}
const statisticsFile = join(dataDir, 'output', `${listId}.statistik.json`)
/** Optional SurfaceAI suggestions: columns `way_id`, `value`, `confidence` (0 to 1). */
export const surfaceAiFile = join(dataDir, 'surfaceai.csv')
export const overviewUrl = 'https://osm-editor-kit.github.io/osm-surface-smoothness-tagging/'

// --- Surface groups ---

export type SurfaceGroup = 'prone' | 'unknown' | 'asphalt'

/**
 * OSM `surface` to the word of the title and the group of the list.
 * `prone`: a high chance of `bad`, all of these ways get a task. `asphalt`: mostly smooth, so last.
 * `unknown`: no surface in OSM, all ways get a task after the `prone` group.
 */
export const surfaceLabels: Record<string, { label: string; group: SurfaceGroup }> = {
  asphalt: { label: 'Asphalt', group: 'asphalt' },
  paving_stones: { label: 'Pflaster', group: 'prone' },
  sett: { label: 'Pflaster', group: 'prone' },
  large_sett: { label: 'Pflaster', group: 'prone' },
  small_sett: { label: 'Pflaster', group: 'prone' },
  mosaic_sett: { label: 'Pflaster', group: 'prone' },
  brick: { label: 'Pflaster', group: 'prone' },
  concrete: { label: 'Beton', group: 'prone' },
  'concrete:plates': { label: 'Beton', group: 'prone' },
  'concrete:lanes': { label: 'Beton', group: 'prone' },
  cobblestone: { label: 'Kopfstein', group: 'prone' },
  'cobblestone:flattened': { label: 'Kopfstein', group: 'prone' },
  unhewn_cobblestone: { label: 'Kopfstein', group: 'prone' },
  compacted: { label: 'ungebunden', group: 'prone' },
  fine_gravel: { label: 'ungebunden', group: 'prone' },
  gravel: { label: 'ungebunden', group: 'prone' },
  pebblestone: { label: 'ungebunden', group: 'prone' },
  ground: { label: 'ungebunden', group: 'prone' },
  dirt: { label: 'ungebunden', group: 'prone' },
  earth: { label: 'ungebunden', group: 'prone' },
  grass: { label: 'ungebunden', group: 'prone' },
  grass_paver: { label: 'ungebunden', group: 'prone' },
  sand: { label: 'ungebunden', group: 'prone' },
  mud: { label: 'ungebunden', group: 'prone' },
  unpaved: { label: 'ungebunden', group: 'prone' },
}

export function surfaceInfo(surface: string | null | undefined) {
  if (!surface) return { label: 'Oberfläche unbekannt', group: 'unknown' as SurfaceGroup }
  const info = surfaceLabels[surface] ?? surfaceLabels[surface.split(':')[0]!]
  // `paved`, `wood`, `metal` and the like: not asphalt, so in the first group
  return info ?? { label: 'andere Oberfläche', group: 'prone' as SurfaceGroup }
}

// --- Time per task ---

export const estimateKinds: EstimateKind[] = [
  { key: 'images', label: 'Bilder ansehen', seconds: 45 },
  { key: 'infra3d', label: 'ohne Bilder, infra3D', seconds: 150 },
]

// --- Ways and sides ---

export type TildaWayId = { osmId: number; prefix: string | null; side: 'left' | 'right' | null }

/** `way/123` is a way of its own; `way/123/cycleway/left` is a cycleway mapped on the road way 123. */
export function parseTildaId(id: string): TildaWayId | null {
  const match = /^way\/(\d+)(?:\/(cycleway|sidewalk)\/(left|right))?$/.exec(id)
  if (!match) return null
  return {
    osmId: Number(match[1]),
    prefix: match[2] ?? null,
    side: (match[3] as 'left' | 'right' | undefined) ?? null,
  }
}

/**
 * A way of its own that holds a cycleway and a footway side by side. `smoothness` would be the value of
 * both, so the cycleway part has its own keys, as `cycleway:surface` and `cycleway:width` do.
 */
export function isDivided(tags: OsmTags | undefined) {
  return tags?.segregated === 'yes' || tags?.['cycleway:surface'] !== undefined
}

/**
 * Key of the answer. TILDA reads `cycleway:<side>:smoothness` (and `:both:`, and without side) for the
 * cycleway beside a road, `sidewalk:<side>:...` for a sidewalk; on a way of its own `cycleway:smoothness`
 * goes before `smoothness`.
 */
export function smoothnessKey(id: TildaWayId, divided: boolean) {
  if (id.prefix) return `${id.prefix}:${id.side}:smoothness`
  return divided ? 'cycleway:smoothness' : 'smoothness'
}

export function taskIdOf(id: TildaWayId) {
  return id.prefix ? `way-${id.osmId}-${id.prefix}-${id.side}` : `way-${id.osmId}`
}

export const smoothnessValues = [
  {
    value: 'good',
    label: 'Gut (good)',
    text: 'Glatt und eben, man fährt entspannt auch mit dem Rennrad.',
  },
  {
    value: 'intermediate',
    label: 'Mittel (intermediate)',
    text: 'Leichte Unebenheiten, zum Beispiel Fugen oder kleine Risse. Mit dem Rad gut zu fahren, aber spürbar.',
  },
  {
    value: 'bad',
    label: 'Schlecht (bad)',
    text: 'Deutliche Unebenheiten wie Wurzelaufbrüche, Schlaglöcher oder grobes Pflaster. Unbequem und langsam mit dem Rad.',
  },
  {
    value: 'very_bad',
    label: 'Sehr schlecht (very_bad)',
    text: 'Sehr rau oder kaputt. Mit dem Rad nur mit Mühe und sehr langsam zu fahren.',
  },
] as const

/**
 * One option per smoothness value. No `:mapillary` tag: the mapper adds the image that shows the surface.
 * There is no `check_date`: Maid has no placeholder for the day the mapper answers, and the day the list
 * was made would be wrong.
 */
export function buildOptions(id: TildaWayId, divided: boolean) {
  const key = smoothnessKey(id, divided)
  return smoothnessValues.map<MaidOption>((entry) => ({
    id: entry.value,
    label: entry.label,
    description: entry.text,
    set: { [key]: entry.value },
  }))
}

// --- Order ---

export type Suggestion = { value: string; confidence: number }

/** Reads `way_id,value,confidence`; the id may be `way/1`, `way/1/cycleway/left` or just `1`. */
export function parseSuggestions(csv: string) {
  const result = new Map<string, Suggestion>()
  const [header, ...rows] = csv.trim().split(/\r?\n/)
  if (!header) return result
  const columns = header.split(',').map((column) => column.trim())
  const idIndex = columns.indexOf('way_id')
  const valueIndex = columns.indexOf('value')
  const confidenceIndex = columns.indexOf('confidence')
  if (idIndex < 0 || valueIndex < 0) return result
  const allowed = new Set(smoothnessValues.map((entry) => entry.value))
  for (const row of rows) {
    const cells = row.split(',').map((cell) => cell.trim())
    const rawId = cells[idIndex] ?? ''
    const value = cells[valueIndex] ?? ''
    if (!rawId || !allowed.has(value as never)) continue
    const id = /^\d+$/.test(rawId) ? `way/${rawId}` : rawId
    const confidence = Number(cells[confidenceIndex] ?? '')
    result.set(id, { value, confidence: Number.isFinite(confidence) ? confidence : 0 })
  }
  return result
}

export type Ranked = {
  group: SurfaceGroup
  hasImages: boolean
  suggestion: Suggestion | null
  surface: string | null
  tildaId: string
}

const groupRank: Record<SurfaceGroup, number> = { prone: 0, unknown: 1, asphalt: 2 }

/** Order of the list: group, then ways with images, then the more certain SurfaceAI suggestion, then surface and id. */
export function compareRanked(a: Ranked, b: Ranked) {
  return (
    groupRank[a.group] - groupRank[b.group] ||
    Number(b.hasImages) - Number(a.hasImages) ||
    (b.suggestion?.confidence ?? -1) - (a.suggestion?.confidence ?? -1) ||
    (a.surface ?? '').localeCompare(b.surface ?? '') ||
    a.tildaId.localeCompare(b.tildaId, 'en', { numeric: true })
  )
}

// --- Text ---

const originText: Record<string, string> = {
  surface_to_smoothness: 'aus der Oberfläche abgeleitet',
  tracktype_to_smoothness: 'aus `tracktype` abgeleitet',
  'mtb:scale_to_smoothness': 'aus `mtb:scale` abgeleitet',
  parent_highway_tag: 'von der zugehörigen Straße übernommen',
  parent_highway_tag_normalized: 'von der zugehörigen Straße übernommen',
  parent_highway_surface_to_smoothness:
    'von der zugehörigen Straße übernommen und aus deren Oberfläche abgeleitet',
  parent_highway_tracktype_to_smoothness:
    'von der zugehörigen Straße übernommen und aus `tracktype` abgeleitet',
  'parent_highway_mtb:scale_to_smoothness':
    'von der zugehörigen Straße übernommen und aus `mtb:scale` abgeleitet',
}

const sideText = { left: 'linken', right: 'rechten' } as const

export type WayFacts = {
  id: TildaWayId
  /** Cycleway and footway on one way, see `isDivided` */
  divided: boolean
  /** Key the surface comes from, `cycleway:surface` or `surface` */
  surfaceKey: string
  type: string
  surface: string | null
  smoothness: string | null
  smoothnessSource: string | null
  imageCount: number
  suggestion: Suggestion | null
  /** Compass word of the side of the road, e.g. "Nordseite"; only for a cycleway beside a road */
  compass?: string | null
}

export function describeTask(facts: WayFacts) {
  const info = surfaceInfo(facts.surface)
  const lines: string[] = []
  lines.push(
    `Dieser Weg ist ein **${facts.type}** im Radvorrangnetz. In OSM fehlt eine Angabe zum Zustand der Oberfläche (\`smoothness\`); bisher ist er höchstens aus der Oberfläche geschätzt.`,
  )
  lines.push(
    facts.surface
      ? `**Oberfläche:** \`${facts.surfaceKey}=${facts.surface}\` (${info.label}).`
      : '**Oberfläche:** In OSM ist keine `surface` eingetragen.',
  )
  if (facts.smoothness) {
    const origin =
      originText[facts.smoothnessSource ?? ''] ?? `Quelle: \`${facts.smoothnessSource ?? '?'}\``
    lines.push(
      `**Bisheriger Schätzwert:** \`smoothness=${facts.smoothness}\`, ${origin}. Er ist nicht im Weg selbst eingetragen.`,
    )
  } else {
    lines.push('**Bisheriger Wert:** Es gibt keinen Wert und keinen Schätzwert.')
  }
  if (facts.suggestion) {
    lines.push(
      `**SurfaceAI schlägt vor:** \`${facts.suggestion.value}\` (Sicherheit ${Math.round(facts.suggestion.confidence * 100)} %). Prüfe den Vorschlag auf den Bildern.`,
    )
  }
  if (facts.id.prefix) {
    const compass = facts.compass
      ? `, also auf der **${facts.compass}** der Straße (in Richtung des OSM-Wegs gesehen ${facts.id.side === 'left' ? 'links' : 'rechts'})`
      : ''
    lines.push(
      `Der Radweg ist an der Straße way/${facts.id.osmId} als ${facts.id.prefix === 'cycleway' ? 'Radweg' : 'Gehweg'} auf der ${sideText[facts.id.side!]} Seite eingetragen${compass}. Die Antwort schreibt deshalb \`${smoothnessKey(facts.id, facts.divided)}\` an diese Straße.`,
    )
    if (facts.imageCount > 0) {
      lines.push(
        `Die Bilder sind auf dieser Seite der Straße aufgenommen${facts.compass ? ` (${facts.compass})` : ''}. Der andere Radweg der Straße hat eine eigene Aufgabe.`,
      )
    }
  }
  if (!facts.id.prefix && facts.divided) {
    lines.push(
      `Rad- und Gehweg liegen hier getrennt nebeneinander auf einem OSM-Weg. **Bewerte nur den Radweg.** Die Antwort schreibt deshalb \`${smoothnessKey(facts.id, facts.divided)}\`.`,
    )
  }
  lines.push('')
  lines.push(
    `**Was zu tun ist:** Schau dir die Oberfläche auf den Bildern an und wähle, wie gut man dort Rad fährt. Bilder und Beispiele zu jeder Stufe findest du in der [Bildübersicht surface/smoothness](${overviewUrl}). Ist es nicht zu erkennen, überspringe die Aufgabe.`,
  )
  if (facts.imageCount === 0) {
    lines.push(
      'Zu diesem Weg gibt es keine Mapillary-Bilder in der Liste. Schau zuerst in infra3D nach, danach auf älteren Mapillary-Bildern.',
    )
  }
  return lines.join('\n')
}

// --- List ---

export function listHeader(number: number, count: number, districts: string) {
  return {
    list_id: packageListId(number),
    title: `Oberfläche bewerten im Radnetz, Paket ${number} von ${count}`,
    description:
      `Radwege und Wege im Radvorrangnetz (Hochbordradweg, Zweirichtungsradweg, Sonstige Wege), bei denen \`smoothness\` in OSM fehlt. Bezirke: ${districts}. ` +
      'Zuerst kommen Pflaster, Beton, Kopfstein und ungebundene Oberflächen, danach Wege ohne Oberfläche, zuletzt Asphaltwege. ' +
      'Schau dir die Bilder an und wähle, wie gut man dort Rad fährt. Ist es nicht zu erkennen, überspringe die Aufgabe. ' +
      'Mapillary-Bilder: CC BY-SA 4.0, © Mapillary. OSM-Daten: ODbL.',
  }
}

export function titleOf(type: string, surface: string | null, name: string | null) {
  const parts = [surfaceInfo(surface).label, type]
  if (name) parts.push(name)
  return `Oberfläche bewerten: ${parts.join(', ')}`
}

// --- Run ---

type TildaRow = {
  tilda_table: string
  id: string
  name: string | null
  surface: string | null
  smoothness: string | null
  smoothness_source: string | null
  mapillary: string | null
  mapillary_forward: string | null
  mapillary_backward: string | null
  geometry: string
}

const ownSources = new Set(['tag', 'tag_normalized'])
const tableByDataSource: Record<string, string> = {
  streets: 'roads',
  paths: 'roadsPathClasses',
  bikelanes: 'bikelanes',
}

/** The row of the TILDA table that Datensatz B matched from; else the first row. */
export function pickTildaRow<T extends { tilda_table: string }>(
  rows: T[],
  dataSource: string | null,
) {
  const table = dataSource ? tableByDataSource[dataSource] : undefined
  return rows.find((row) => row.tilda_table === table) ?? rows[0]
}

function dominant<T>(entries: [T, number][]) {
  const lengths = new Map<T, number>()
  for (const [value, length] of entries) lengths.set(value, (lengths.get(value) ?? 0) + length)
  return [...lengths].toSorted((a, b) => b[1] - a[1])[0]?.[0]
}

async function main() {
  const day = today()
  const db = await openDb()
  const names = districtNames(await loadDistricts(db))

  const { segments, skipped } = await loadSegments(db, radnetzInputs)
  const segmentsByWay = new Map<string, Segment[]>()
  for (const segment of segments) {
    segmentsByWay.set(segment.tilda_id, [...(segmentsByWay.get(segment.tilda_id) ?? []), segment])
  }
  log(
    'tasks',
    `${segments.length} segments of ${cyclewayTypes.join(', ')}, ${segmentsByWay.size} TILDA ways (${skipped} segments of another type on these edges left out)`,
  )

  // TILDA rows of these ways
  const ids = [...segmentsByWay.keys()].map(sqlString).join(', ')
  const tilda: TildaRow[] = []
  for (const table of ['bikelanes', 'roads', 'roadsPathClasses']) {
    const path = await tildaPath(table)
    const found = await query<Omit<TildaRow, 'tilda_table'>>(
      db,
      `SELECT id, name, surface, smoothness, smoothness_source, mapillary, mapillary_forward, mapillary_backward,
         ST_AsGeoJSON(geom) AS geometry
       FROM ST_Read(${sqlString(path)}) WHERE id IN (${ids})`,
    )
    tilda.push(...found.map((row) => ({ ...row, tilda_table: table })))
  }
  const tildaById = new Map<string, TildaRow[]>()
  for (const row of tilda) tildaById.set(row.id, [...(tildaById.get(row.id) ?? []), row])

  const suggestions = (await exists(surfaceAiFile))
    ? parseSuggestions(await readFile(surfaceAiFile, 'utf8'))
    : new Map<string, Suggestion>()
  log(
    'tasks',
    `${suggestions.size} SurfaceAI suggestions${suggestions.size ? '' : ' (no surfaceai.csv)'}`,
  )

  type Candidate = {
    tildaId: string
    id: TildaWayId
    row: TildaRow
    type: string
    district: string
    lengthM: number
    imageIds: string[]
    /** Compass word of the road side of a cycleway beside a road */
    compass: string | null
    ranked: Ranked
  }
  const candidates: Candidate[] = []
  const dropped = { noTildaRow: 0, ownTag: 0, badId: 0 }
  for (const [tildaId, segments] of segmentsByWay) {
    const id = parseTildaId(tildaId)
    if (!id) {
      dropped.badId++
      continue
    }
    const row = pickTildaRow(tildaById.get(tildaId) ?? [], segments[0]!.data_source)
    if (!row) {
      dropped.noTildaRow++
      continue
    }
    if (row.smoothness_source !== null && ownSources.has(row.smoothness_source)) {
      dropped.ownTag++
      continue
    }
    const lengths = (pick: (segment: Segment) => string): [string, number][] =>
      segments.map((segment) => [pick(segment), segment.length_m])
    const imageIds = imageIdsFromColumn(
      row.mapillary,
      row.mapillary_forward,
      row.mapillary_backward,
    )
    const info = surfaceInfo(row.surface)
    const suggestion =
      suggestions.get(tildaId) ?? (id.prefix ? null : (suggestions.get(`way/${id.osmId}`) ?? null))
    candidates.push({
      tildaId,
      id,
      row,
      type: dominant(lengths((segment) => segment.type))!,
      district: dominant(lengths((segment) => segment.bezirksnummer ?? '?'))!,
      lengthM: segments.reduce((sum, segment) => sum + segment.length_m, 0),
      imageIds,
      compass: null,
      ranked: {
        group: info.group,
        hasImages: imageIds.length > 0,
        suggestion,
        surface: row.surface,
        tildaId,
      },
    })
  }
  log('tasks', `${candidates.length} ways without own smoothness (${JSON.stringify(dropped)})`)

  const selected = candidates

  // Images near the way from the Graph API. A cycleway on a road is looked for along the road, in the
  // direction of the OSM way, so that the side of the road can count.
  const sideRoadIds = [
    ...new Set(selected.filter((candidate) => candidate.id.prefix).map((c) => `way/${c.id.osmId}`)),
  ]
  const sideRoads = await query<{ id: string; geometry: string }>(
    db,
    `SELECT id, ST_AsGeoJSON(geom) AS geometry
     FROM ST_Read(${sqlString(await tildaPath('roads'))})
     WHERE id IN (${sideRoadIds.map(sqlString).join(', ') || "''"})`,
  )
  const sideRoadLines = new Map(sideRoads.map((road) => [road.id, lineFromGeometry(road.geometry)]))
  const ways: WayQuery[] = selected.map((candidate) => {
    const road = candidate.id.prefix ? sideRoadLines.get(`way/${candidate.id.osmId}`) : undefined
    return {
      key: candidate.tildaId,
      line: road ?? lineFromGeometry(candidate.row.geometry),
      side: road ? candidate.id.side : null,
    }
  })
  const sideOfWay = new Map(ways.map((way) => [way.key, way.side]))
  const asOf = new Date(`${flagValue('as-of') ?? day}T00:00:00Z`)
  const run = await imagesForWays(ways, { cacheDir: join(dataDir, 'mapillary-coverage'), asOf })

  // The ids in the TILDA columns (capture dates from the API, images that are gone left out) only fill
  // up what the search found
  const dates = await imageDates(
    selected.flatMap((candidate) => (sideOfWay.get(candidate.tildaId) ? [] : candidate.imageIds)),
    join(dataDir, 'mapillary-images'),
  )
  let sideTasks = 0
  let sideImages = 0
  let sideOnSide = 0
  for (const candidate of selected) {
    const found = run.images.get(candidate.tildaId) as WayImages
    const fromTilda = candidate.imageIds
      .filter((imageId) => dates.has(imageId))
      .toSorted((a, b) => dates.get(b)! - dates.get(a)!)
    const side = sideOfWay.get(candidate.tildaId)
    // The images of the TILDA columns have no position, so the side of a cycleway beside a road is not known
    candidate.imageIds = mergeIds([found.ids, side ? [] : fromTilda], maxImages)
    if (side) {
      candidate.compass = sideCompass(
        sideRoadLines.get(`way/${candidate.id.osmId}`) ?? [],
        candidate.id.side!,
      )
    }
    candidate.ranked.hasImages = candidate.imageIds.length > 0
    if (side) {
      sideTasks++
      sideImages += found.ids.length
      sideOnSide += found.sideIds.length
    }
  }
  selected.sort((a, b) => compareRanked(a.ranked, b.ranked))
  log(
    'tasks',
    `images per task: ${JSON.stringify(imageBands(selected.map((candidate) => candidate.imageIds.length)))}; on a road side ${sideTasks} tasks (only images of that side), ${sideOnSide} of ${sideImages} chosen images have a known side`,
  )

  const osmTags = await osmWayTags(
    selected.filter((candidate) => !candidate.id.prefix).map((candidate) => candidate.id.osmId),
    join(dataDir, 'osm-tags.json'),
  )
  const taskOf = new Map<Candidate, MaidTask>()
  for (const candidate of selected) {
    const { id, row, ranked, imageIds: images } = candidate
    const geometry = JSON.parse(row.geometry) as { type: string; coordinates: unknown }
    const tags = id.prefix ? undefined : osmTags.get(id.osmId)
    const divided = isDivided(tags)
    const facts: WayFacts = {
      id,
      divided,
      surfaceKey: tags?.['cycleway:surface'] ? 'cycleway:surface' : 'surface',
      type: candidate.type,
      surface: row.surface,
      smoothness: row.smoothness,
      smoothnessSource: row.smoothness_source,
      imageCount: images.length,
      suggestion: ranked.suggestion,
      compass: candidate.compass,
    }
    taskOf.set(candidate, {
      type: 'Feature',
      geometry: { type: geometry.type, coordinates: roundCoordinates(geometry.coordinates) },
      properties: {
        task_id: taskIdOf(id),
        title: titleOf(candidate.type, row.surface, row.name),
        osm: [`way/${id.osmId}`],
        links: [overviewUrl],
        ...(images.length > 0 ? { mapillary: images } : {}),
        options: buildOptions(id, divided),
        gruppe: ranked.group,
        bezirk: candidate.district,
        description: describeTask(facts),
      },
    })
  }

  // Packages of about 12 hours, each a run of neighbouring districts
  const kindOf = (candidate: Candidate) => (candidate.imageIds.length > 0 ? 'images' : 'infra3d')
  const hoursOf = (items: Candidate[]) =>
    estimate(items, estimateKinds, kindOf, (candidate) => candidate.lengthM).stunden_nach_aufgaben
  const hoursByDistrict = new Map(
    districtRing.map((district) => [
      district,
      hoursOf(selected.filter((candidate) => candidate.district === district)),
    ]),
  )
  const unknownDistricts = selected.filter(
    (candidate) => !districtRing.includes(candidate.district),
  )
  if (unknownDistricts.length) {
    throw new Error(`${unknownDistricts.length} tasks without a known district`)
  }
  const total = estimate(selected, estimateKinds, kindOf, (candidate) => candidate.lengthM)
  const packages = cutRing(hoursByDistrict, packageCount(total.stunden_nach_aufgaben))
  log('tasks', `time: ${estimateLine(total)}; ${packages.length} packages`)

  await mkdir(outputDir, { recursive: true })
  for (const name of await readdir(outputDir)) {
    if (name.startsWith(listId) && name.endsWith('.json')) await unlink(join(outputDir, name))
  }
  const statistics = []
  for (const [index, pack] of packages.entries()) {
    const number = index + 1
    const items = selected.filter((candidate) => pack.districts.includes(candidate.district))
    const counts = {
      byGroup: {} as Record<string, number>,
      bySurface: {} as Record<string, number>,
    }
    for (const candidate of items) {
      counts.byGroup[candidate.ranked.group] = (counts.byGroup[candidate.ranked.group] ?? 0) + 1
      const label = surfaceInfo(candidate.row.surface).label
      counts.bySurface[label] = (counts.bySurface[label] ?? 0) + 1
    }
    const time = estimate(items, estimateKinds, kindOf, (candidate) => candidate.lengthM)
    const file = join(outputDir, `${packageListId(number)}.json`)
    const header = listHeader(number, packages.length, packageName(pack.districts, names))
    await writeJson(
      maidFile(
        header,
        items.map((candidate) => taskOf.get(candidate)!),
      ),
      file,
    )
    log(
      'tasks',
      `package ${number} (${packageName(pack.districts, names)}): ${estimateLine(time)} -> ${file}`,
    )
    log(
      'tasks',
      `  by group ${JSON.stringify(counts.byGroup)}, by surface ${JSON.stringify(counts.bySurface)}`,
    )
    statistics.push({
      liste: packageListId(number),
      bezirke: pack.districts.map((district) => `${district} ${names[district]}`),
      aufgaben: items.length,
      km: time.km,
      nach_gruppe: counts.byGroup,
      nach_belag: counts.bySurface,
      mit_bildern: items.filter((candidate) => candidate.imageIds.length > 0).length,
      getrennter_weg: items.filter(
        (candidate) => !candidate.id.prefix && isDivided(osmTags.get(candidate.id.osmId)),
      ).length,
      radweg_an_strasse: items.filter((candidate) => candidate.id.prefix).length,
      zeit: time,
    })
  }
  await writeJson(
    { lauf: day, aufgaben: selected.length, zeit: total, pakete: statistics },
    statisticsFile,
  )
}

if (import.meta.main) await main()
