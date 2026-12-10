import { log } from './cli.ts'
import {
  imageParams,
  nearImages,
  prepareLine,
  selectImages,
  type ImageParams,
  type Point,
  type Selection,
  type Side,
} from './image-selection.ts'
import {
  cellKey,
  cellsAlongLine,
  createCoverage,
  imagesAlongLine,
  type CoverageStats,
} from './mapillary-coverage.ts'
import { token } from './mapillary-images.ts'

// Images for the ways of a task list: from the Graph API `images` near each way's line.

export type WayQuery = {
  /** Key of the result, for example the task id */
  key: string
  /** Line of the way in the direction of the OSM way (the side is told from it) */
  line: Point[]
  /** Side of the road that the task is about, for a cycleway mapped on the road; else null */
  side: Side | null
  /** Overrides `imageParams.maxDistanceM` */
  maxDistanceM?: number
  /** Overrides the number of images, for a task that has some already */
  limit?: number
  /** Images that the task has already; they are not chosen again */
  exclude?: ReadonlySet<string>
}

export type WayImages = Selection & {
  /** False when a cell along the way could not be loaded (the API gave up): the choice may miss images */
  complete: boolean
}

export type CoverageRun = {
  images: Map<string, WayImages>
  stats: CoverageStats
  seconds: number
}

/**
 * Loads (or reads from the cache in `cacheDir`) the images along all ways and chooses the images of each.
 * Without cache and without a token this throws; with a full cache it needs no token and no request.
 */
export async function imagesForWays(
  ways: WayQuery[],
  options: { cacheDir: string; asOf: Date; params?: Partial<ImageParams>; limit?: number },
): Promise<CoverageRun> {
  const started = Date.now()
  const params = { ...imageParams, ...options.params }
  const distanceOf = (way: WayQuery) => way.maxDistanceM ?? params.maxDistanceM
  const coverage = createCoverage(options.cacheDir, token)

  const cells = new Map<string, [number, number]>()
  for (const way of ways) {
    for (const cell of cellsAlongLine(way.line, distanceOf(way))) cells.set(cellKey(cell), cell)
  }
  log('mapillary', `${ways.length} ways, ${cells.size} grid cells`)
  const loaded = await coverage.loadCells([...cells.values()])

  const images = new Map<string, WayImages>()
  for (const way of ways) {
    const maxDistanceM = distanceOf(way)
    const { images: found, complete } = imagesAlongLine(way.line, maxDistanceM, loaded)
    const line = prepareLine(way.line)
    const near = nearImages(line, found, maxDistanceM).filter(
      (image) => !way.exclude?.has(image.id),
    )
    const selection = selectImages(near, {
      asOf: options.asOf,
      lengthM: line.lengthM,
      side: way.side,
      params: { ...params, maxDistanceM },
      limit: way.limit ?? options.limit,
    })
    images.set(way.key, { ...selection, complete })
  }
  const seconds = Math.round((Date.now() - started) / 100) / 10
  const { stats } = coverage
  log(
    'mapillary',
    `${stats.requests} requests, ${stats.cacheHits} boxes from the cache, ${stats.splits} splits, ${stats.truncated} boxes still full at the smallest size, ${stats.failed} boxes failed, ${seconds} s`,
  )
  if (stats.gaveUp || stats.failed > 0) {
    log(
      'mapillary',
      'WARNING: the API did not answer for some boxes. The list is written with what is cached; run it again to fill the rest.',
    )
  }
  return { images, stats, seconds }
}

/** Counts of tasks with at least 5, 1 to 4 and no images. */
export function imageBands(counts: number[]) {
  return {
    atLeast5: counts.filter((count) => count >= 5).length,
    oneToFour: counts.filter((count) => count >= 1 && count < 5).length,
    none: counts.filter((count) => count === 0).length,
  }
}

/** Line of a GeoJSON LineString (or the parts of a MultiLineString, joined) from its JSON text. */
export function lineFromGeometry(
  geometry: string | { type: string; coordinates: unknown },
): Point[] {
  const parsed = typeof geometry === 'string' ? JSON.parse(geometry) : geometry
  if (parsed.type === 'LineString') return parsed.coordinates as Point[]
  if (parsed.type === 'MultiLineString') return (parsed.coordinates as Point[][]).flat()
  throw new Error(`unexpected geometry ${parsed.type}`)
}
