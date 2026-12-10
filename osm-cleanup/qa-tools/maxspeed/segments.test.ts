import { expect, test } from 'bun:test'
import { buildSegments, median, type PointRow } from './segments.ts'

function point(part: number, dist: number, status = 'abweichend', osm = 30, senat = 50): PointRow {
  return {
    ptId: part * 1000 + dist,
    part,
    dist,
    status,
    osmMaxspeed: osm,
    senatMaxspeed: senat,
    attributes: {},
  }
}

test('consecutive points with the same status and values form one section', () => {
  const segments = buildSegments([point(1, 25), point(1, 75), point(1, 125)], ['abweichend'])
  expect(segments).toHaveLength(1)
  expect(segments[0]).toMatchObject({ part: 1, von: 25, bis: 125, punkte: 3 })
})

test('other statuses are left out and a gap of more than 1.5 steps splits a section', () => {
  const points = [point(1, 25), point(1, 75, 'gleich'), point(1, 125), point(1, 275)]
  const segments = buildSegments(points, ['abweichend'])
  expect(segments.map((segment) => [segment.von, segment.bis])).toEqual([
    [25, 25],
    [125, 125],
    [275, 275],
  ])
})

test('another way piece or other values start a new section', () => {
  const points = [point(1, 25), point(2, 25), point(2, 75, 'abweichend', 30, 70)]
  expect(buildSegments(points, ['abweichend'])).toHaveLength(3)
})

test('points are sorted by piece and distance', () => {
  const segments = buildSegments([point(1, 75), point(1, 25)], ['abweichend'])
  expect(segments).toHaveLength(1)
  expect(segments[0]).toMatchObject({ von: 25, bis: 75 })
})

test('median: middle value, mean of the two middle ones, null for none', () => {
  expect(median([])).toBeNull()
  expect(median([7])).toBe(7)
  expect(median([12, 3, 9])).toBe(9)
  expect(median([3, 12, 9, 4])).toBe(6.5)
})
