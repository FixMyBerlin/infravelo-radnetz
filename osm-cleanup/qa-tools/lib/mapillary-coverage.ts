import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { log } from './cli.ts'
import type { CoverImage, Point } from './image-selection.ts'
import { exists } from './inputs.ts'

// Mapillary Graph API `images` in a bounding box, for the places along the ways of a task list.
// The ways are covered by a fixed grid of cells. Every answer is cached as one file per box, so a second
// run makes no request. A cell that comes back full is split into four boxes, each cached on its own.

export const coverageParams = {
  apiUrl: 'https://graph.mapillary.com/images',
  fields: 'id,captured_at,geometry,is_pano,compass_angle,sequence',
  /**
   * Edge of a grid cell in degrees (about 85 x 140 m in Berlin). Larger boxes are not used on purpose:
   * the API does not complain about a box of 0.005 degrees, but it answers with a third of the images
   * (1,437 instead of 4,255 in Kreuzberg) without reaching its cap of 2,000. In the dense middle of
   * Berlin even a box of 0.0025 degrees often ends in an HTTP 500 after 5 to 20 seconds.
   */
  cellDeg: 0.00125,
  /** A full box is not split below this edge; whatever it returns is used. */
  minBoxDeg: 0.0004,
  /** The API answers with at most this many images per request. */
  apiLimit: 2000,
  /** Pause between two requests (all workers together): four requests per second at most. */
  pauseMs: 250,
  workers: 6,
  /** Attempts for a request that is answered with 429, a timeout or a network error. */
  attempts: 5,
  /** Attempts for HTTP 5xx: a box that is too dense fails every time, so it is split sooner. */
  serverAttempts: 2,
  timeoutMs: 60_000,
  /** After this many boxes in a row that failed for good, the run stops asking. */
  giveUpAfter: 6,
} as const

/** `[west, south, east, north]` */
export type Bbox = [number, number, number, number]

// --- Pure: boxes and cells ---

const keyDecimals = 7

export function bboxKey(bbox: Bbox) {
  return bbox.map((value) => value.toFixed(keyDecimals)).join('_')
}

const round = (value: number) => Number(value.toFixed(keyDecimals))

/** Box of the grid cell with index `[tx, ty]`. */
export function cellBbox(
  [tx, ty]: [number, number],
  cellDeg: number = coverageParams.cellDeg,
): Bbox {
  return [
    round(tx * cellDeg),
    round(ty * cellDeg),
    round((tx + 1) * cellDeg),
    round((ty + 1) * cellDeg),
  ]
}

/** The four quarters of a box: south-west, south-east, north-west, north-east. */
export function splitBbox([x0, y0, x1, y1]: Bbox): [Bbox, Bbox, Bbox, Bbox] {
  const xm = round((x0 + x1) / 2)
  const ym = round((y0 + y1) / 2)
  return [
    [x0, y0, xm, ym],
    [xm, y0, x1, ym],
    [x0, ym, xm, y1],
    [xm, ym, x1, y1],
  ]
}

const metresPerDegreeLat = 111_200

/**
 * Grid cells that a line plus `marginM` on each side touches. The line is walked in steps of
 * `stepM`; each step adds the cells under a square of `marginM + stepM` around it.
 */
export function cellsAlongLine(
  line: Point[],
  marginM: number,
  cellDeg: number = coverageParams.cellDeg,
  stepM = 10,
) {
  const cells = new Map<string, [number, number]>()
  const add = (lon: number, lat: number) => {
    const reachLat = (marginM + stepM) / metresPerDegreeLat
    const reachLon = (marginM + stepM) / (metresPerDegreeLat * Math.cos((lat * Math.PI) / 180))
    for (
      let tx = Math.floor((lon - reachLon) / cellDeg);
      tx <= Math.floor((lon + reachLon) / cellDeg);
      tx++
    ) {
      for (
        let ty = Math.floor((lat - reachLat) / cellDeg);
        ty <= Math.floor((lat + reachLat) / cellDeg);
        ty++
      ) {
        cells.set(`${tx}_${ty}`, [tx, ty])
      }
    }
  }
  const first = line[0]
  if (!first) return []
  add(first[0], first[1])
  for (let index = 1; index < line.length; index++) {
    const [lon0, lat0] = line[index - 1]!
    const [lon1, lat1] = line[index]!
    const metres = Math.hypot(
      (lon1 - lon0) * metresPerDegreeLat * Math.cos((lat0 * Math.PI) / 180),
      (lat1 - lat0) * metresPerDegreeLat,
    )
    const steps = Math.max(1, Math.ceil(metres / stepM))
    for (let step = 1; step <= steps; step++) {
      add(lon0 + ((lon1 - lon0) * step) / steps, lat0 + ((lat1 - lat0) * step) / steps)
    }
  }
  return [...cells.values()]
}

export const cellKey = ([tx, ty]: [number, number]) => `${tx}_${ty}`

// --- Cache format ---

/** One image as stored: `[id, captured_at, lon, lat, is_pano (0/1), sequence, compass_angle]`. */
export type StoredImage = [string, number, number, number, 0 | 1, string, number | null]

/** `truncated`: the box was still full at the smallest size, so images may be missing (kept for later runs). */
export type CacheFile = { bbox: Bbox; split: boolean; images: StoredImage[]; truncated?: boolean }

type ApiImage = {
  id?: string
  captured_at?: number | string
  geometry?: { coordinates?: [number, number] }
  is_pano?: boolean
  compass_angle?: number
  sequence?: string
}

/** Images of an API answer in the stored form; entries without id, date or position are dropped. */
export function storeImages(data: ApiImage[]): StoredImage[] {
  const result: StoredImage[] = []
  for (const entry of data) {
    const coordinates = entry.geometry?.coordinates
    const capturedAt =
      typeof entry.captured_at === 'string' ? Date.parse(entry.captured_at) : entry.captured_at
    if (!entry.id || !coordinates || typeof capturedAt !== 'number' || Number.isNaN(capturedAt))
      continue
    result.push([
      entry.id,
      capturedAt,
      coordinates[0],
      coordinates[1],
      entry.is_pano ? 1 : 0,
      entry.sequence ?? '',
      typeof entry.compass_angle === 'number' ? entry.compass_angle : null,
    ])
  }
  return result
}

export function fromStored(stored: StoredImage): CoverImage {
  return {
    id: stored[0],
    capturedAt: stored[1],
    lon: stored[2],
    lat: stored[3],
    isPano: stored[4] === 1,
    sequence: stored[5],
    compass: stored[6],
  }
}

export type LoadedCells = Map<string, { images: CoverImage[]; complete: boolean }>

/** The images of all cells that a line touches (with `marginM`), and whether every one of them is complete. */
export function imagesAlongLine(line: Point[], marginM: number, loaded: LoadedCells) {
  const images: CoverImage[] = []
  let complete = true
  for (const cell of cellsAlongLine(line, marginM)) {
    const found = loaded.get(cellKey(cell))
    if (!found) {
      complete = false
      continue
    }
    images.push(...found.images)
    complete &&= found.complete
  }
  return { images, complete }
}

// --- API ---

export type CoverageStats = {
  /** HTTP requests made, retries included */
  requests: number
  /** Boxes read from disk */
  cacheHits: number
  /** Full boxes that were split */
  splits: number
  /** Boxes that were still full at the smallest size (images may be missing) */
  truncated: number
  /** Boxes that could not be loaded (the run stopped or the box failed for good) */
  failed: number
  /** The run stopped asking after repeated failures */
  gaveUp: boolean
}

/** Error text without the access token, which is part of the request URL. */
function describeError(error: unknown, secret: string) {
  return String(error)
    .replaceAll(secret, '<token>')
    .replace(/access_token=[^&\s]+/g, 'access_token=<token>')
}

/**
 * Loader for the cells of one list. `cacheDir` gets one JSON file per box. Pass `token` as a function so
 * that a run that finds everything in the cache needs no `MAPILLARY_TOKEN`.
 */
export function createCoverage(
  cacheDir: string,
  token: () => string,
  options: { fetchImpl?: typeof fetch; pauseMs?: number; backoffMs?: number } = {},
) {
  const fetchImpl = options.fetchImpl ?? fetch
  const pauseMs = options.pauseMs ?? coverageParams.pauseMs
  const backoffMs = options.backoffMs ?? 2000
  const stats: CoverageStats = {
    requests: 0,
    cacheHits: 0,
    splits: 0,
    truncated: 0,
    failed: 0,
    gaveUp: false,
  }
  let failedInARow = 0
  let nextRequestAt = 0

  async function politely() {
    const wait = nextRequestAt - Date.now()
    nextRequestAt = Math.max(nextRequestAt, Date.now()) + pauseMs
    if (wait > 0) await Bun.sleep(wait)
  }

  type Answer =
    | { kind: 'ok'; images: StoredImage[]; full: boolean }
    | { kind: 'rejected' }
    /** `server`: the API answered with 5xx every time, which is also what a box with too many images gets */
    | { kind: 'failed'; server: boolean; error: string }

  async function request(bbox: Bbox): Promise<Answer> {
    const key = bboxKey(bbox)
    // A missing token stops the run here, it is not a failure of the API
    const secret = token()
    let lastError = ''
    let lastServer = false
    let serverErrors = 0
    for (let attempt = 0; attempt < coverageParams.attempts; attempt++) {
      if (stats.gaveUp) return { kind: 'failed', server: false, error: 'stopped' }
      await politely()
      stats.requests++
      let retryAfterMs = 0
      try {
        const url = `${coverageParams.apiUrl}?${new URLSearchParams({
          access_token: secret,
          fields: coverageParams.fields,
          bbox: bbox.map((value) => value.toFixed(keyDecimals)).join(','),
          limit: String(coverageParams.apiLimit),
        })}`
        const response = await fetchImpl(url, {
          signal: AbortSignal.timeout(coverageParams.timeoutMs),
        })
        const retryAfter = Number(response.headers.get('retry-after'))
        if (Number.isFinite(retryAfter) && retryAfter > 0) retryAfterMs = retryAfter * 1000
        if (response.status === 429 || response.status >= 500) {
          lastError = `HTTP ${response.status}`
          lastServer = response.status >= 500
          if (lastServer && ++serverErrors >= coverageParams.serverAttempts) break
        } else {
          const data = (await response.json()) as {
            data?: ApiImage[]
            error?: { message?: string }
          }
          if (response.ok && Array.isArray(data.data)) {
            failedInARow = 0
            return {
              kind: 'ok',
              images: storeImages(data.data),
              full: data.data.length >= coverageParams.apiLimit,
            }
          }
          // Other 4xx (for example a box that is too large): asking again does not help
          if (response.status >= 400 && response.status < 500) {
            log('mapillary', `${key}: HTTP ${response.status} ${data.error?.message ?? ''}`)
            failedInARow = 0
            return { kind: 'rejected' }
          }
          lastError = `HTTP ${response.status} ${data.error?.message ?? ''}`
        }
      } catch (error) {
        lastError = describeError(error, secret)
        lastServer = false
      }
      await Bun.sleep(Math.max(retryAfterMs, backoffMs * 2 ** attempt))
    }
    return { kind: 'failed', server: lastServer, error: lastError }
  }

  /** A box that fails for good counts; after `giveUpAfter` in a row the run stops. */
  function noteFailure(bbox: Bbox, error: string) {
    log('mapillary', `${bboxKey(bbox)}: failed (${error})`)
    failedInARow++
    if (failedInARow >= coverageParams.giveUpAfter) {
      stats.gaveUp = true
      log('mapillary', `${failedInARow} boxes in a row failed: stop asking, keep the cache`)
    }
  }

  async function writeCache(bbox: Bbox, file: CacheFile) {
    const path = join(cacheDir, `${bboxKey(bbox)}.json`)
    // Write beside and rename, so an aborted run never leaves half a file
    await writeFile(`${path}.tmp`, JSON.stringify(file))
    await rename(`${path}.tmp`, path)
  }

  /** Images of a box. `complete` is false when a part could not be loaded. */
  async function loadBox(bbox: Bbox): Promise<{ images: StoredImage[]; complete: boolean }> {
    const path = join(cacheDir, `${bboxKey(bbox)}.json`)
    let file: CacheFile | undefined
    if (await exists(path)) {
      file = JSON.parse(await readFile(path, 'utf8')) as CacheFile
      stats.cacheHits++
      if (file.truncated) stats.truncated++
    } else {
      const answer = await request(bbox)
      const small = bbox[2] - bbox[0] <= coverageParams.minBoxDeg
      if (answer.kind === 'ok') {
        const full = answer.full && !small
        const truncated = answer.full && small
        file = {
          bbox,
          split: full,
          images: full ? [] : answer.images,
          ...(truncated ? { truncated } : {}),
        }
        if (truncated) stats.truncated++
        await writeCache(bbox, file)
      } else if (!small && (answer.kind === 'rejected' || (answer.server && !stats.gaveUp))) {
        // Too many images for the API: ask for the four quarters
        file = { bbox, split: true, images: [] }
        await writeCache(bbox, file)
      } else {
        if (answer.kind === 'failed' && !stats.gaveUp) noteFailure(bbox, answer.error)
        stats.failed++
        return { images: [], complete: false }
      }
    }
    if (!file.split) return { images: file.images, complete: true }
    stats.splits++
    const images: StoredImage[] = []
    let complete = true
    for (const part of splitBbox(bbox)) {
      const loaded = await loadBox(part)
      images.push(...loaded.images)
      complete &&= loaded.complete
    }
    return { images, complete }
  }

  /** Loads the cells, in parallel. Returns the images per cell key (`tx_ty`). */
  async function loadCells(cells: [number, number][]) {
    await mkdir(cacheDir, { recursive: true })
    const result: LoadedCells = new Map()
    const queue = [...cells]
    let done = 0
    await Promise.all(
      Array.from({ length: Math.min(coverageParams.workers, queue.length) }, async () => {
        for (let cell = queue.shift(); cell; cell = queue.shift()) {
          const loaded = await loadBox(cellBbox(cell))
          result.set(cellKey(cell), {
            images: loaded.images.map(fromStored),
            complete: loaded.complete,
          })
          if (++done % 100 === 0) {
            log('mapillary', `${done}/${cells.length} cells, ${stats.requests} requests`)
          }
        }
      }),
    )
    return result
  }

  return { loadCells, stats }
}
