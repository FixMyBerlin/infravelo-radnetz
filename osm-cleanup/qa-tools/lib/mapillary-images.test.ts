import { afterAll, beforeAll, expect, test } from 'bun:test'
import { mkdtemp, rm, utimes, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { featureImages, featureImagesMaxAgeMs, isFresh } from './mapillary-images.ts'

const day = 86_400_000

test('fresh: without a maximum age always, else by age of the file', () => {
  expect(isFresh(0, 10 * day)).toBe(true)
  expect(isFresh(0, 89 * day, featureImagesMaxAgeMs)).toBe(true)
  expect(isFresh(0, 91 * day, featureImagesMaxAgeMs)).toBe(false)
})

const realFetch = globalThis.fetch
let dir = ''
let calls = 0
beforeAll(async () => {
  dir = await mkdtemp(join(tmpdir(), 'mapillary-images-'))
  process.env.MAPILLARY_TOKEN ??= 'test-token'
})
afterAll(async () => {
  globalThis.fetch = realFetch
  await rm(dir, { recursive: true, force: true })
})

function answer(images: { id: string; captured_at: number }[]) {
  globalThis.fetch = (async () => {
    calls++
    return new Response(JSON.stringify({ id: 'f1', images: { data: images } }), { status: 200 })
  }) as unknown as typeof fetch
}

test('feature images: a cache file older than 90 days is fetched again, a younger one is not', async () => {
  const file = join(dir, 'f1.json')
  await writeFile(
    file,
    JSON.stringify({ id: 'f1', images: { data: [{ id: 'old', captured_at: 1 }] } }),
  )

  // Young file: no request
  calls = 0
  answer([{ id: 'new', captured_at: 2 }])
  expect((await featureImages(['f1'], dir)).get('f1')).toEqual([{ id: 'old', captured_at: 1 }])
  expect(calls).toBe(0)

  // 100 days old: fetched again and cached again
  const past = new Date(Date.now() - 100 * day)
  await utimes(file, past, past)
  expect((await featureImages(['f1'], dir)).get('f1')).toEqual([{ id: 'new', captured_at: 2 }])
  expect(calls).toBe(1)
  expect((await featureImages(['f1'], dir)).get('f1')).toEqual([{ id: 'new', captured_at: 2 }])
  expect(calls).toBe(1)
})
