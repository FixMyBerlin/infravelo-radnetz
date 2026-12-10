import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { log } from '../lib/cli.ts'
import { exists } from '../lib/inputs.ts'
import { mapillaryParams } from './params.ts'

const speeds = [5, 7, 10, 20, 30, 40, 50, 60, 70, 80, 100]

/** Mapillary object values of speed signs: speed limit, zone, living street (German variants `--g1`) and their ends. */
export const objectValues = [
  ...speeds.map((speed) => `regulatory--maximum-speed-limit-${speed}--g1`),
  ...speeds.map((speed) => `regulatory--end-of-maximum-speed-limit-${speed}--g1`),
  'regulatory--speed-limit-zone--g1',
  'regulatory--end-of-speed-limit-zone--g1',
  'information--living-street--g1',
  'information--end-of-living-street--g1',
]

/** Speed that a sign orders. End signs give null: they only say what no longer applies. */
export function signSpeed(value: string) {
  const limit = /^regulatory--maximum-speed-limit-(\d+)--/.exec(value)
  if (limit) {
    const speed = Number(limit[1])
    return speed === 5 || speed === 7 ? 7 : speed
  }
  // Every zone in Berlin is a 30 zone (Z 274.1)
  if (value.startsWith('regulatory--speed-limit-zone')) return 30
  // Living street (Z 325.1): walking speed
  if (value.startsWith('information--living-street')) return 7
  return null
}

export function signLabel(value: string) {
  const speed = signSpeed(value)
  if (speed !== null) {
    if (value.includes('zone')) return 'Zone 30'
    if (value.includes('living-street')) return 'verkehrsberuhigt'
    return String(speed)
  }
  if (value.includes('end-of-maximum-speed-limit')) return `Ende ${/limit-(\d+)/.exec(value)?.[1]}`
  if (value.includes('end-of-speed-limit-zone')) return 'Ende Zone 30'
  if (value.includes('end-of-living-street')) return 'Ende verkehrsberuhigt'
  return value
}

export type Verdict =
  | 'keine_schilder'
  | 'stuetzt_osm'
  | 'stuetzt_senat'
  | 'beide_werte'
  | 'anderer_wert'

/** What the signs say about a section: they back OSM, the Senate, both or neither. */
export function verdict(
  osm: number | null,
  senat: number | null,
  signSpeeds: Set<number>,
): Verdict {
  if (signSpeeds.size === 0) return 'keine_schilder'
  const hasOsm = osm !== null && signSpeeds.has(osm)
  const hasSenat = senat !== null && signSpeeds.has(senat)
  if (hasOsm && !hasSenat) return 'stuetzt_osm'
  if (hasSenat && !hasOsm) return 'stuetzt_senat'
  if (hasOsm && hasSenat) return 'beide_werte'
  return 'anderer_wert'
}

/** The direction can matter for conflicting signs and on one-way roads, where a sign may belong to the other carriageway. */
export function needsDirection(oneway: string | null, current: Verdict) {
  const contradictory = current === 'beide_werte' || current === 'anderer_wert'
  const oneWay = oneway === 'yes' && (current === 'stuetzt_osm' || current === 'stuetzt_senat')
  return contradictory || oneWay
}

export type SignPair = {
  seg: number
  sign_id: string
  schild: string
  tempo: number | null
  last_seen_at: string
}

export type SegmentSigns = {
  schilder: string
  ids: string
  zuletzt: string
  speeds: Set<number>
}

/** Per section: sign list with counts ("30 ×2; Zone 30 ×1"), first ten IDs, last sighting and the speeds. */
export function summarizeSigns(pairs: SignPair[]) {
  const bySegment = new Map<number, SignPair[]>()
  for (const pair of pairs) bySegment.set(pair.seg, [...(bySegment.get(pair.seg) ?? []), pair])
  const result = new Map<number, SegmentSigns>()
  for (const [seg, group] of bySegment) {
    // Newest first, so the first ten IDs are the freshest signs
    const sorted = group.toSorted(
      (a, b) => b.last_seen_at.localeCompare(a.last_seen_at) || a.sign_id.localeCompare(b.sign_id),
    )
    const counts = new Map<string, number>()
    for (const pair of sorted) counts.set(pair.schild, (counts.get(pair.schild) ?? 0) + 1)
    result.set(seg, {
      schilder: [...counts]
        .toSorted((a, b) => b[1] - a[1])
        .map(([label, count]) => `${label} ×${count}`)
        .join('; '),
      ids: sorted
        .slice(0, 10)
        .map((pair) => pair.sign_id)
        .join(';'),
      zuletzt: sorted
        .map((pair) => pair.last_seen_at.slice(0, 10))
        .toSorted()
        .at(-1)!,
      speeds: new Set(sorted.flatMap((pair) => (pair.tempo === null ? [] : [pair.tempo]))),
    })
  }
  return result
}

/** First day that still counts: signs seen since then are used. 30.44 days is the average month. */
export function windowStart(months: number, asOf: Date) {
  const days = Math.round(months * 30.44)
  return new Date(asOf.getTime() - days * 86_400_000).toISOString().slice(0, 10)
}

export type Bounds = { x0: number; y0: number; x1: number; y1: number }

/** API tiles (x, y index) that cover the given bounds in degrees. */
export function tilesFor(bounds: Bounds[]) {
  const tiles = new Map<string, [number, number]>()
  const size = mapillaryParams.tileDeg
  for (const { x0, y0, x1, y1 } of bounds) {
    for (let tx = Math.floor(x0 / size); tx <= Math.floor(x1 / size); tx++) {
      for (let ty = Math.floor(y0 / size); ty <= Math.floor(y1 / size); ty++) {
        tiles.set(`${tx}_${ty}`, [tx, ty])
      }
    }
  }
  return [...tiles.values()].toSorted((a, b) => a[0] - b[0] || a[1] - b[1])
}

export type Tile = [number, number, number, number]

export function tileBbox([tx, ty]: [number, number]): Tile {
  const size = mapillaryParams.tileDeg
  return [tx * size, ty * size, (tx + 1) * size, (ty + 1) * size]
}

export type ApiFeature = {
  id: string
  object_value: string
  first_seen_at: string
  last_seen_at: string
  geometry: { coordinates: [number, number] }
  aligned_direction?: number
}

const cacheKey = (bbox: Tile) => bbox.map((value) => value.toFixed(4)).join('_')

/**
 * Speed signs in a bounding box from the Graph API `map_features`, cached as one JSON file per box.
 * A full answer is cut off and dense boxes can end in an API error, so the box is split into four and each
 * part is asked for.
 */
export async function fetchBbox(
  bbox: Tile,
  cacheDir: string,
  options: { token: () => string; refresh: boolean },
): Promise<ApiFeature[]> {
  const path = join(cacheDir, `${cacheKey(bbox)}.json`)
  if (!options.refresh && (await exists(path))) return JSON.parse(await readFile(path, 'utf8'))

  const params = new URLSearchParams({
    access_token: options.token(),
    fields: 'id,object_value,first_seen_at,last_seen_at,geometry,aligned_direction',
    bbox: bbox.map((value) => value.toFixed(4)).join(','),
    object_values: objectValues.join(','),
    limit: String(mapillaryParams.apiLimit),
  })
  let data: { data?: ApiFeature[]; error?: { message?: string } } | undefined
  for (let attempt = 0; attempt < 4 && !data?.data; attempt++) {
    try {
      const response = await fetch(`${mapillaryParams.apiUrl}?${params}`, {
        signal: AbortSignal.timeout(90_000),
      })
      data = (await response.json()) as typeof data
      if (data?.error) {
        log('mapillary', `${cacheKey(bbox)}: ${data.error.message}`)
        if (bbox[2] - bbox[0] > mapillaryParams.minTileDeg) break
      }
    } catch (error) {
      log('mapillary', `${cacheKey(bbox)}: ${String(error)}, retrying`)
    }
    if (!data?.data) await Bun.sleep(2000 * (attempt + 1))
  }

  // Dense boxes can run into an API error instead of a full answer: ask for smaller boxes then
  const tooBig = !data?.data && bbox[2] - bbox[0] > mapillaryParams.minTileDeg
  if (!data?.data && !tooBig) throw new Error(`Mapillary request for ${cacheKey(bbox)} failed`)
  let features = data?.data ?? []
  if (tooBig || features.length >= mapillaryParams.apiLimit) {
    const [x0, y0, x1, y1] = bbox
    const xm = (x0 + x1) / 2
    const ym = (y0 + y1) / 2
    const parts: Tile[] = [
      [x0, y0, xm, ym],
      [xm, y0, x1, ym],
      [x0, ym, xm, y1],
      [xm, ym, x1, y1],
    ]
    features = []
    for (const part of parts) features.push(...(await fetchBbox(part, cacheDir, options)))
  }
  await mkdir(cacheDir, { recursive: true })
  await writeFile(path, JSON.stringify(features))
  return features
}

/** Runs `task` for all items with a fixed number of parallel workers. */
export async function mapParallel<T, R>(
  items: T[],
  workers: number,
  task: (item: T) => Promise<R>,
) {
  const results: R[] = Array.from({ length: items.length })
  let next = 0
  await Promise.all(
    Array.from({ length: Math.min(workers, items.length) }, async () => {
      while (next < items.length) {
        const index = next++
        results[index] = await task(items[index]!)
      }
    }),
  )
  return results
}
