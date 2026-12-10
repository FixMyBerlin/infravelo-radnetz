import { afterAll, beforeAll, expect, test } from 'bun:test'
import { mkdtemp, readdir, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import {
  bboxKey,
  cellBbox,
  cellsAlongLine,
  coverageParams,
  createCoverage,
  imagesAlongLine,
  splitBbox,
  storeImages,
  type Bbox,
} from './mapillary-coverage.ts'

test('cell boxes: on a grid, neighbours share an edge', () => {
  expect(cellBbox([5360, 21000], 0.0025)).toEqual([13.4, 52.5, 13.4025, 52.5025])
  expect(cellBbox([5361, 21000], 0.0025)[0]).toBe(cellBbox([5360, 21000], 0.0025)[2])
  // The default grid is finer, and on the same lines
  expect(cellBbox([10720, 42000])).toEqual([13.4, 52.5, 13.40125, 52.50125])
})

test('split: four quarters that make up the box', () => {
  const parts = splitBbox([13.4, 52.5, 13.4025, 52.5025])
  expect(parts).toEqual([
    [13.4, 52.5, 13.40125, 52.50125],
    [13.40125, 52.5, 13.4025, 52.50125],
    [13.4, 52.50125, 13.40125, 52.5025],
    [13.40125, 52.50125, 13.4025, 52.5025],
  ])
  expect(new Set(parts.map(bboxKey)).size).toBe(4)
  // Splitting twice does not drift
  expect(splitBbox(parts[3]!)[3]).toEqual([13.401875, 52.501875, 13.4025, 52.5025])
})

test('cells along a line: one for a short line in the middle of a cell, more where it crosses edges', () => {
  const centre: [number, number] = [13.40125, 52.50125]
  expect(cellsAlongLine([centre, [centre[0], centre[1] + 0.0002]], 12, 0.0025)).toHaveLength(1)
  // 600 m to the north crosses two or three rows of cells
  const long = cellsAlongLine([centre, [centre[0], centre[1] + 0.0054]], 12, 0.0025)
  expect(new Set(long.map(([, ty]) => ty)).size).toBe(3)
  expect(long.every(([tx]) => tx === 5360)).toBe(true)
  // A margin that reaches over the edge adds the neighbour
  const nearEdge = cellsAlongLine([[13.4, 52.50125]], 12, 0.0025)
  expect(nearEdge.map(([tx]) => tx).toSorted((a, b) => a - b)).toEqual([5359, 5360])
  expect(cellsAlongLine([], 12)).toEqual([])
})

test('stored images: compact form, entries without position or date are dropped', () => {
  expect(
    storeImages([
      {
        id: '1',
        captured_at: 1000,
        geometry: { coordinates: [13.4, 52.5] },
        is_pano: true,
        compass_angle: 90,
        sequence: 'x',
      },
      { id: '2', captured_at: 1000 },
      { id: '3', geometry: { coordinates: [13.4, 52.5] } },
    ]),
  ).toEqual([['1', 1000, 13.4, 52.5, 1, 'x', 90]])
})

// --- Loader with a fake API ---

let dir: string
beforeAll(async () => {
  dir = await mkdtemp(join(tmpdir(), 'coverage-test-'))
})
afterAll(async () => {
  await rm(dir, { recursive: true, force: true })
})

const entry = (id: string, lon: number, lat: number) => ({
  id,
  captured_at: 1_700_000_000_000,
  geometry: { coordinates: [lon, lat] },
  is_pano: false,
  compass_angle: 0,
  sequence: 'seq',
})

/** A fake API: `answer` gets the box and returns the images or an HTTP status. */
function fakeApi(answer: (bbox: Bbox) => ReturnType<typeof entry>[] | number) {
  const calls: Bbox[] = []
  const fetchImpl = (async (input: string | URL | Request) => {
    const url = new URL(
      typeof input === 'string' ? input : input instanceof URL ? input.href : input.url,
    )
    const bbox = url.searchParams.get('bbox')!.split(',').map(Number) as Bbox
    calls.push(bbox)
    const result = answer(bbox)
    if (typeof result === 'number') return new Response('{}', { status: result })
    return new Response(JSON.stringify({ data: result }), { status: 200 })
  }) as typeof fetch
  return { calls, fetchImpl }
}

const fast = { pauseMs: 0, backoffMs: 1 }
const cell: [number, number] = [10720, 42000]

test('loader: an answer is cached and a second run makes no request', async () => {
  const cacheDir = join(dir, 'plain')
  const api = fakeApi(() => [entry('a', 13.401, 52.501)])
  const first = createCoverage(cacheDir, () => 'secret', { ...fast, fetchImpl: api.fetchImpl })
  const loaded = await first.loadCells([cell])
  expect(first.stats.requests).toBe(1)
  expect(loaded.get('10720_42000')?.images.map((image) => image.id)).toEqual(['a'])

  const second = fakeApi(() => 500)
  const again = createCoverage(cacheDir, () => 'secret', { ...fast, fetchImpl: second.fetchImpl })
  const cached = await again.loadCells([cell])
  expect(second.calls).toHaveLength(0)
  expect(again.stats.cacheHits).toBe(1)
  expect(cached.get('10720_42000')?.images).toHaveLength(1)
  // The result of the cells can be searched along a line
  const found = imagesAlongLine(
    [
      [13.4005, 52.5005],
      [13.4005, 52.5008],
    ],
    12,
    cached,
  )
  expect(found.complete).toBe(true)
  expect(found.images).toHaveLength(1)
})

test('loader: a full answer is split into four boxes, each cached', async () => {
  const cacheDir = join(dir, 'split')
  const whole = Array.from({ length: coverageParams.apiLimit }, (_, index) =>
    entry(`w${index}`, 13.4, 52.5),
  )
  const api = fakeApi((bbox) =>
    bbox[2] - bbox[0] > 0.0009 ? whole : [entry(`q${bbox[0]}_${bbox[1]}`, bbox[0], bbox[1])],
  )
  const coverage = createCoverage(cacheDir, () => 'secret', { ...fast, fetchImpl: api.fetchImpl })
  const loaded = await coverage.loadCells([cell])
  expect(api.calls).toHaveLength(5)
  expect(coverage.stats.splits).toBe(1)
  expect(loaded.get('10720_42000')?.images).toHaveLength(4)
  expect(loaded.get('10720_42000')?.complete).toBe(true)
  expect(await readdir(cacheDir)).toHaveLength(5)

  const second = fakeApi(() => 500)
  const again = createCoverage(cacheDir, () => 'secret', { ...fast, fetchImpl: second.fetchImpl })
  expect((await again.loadCells([cell])).get('10720_42000')?.images).toHaveLength(4)
  expect(second.calls).toHaveLength(0)
})

test('loader: a full box at the smallest size is used as it is', async () => {
  const cacheDir = join(dir, 'small')
  const crowded = Array.from({ length: coverageParams.apiLimit }, (_, index) =>
    entry(`c${index}`, 13.4, 52.5),
  )
  // The cell is full, its quarters and their quarters too, down to the smallest size
  const api = fakeApi(() => crowded)
  const coverage = createCoverage(cacheDir, () => 'secret', { ...fast, fetchImpl: api.fetchImpl })
  await coverage.loadCells([cell])
  // 0.00125 -> 0.000625 -> 0.0003125 (below the minimum 0.0004)
  expect(coverage.stats.truncated).toBe(16)

  // The flag is part of the cache: a later run that reads the files still knows the boxes were full
  const second = fakeApi(() => 500)
  const again = createCoverage(cacheDir, () => 'secret', { ...fast, fetchImpl: second.fetchImpl })
  await again.loadCells([cell])
  expect(second.calls).toHaveLength(0)
  expect(again.stats.truncated).toBe(16)
})

test('loader: a box the API rejects is split; repeated failures stop the run and keep the cache', async () => {
  const cacheDir = join(dir, 'rejected')
  const rejecting = fakeApi((bbox) =>
    bbox[2] - bbox[0] > 0.0009 ? 400 : [entry('x', bbox[0], bbox[1])],
  )
  const coverage = createCoverage(cacheDir, () => 'secret', {
    ...fast,
    fetchImpl: rejecting.fetchImpl,
  })
  const loaded = await coverage.loadCells([cell])
  expect(loaded.get('10720_42000')?.images).toHaveLength(4)

  // Server errors: after `giveUpAfter` boxes in a row the run stops asking
  const failing = fakeApi(() => 503)
  const broken = createCoverage(join(dir, 'broken'), () => 'secret', {
    ...fast,
    fetchImpl: failing.fetchImpl,
  })
  const cells = Array.from({ length: 12 }, (_, index): [number, number] => [10720 + index, 42000])
  const result = await broken.loadCells(cells)
  expect(broken.stats.gaveUp).toBe(true)
  // Boxes that are too big for the API are split first; the run stops when the small ones keep failing
  expect(broken.stats.failed).toBeGreaterThanOrEqual(coverageParams.giveUpAfter)
  expect([...result.values()].every((value) => !value.complete)).toBe(true)
  // Once the run has stopped there are no more requests
  expect(failing.calls.length).toBeLessThan(12 * 21 * coverageParams.serverAttempts)
})

test('loader: a missing token stops the run', async () => {
  const cacheDir = join(dir, 'token')
  const none = createCoverage(cacheDir, () => {
    throw new Error('MAPILLARY_TOKEN is missing')
  })
  const error = await none.loadCells([cell]).then(
    () => null,
    (caught: unknown) => String(caught),
  )
  expect(error).toContain('MAPILLARY_TOKEN')
})
