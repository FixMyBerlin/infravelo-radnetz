import { expect, test } from 'bun:test'
import {
  imageParams,
  locate,
  mergeIds,
  nearImages,
  onKnownSide,
  onSide,
  prepareLine,
  recentCutoff,
  selectImages,
  sideCompass,
  spreadAlong,
  type CoverImage,
  type NearImage,
  type Point,
} from './image-selection.ts'

// A line that runs north for about 222 m
const lon0 = 13.4
const lat0 = 52.5
const line: Point[] = [
  [lon0, lat0],
  [lon0, lat0 + 0.002],
]
const prepared = prepareLine(line)
const metresPerDegreeLon = 111_200 * Math.cos((lat0 * Math.PI) / 180)

const asOf = new Date('2026-11-18T00:00:00Z')
const day = 86_400_000

/** An image `along` metres from the start of the line and `east` metres east of it (the right side). */
function image(
  id: string,
  options: {
    ageDays?: number
    along?: number
    east?: number
    pano?: boolean
    sequence?: string
  } = {},
): CoverImage {
  const { ageDays = 10, along = 0, east = 0, pano = false, sequence = `seq-${id}` } = options
  return {
    id,
    capturedAt: asOf.getTime() - ageDays * day,
    lon: lon0 + east / metresPerDegreeLon,
    lat: lat0 + along / 111_200,
    isPano: pano,
    sequence,
    compass: null,
  }
}

const near = (images: CoverImage[], maxDistanceM = 12): NearImage[] =>
  nearImages(prepared, images, maxDistanceM)

test('line: length in metres', () => {
  expect(prepared.lengthM).toBeGreaterThan(221)
  expect(prepared.lengthM).toBeLessThan(223.5)
})

test('locate: distance, position along the line and side', () => {
  const east = locate(prepared, lon0 + 5 / metresPerDegreeLon, lat0 + 50 / 111_200)
  expect(east.distanceM).toBeCloseTo(5, 1)
  expect(east.alongM).toBeCloseTo(50, 0)
  // Running north, east is on the right
  expect(east.lateralM).toBeCloseTo(-5, 1)
  const west = locate(prepared, lon0 - 3 / metresPerDegreeLon, lat0 + 50 / 111_200)
  expect(west.lateralM).toBeCloseTo(3, 1)
  // Beyond the end the nearest point is the end vertex
  const past = locate(prepared, lon0, lat0 + 0.003)
  expect(past.alongM).toBeCloseTo(prepared.lengthM, 3)
  expect(past.distanceM).toBeGreaterThan(100)
})

test('side: neutral close to the centre line, otherwise left or right', () => {
  expect(onSide({ lateralM: 3 }, 'left', 1)).toBe(true)
  expect(onSide({ lateralM: 3 }, 'right', 1)).toBe(false)
  expect(onSide({ lateralM: -3 }, 'right', 1)).toBe(true)
  expect(onSide({ lateralM: 0.4 }, 'right', 1)).toBe(true)
  expect(onSide({ lateralM: 3 }, null, 1)).toBe(true)
})

test('near images: within the distance, each id once', () => {
  const result = near([
    image('close', { east: 4 }),
    image('edge', { east: 11 }),
    image('far', { east: 13 }),
    image('close', { east: 4 }),
    image('away', { along: 400 }),
  ])
  expect(result.map((entry) => entry.id)).toEqual(['close', 'edge'])
  expect(near([image('wide', { east: 14 })], 15)).toHaveLength(1)
})

test('recent window: calendar months before the day', () => {
  expect(new Date(recentCutoff(asOf, 24)).toISOString().slice(0, 10)).toBe('2024-11-18')
})

test('spread: the newest image of each piece of the line comes first', () => {
  // 222 m with pieces of about 30 m: 8 pieces. Two images per piece, the newer is the one wanted.
  const images = Array.from({ length: 16 }, (_, index) =>
    image(`i${index}`, { along: (index % 8) * 27.7 + 2, ageDays: index < 8 ? 100 : 5 }),
  )
  const picked = spreadAlong(near(images), prepared.lengthM, 8, {
    side: null,
    params: imageParams,
  })
  expect(picked).toHaveLength(8)
  expect(picked.every((entry) => entry.capturedAt === asOf.getTime() - 5 * day)).toBe(true)
  expect(
    new Set(picked.map((entry) => Math.floor(entry.alongM / (prepared.lengthM / 8)))).size,
  ).toBe(8)
})

test('spread: what is left fills up, sequences that are not in yet go first', () => {
  const images = [
    image('a1', { along: 5, ageDays: 1, sequence: 'A' }),
    image('a2', { along: 6, ageDays: 2, sequence: 'A' }),
    image('a3', { along: 7, ageDays: 3, sequence: 'A' }),
    image('b1', { along: 8, ageDays: 400, sequence: 'B' }),
  ]
  // One piece only (short line), so the first pass gives a1; the fill takes the other sequence next
  const picked = spreadAlong(near(images), 20, 3, { side: null, params: imageParams })
  expect(picked.map((entry) => entry.id)).toEqual(['a1', 'b1', 'a2'])
})

test('spread: an image on the cycleway side beats a newer one on the other side', () => {
  const images = [
    image('west-new', { east: -4, ageDays: 1 }),
    image('east-old', { east: 4, ageDays: 300 }),
  ]
  const right = spreadAlong(near(images), 20, 1, { side: 'right', params: imageParams })
  expect(right.map((entry) => entry.id)).toEqual(['east-old'])
  const left = spreadAlong(near(images), 20, 1, { side: 'left', params: imageParams })
  expect(left.map((entry) => entry.id)).toEqual(['west-new'])
  // No image on the side: the newest of the other side is taken
  const only = spreadAlong(near([images[0]!]), 20, 1, { side: 'right', params: imageParams })
  expect(only).toHaveLength(1)
})

test('selection: recent images only when there are at least five, else older ones join', () => {
  const recent = Array.from({ length: 5 }, (_, index) =>
    image(`r${index}`, { along: index * 40, ageDays: 30 + index }),
  )
  const old = Array.from({ length: 4 }, (_, index) =>
    image(`o${index}`, { along: index * 40 + 10, ageDays: 900 + index }),
  )
  const enough = selectImages(near([...recent, ...old]), { asOf, lengthM: prepared.lengthM })
  expect(enough.ids.every((id) => id.startsWith('r'))).toBe(true)
  expect(enough.recentCount).toBe(5)

  const few = selectImages(near([...recent.slice(0, 4), ...old]), {
    asOf,
    lengthM: prepared.lengthM,
  })
  expect(few.ids).toHaveLength(8)
  // Newest first: the recent ones, then the older ones
  expect(few.ids.slice(0, 4).every((id) => id.startsWith('r'))).toBe(true)
  expect(few.ids.slice(4).every((id) => id.startsWith('o'))).toBe(true)
})

test('selection: panoramas only after the ordinary photos', () => {
  const photos = [
    image('p1', { along: 10, ageDays: 400 }),
    image('p2', { along: 100, ageDays: 500 }),
  ]
  const panos = [image('s1', { along: 50, ageDays: 5, pano: true })]
  const result = selectImages(near([...photos, ...panos]), { asOf, lengthM: prepared.lengthM })
  // Fewer than 5 in the window (one pano), so the pool is all three; photos first, the pano after them
  expect(result.ids).toEqual(['p1', 'p2', 's1'])
  // Enough photos: the panorama is not used
  const many = Array.from({ length: 20 }, (_, index) => image(`m${index}`, { along: index * 10 }))
  const full = selectImages(near([...many, ...panos]), { asOf, lengthM: prepared.lengthM })
  expect(full.ids).toHaveLength(20)
  expect(full.ids).not.toContain('s1')
})

test('selection: at most 20, newest first, limit can be lowered', () => {
  const images = Array.from({ length: 60 }, (_, index) =>
    image(`n${index}`, {
      along: (index * 3.5) % 220,
      ageDays: index + 1,
      sequence: `s${index % 4}`,
    }),
  )
  const result = selectImages(near(images), { asOf, lengthM: prepared.lengthM })
  expect(result.ids).toHaveLength(20)
  const dates = result.images.map((entry) => entry.capturedAt)
  expect(dates).toEqual(dates.toSorted((a, b) => b - a))
  expect(
    selectImages(near(images), { asOf, lengthM: prepared.lengthM, limit: 8 }).ids,
  ).toHaveLength(8)
  expect(
    selectImages(near(images), { asOf, lengthM: prepared.lengthM, limit: 99 }).ids,
  ).toHaveLength(20)
  expect(selectImages([], { asOf, lengthM: 10 }).ids).toEqual([])
})

test('selection: a side task shows only images of its side (and images too close to tell)', () => {
  const images = [
    image('e1', { along: 10, east: 4 }),
    image('e2', { along: 100, east: 4 }),
    image('w1', { along: 190, east: -4 }),
    image('mid', { along: 150, east: 0.3 }),
  ]
  const right = selectImages(near(images), { asOf, lengthM: prepared.lengthM, side: 'right' })
  expect(right.ids.toSorted()).toEqual(['e1', 'e2', 'mid'])
  expect(right.onSideCount).toBe(3)
  // The tag image comes from the images of which the side is known
  expect(right.sideIds.toSorted()).toEqual(['e1', 'e2'])
  const left = selectImages(near(images), { asOf, lengthM: prepared.lengthM, side: 'left' })
  expect(left.ids.toSorted()).toEqual(['mid', 'w1'])
  expect(left.sideIds).toEqual(['w1'])
  // No image on the side: no image
  expect(
    selectImages(near([images[0]!]), { asOf, lengthM: prepared.lengthM, side: 'left' }).ids,
  ).toEqual([])
  // Without a side nothing is left out
  const both = selectImages(near(images), { asOf, lengthM: prepared.lengthM })
  expect(both.ids).toHaveLength(4)
  expect(both.sideIds).toEqual(both.ids)
})

test('known side: not for images near the centre line', () => {
  expect(onKnownSide({ lateralM: 3 }, 'left', 1)).toBe(true)
  expect(onKnownSide({ lateralM: 3 }, 'right', 1)).toBe(false)
  expect(onKnownSide({ lateralM: -3 }, 'right', 1)).toBe(true)
  expect(onKnownSide({ lateralM: 0.4 }, 'right', 1)).toBe(false)
})

test('compass side of a road: the side of the direction of travel turned to the compass', () => {
  const north: Point[] = [
    [13.4, 52.5],
    [13.4, 52.501],
  ]
  // Going north: left is west, right is east
  expect(sideCompass(north, 'left')).toBe('Westseite')
  expect(sideCompass(north, 'right')).toBe('Ostseite')
  const east: Point[] = [
    [13.4, 52.5],
    [13.402, 52.5],
  ]
  expect(sideCompass(east, 'left')).toBe('Nordseite')
  expect(sideCompass(east, 'right')).toBe('Südseite')
  const southWest: Point[] = [
    [13.4, 52.5],
    [13.399, 52.499],
  ]
  expect(sideCompass(southWest, 'left')).toBe('Südostseite')
  expect(sideCompass(southWest, 'right')).toBe('Nordwestseite')
  // A loop has no direction
  expect(
    sideCompass(
      [
        [13.4, 52.5],
        [13.4, 52.501],
        [13.4, 52.5],
      ],
      'left',
    ),
  ).toBeNull()
})

test('merge ids: in order, each once, at most the limit', () => {
  expect(mergeIds([['a', 'b'], ['b', 'c'], ['d']], 3)).toEqual(['a', 'b', 'c'])
})
