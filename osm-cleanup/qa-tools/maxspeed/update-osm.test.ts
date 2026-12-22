import { expect, test } from 'bun:test'
import { parseOplWay, unescapeOpl, type OsmWay } from '../lib/opl.ts'
import { osmSpeed } from './osm-speed.ts'
import { parseReviews } from './reviews.ts'
import { cutPieces, isComparedHighway } from './update-osm.ts'

test('an OPL way with escaped tags and node locations; a node without location is left out', () => {
  expect(unescapeOpl('Landsberger%20%Allee%2c%')).toBe('Landsberger Allee,')
  const way = parseOplWay(
    'w5 v2 dV c1 t2026-12-01T00:00:00Z i0 u Thighway=primary,maxspeed:conditional=30%20%@%20%wet Nn1x13.4y52.5,n2xy,n3x13.5y52.6',
  )
  expect(way).toEqual({
    id: 5,
    tags: { highway: 'primary', 'maxspeed:conditional': '30 @ wet' },
    nodes: [1, 3],
    coordinates: [
      [13.4, 52.5],
      [13.5, 52.6],
    ],
  })
  expect(parseOplWay('n1 v1')).toBeNull()
})

test('the permanent speed like TILDA derived it', () => {
  const speed = (tags: Record<string, string>) => {
    const { maxspeed, maxspeed_source } = osmSpeed({ highway: 'residential', ...tags })
    return [maxspeed, maxspeed_source]
  }
  expect(speed({ maxspeed: '30', 'source:maxspeed': 'DE:urban' })).toEqual([30, 'maxspeed_tag'])
  expect(speed({ 'maxspeed:forward': '50', 'maxspeed:backward': '30' })).toEqual([
    50,
    'maxspeed:forward_tag',
  ])
  expect(speed({ maxspeed: 'walk' })).toEqual([7, 'maxspeed_tag'])
  expect(speed({ 'zone:maxspeed': 'DE:30' })).toEqual([30, 'zone'])
  expect(speed({ 'source:maxspeed': 'DE:urban' })).toEqual([50, 'urban_rural'])
  expect(speed({ highway: 'living_street' })).toEqual([7, 'inferred_from_highway'])
  expect(speed({})).toEqual([null, null])
  expect(speed({ maxspeed: 'none' })).toEqual([null, null])
})

test('a new way that uses the nodes of an older one is a piece of it', () => {
  const way = (id: number, nodes: number[]): OsmWay => ({ id, tags: {}, nodes, coordinates: [] })
  const pieces = cutPieces(
    [way(1, [10, 11, 12, 13])],
    [way(1, [10, 11]), way(2, [13, 12, 11]), way(3, [13, 20])],
  )
  expect([...pieces]).toEqual([[2, 1]])
})

test('streets that are compared', () => {
  expect(isComparedHighway('residential')).toBe(true)
  expect(isComparedHighway('construction')).toBe(false)
  expect(isComparedHighway('service')).toBe(false)
  expect(isComparedHighway(undefined)).toBe(false)
})

test('reviews: the note may hold a semicolon; unknown results and double ways stop the run', () => {
  const reviews = parseReviews('way_id;ergebnis;hinweis\n1;osm_stimmt;a\n2;nochmal;b; c\n')
  expect(reviews.get(2)).toEqual({ wayId: 2, ergebnis: 'nochmal', hinweis: 'b; c' })
  expect(() => parseReviews('h\n1;egal;x')).toThrow()
  expect(() => parseReviews('h\n1;nochmal;x\n1;nochmal;y')).toThrow()
})
