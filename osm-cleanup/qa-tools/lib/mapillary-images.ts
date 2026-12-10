import { mkdir, readFile, stat, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { log } from './cli.ts'
import { exists } from './inputs.ts'

// Mapillary Graph API: images of a map feature and capture dates of images.
// Answers are cached on disk, one file per object, so a second run needs no request.

const apiUrl = 'https://graph.mapillary.com'
/** Pause between two requests (all workers together). */
const pauseMs = 120
const workers = 4

export type ImageRef = { id: string; captured_at: number }

/**
 * A map feature (a sign) is seen again by new images over time, so its image list is fetched again after
 * this long. Capture dates of single images do not change and are cached for good.
 */
export const featureImagesMaxAgeMs = 90 * 24 * 60 * 60 * 1000

/** The cache file is younger than `maxAgeMs`; without a maximum age a file is always fresh. */
export function isFresh(modifiedMs: number, nowMs: number, maxAgeMs?: number) {
  return maxAgeMs === undefined || nowMs - modifiedMs <= maxAgeMs
}

export function token() {
  const value = process.env.MAPILLARY_TOKEN
  if (!value) throw new Error('MAPILLARY_TOKEN is missing in .env')
  return value
}

let nextRequestAt = 0
async function politely() {
  const wait = nextRequestAt - Date.now()
  nextRequestAt = Math.max(nextRequestAt, Date.now()) + pauseMs
  if (wait > 0) await Bun.sleep(wait)
}

type ApiAnswer = { error?: { code?: number; message?: string } } & Record<string, unknown>

/**
 * One object by id. An id that does not exist (any more) is cached as `null`; other errors are retried and
 * then thrown. With `maxAgeMs` a cache file that is older is asked for again; when that fails the old file is
 * used and the run says so.
 */
async function getObject(id: string, fields: string, cacheFile: string, maxAgeMs?: number) {
  let stale: ApiAnswer | null | undefined
  if (await exists(cacheFile)) {
    const cached = JSON.parse(await readFile(cacheFile, 'utf8')) as ApiAnswer | null
    if (isFresh((await stat(cacheFile)).mtimeMs, Date.now(), maxAgeMs)) return cached
    stale = cached
  }
  const url = `${apiUrl}/${id}?${new URLSearchParams({ fields, access_token: token() })}`
  let lastError = ''
  for (let attempt = 0; attempt < 5; attempt++) {
    await politely()
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(60_000) })
      const data = (await response.json()) as ApiAnswer
      if (response.ok && !data.error) {
        await writeFile(cacheFile, JSON.stringify(data))
        return data
      }
      // 400 with code 100: the object does not exist (any more)
      if (response.status === 400 && data.error?.code === 100) {
        await writeFile(cacheFile, 'null')
        return null
      }
      lastError = `${response.status} ${data.error?.message ?? ''}`
    } catch (error) {
      lastError = String(error)
    }
    await Bun.sleep(2000 * (attempt + 1))
  }
  if (stale !== undefined) {
    log('mapillary', `${id}: could not be fetched again, the older answer is used`)
    return stale
  }
  throw new Error(
    `Mapillary request for ${id} failed: ${lastError.replace(/access_token=\S+/g, '')}`,
  )
}

async function parallel<T>(items: T[], task: (item: T) => Promise<void>) {
  let next = 0
  await Promise.all(
    Array.from({ length: Math.min(workers, items.length) }, async () => {
      while (next < items.length) await task(items[next++]!)
    }),
  )
}

/** Images that show each map feature (a sign), with capture date. Features that are gone give an empty list. */
export async function featureImages(featureIds: string[], cacheDir: string) {
  await mkdir(cacheDir, { recursive: true })
  const result = new Map<string, ImageRef[]>()
  let done = 0
  await parallel([...new Set(featureIds)], async (id) => {
    const data = await getObject(
      id,
      'id,images{id,captured_at}',
      join(cacheDir, `${id}.json`),
      featureImagesMaxAgeMs,
    )
    const images = (data?.images as { data?: ImageRef[] } | undefined)?.data ?? []
    result.set(id, images)
    if (++done % 200 === 0) log('mapillary', `${done} features`)
  })
  return result
}

/** Capture time (ms) per image id; images that are gone are left out. */
export async function imageDates(imageIds: string[], cacheDir: string) {
  await mkdir(cacheDir, { recursive: true })
  const result = new Map<string, number>()
  let done = 0
  await parallel([...new Set(imageIds)], async (id) => {
    const data = await getObject(id, 'id,captured_at', join(cacheDir, `${id}.json`))
    if (typeof data?.captured_at === 'number') result.set(id, data.captured_at)
    if (++done % 200 === 0) log('mapillary', `${done} images`)
  })
  return result
}
