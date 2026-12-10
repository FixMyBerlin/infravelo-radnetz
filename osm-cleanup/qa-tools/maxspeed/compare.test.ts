import { expect, test } from 'bun:test'
import { comparePoint, type PointInput, type SenatLine } from './compare.ts'

const permanent = (wert_ves: number, gisid = 1): SenatLine => ({
  wert_ves,
  zeit_t: null,
  tag_t: null,
  dann_t: null,
  durch_t: null,
  gisid,
})

const base: PointInput = {
  elementNr: '123_456.01',
  maxspeed: 50,
  forward: null,
  backward: null,
  conditional: null,
  senatLines: [],
}

test('an edge without a Senate line means 50', () => {
  const same = comparePoint(base)
  expect(same.basisStatus).toBe('gleich')
  expect(same.senatQuelle).toBe('implizit_50')
  expect(same.senatMaxspeed).toBe(50)

  const differs = comparePoint({ ...base, maxspeed: 30 })
  expect(differs.basisStatus).toBe('abweichend')
  expect(differs.diffKmh).toBe(-20)
})

test('a Senate line orders its value', () => {
  const result = comparePoint({ ...base, maxspeed: 30, senatLines: [permanent(30), permanent(30)] })
  expect(result.basisStatus).toBe('gleich')
  expect(result.senatQuelle).toBe('angeordnet')
  expect(result.senatValues).toEqual([30])
  expect(result.senatGisid).toBe('1')
})

test('without a Detailnetz edge there is nothing to compare', () => {
  const result = comparePoint({ ...base, elementNr: null })
  expect(result.basisStatus).toBe('kein_detailnetz')
  expect(result.senatQuelle).toBeNull()
  expect(result.senatMaxspeed).toBeNull()
  expect(result.bedingungStatus).toBeNull()
})

test('a missing OSM value is its own status', () => {
  expect(comparePoint({ ...base, maxspeed: null }).basisStatus).toBe('osm_fehlt')
})

test('one matching Senate value is enough, the smallest one is reported', () => {
  const result = comparePoint({
    ...base,
    maxspeed: 50,
    senatLines: [permanent(30, 1), permanent(50, 2)],
  })
  expect(result.basisStatus).toBe('gleich')
  expect(result.senatMaxspeed).toBe(30)
  expect(result.senatValues).toEqual([30, 50])
  expect(result.senatGisid).toBe('1;2')
})

test('a directional OSM value counts as a match', () => {
  const result = comparePoint({ ...base, maxspeed: 50, forward: '30', senatLines: [permanent(30)] })
  expect(result.basisStatus).toBe('gleich')
})

test('walking speed of the Senate (5) equals walking speed in OSM (7)', () => {
  const result = comparePoint({ ...base, maxspeed: 7, senatLines: [permanent(5)] })
  expect(result.basisStatus).toBe('gleich')
})

test('timed Senate lines do not count as the permanent value', () => {
  const timed: SenatLine = { ...permanent(30), zeit_t: '22:00-6:00' }
  const result = comparePoint({ ...base, maxspeed: 50, senatLines: [timed] })
  expect(result.basisStatus).toBe('gleich')
  expect(result.senatQuelle).toBe('implizit_50')
  expect(result.senatBedingung).toBe('30 @ (22:00-06:00)')
  expect(result.bedingungStatus).toBe('nur_senat')
})

test('conditions of both sides are compared', () => {
  const timed: SenatLine = { ...permanent(30), zeit_t: '22:00-6:00' }
  const result = comparePoint({ ...base, conditional: '30 @ (22:00-06:00)', senatLines: [timed] })
  expect(result.osmBedingung).toBe('30 @ (22:00-06:00)')
  expect(result.bedingungStatus).toBe('gleich')
})
