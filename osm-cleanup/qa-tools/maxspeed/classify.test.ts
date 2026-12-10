import { expect, test } from 'bun:test'
import { agreesInOneDirectionOnly, classifyDeviation, timeLimitedReason } from './classify.ts'
import { comparePoint, type PointInput, type SenatLine } from './compare.ts'

const line = (wert_ves: number, extra: Partial<SenatLine> = {}): SenatLine => ({
  wert_ves,
  zeit_t: null,
  tag_t: null,
  dann_t: null,
  durch_t: null,
  gisid: 1,
  ...extra,
})

const base: PointInput = {
  elementNr: '1_2.01',
  maxspeed: 50,
  forward: null,
  backward: null,
  conditional: null,
  senatLines: [],
}

const classify = (input: PointInput) => classifyDeviation(input, comparePoint(input))

test('agreesInOneDirectionOnly needs a shared value and a directional side', () => {
  expect(agreesInOneDirectionOnly([30], [30])).toBe(false)
  expect(agreesInOneDirectionOnly([50], [30])).toBe(false)
  expect(agreesInOneDirectionOnly([50], [30, 50])).toBe(true)
  expect(agreesInOneDirectionOnly([30, 50], [30])).toBe(true)
  expect(agreesInOneDirectionOnly([30, 50], [30, 50])).toBe(false)
})

test('Senate with a value per direction, OSM with one value: richtungsbezogen', () => {
  const result = classify({
    ...base,
    maxspeed: 50,
    senatLines: [line(30, { gisid: 1 }), line(50, { gisid: 2 })],
  })
  expect(result.status).toBe('richtungsbezogen')
})

test('OSM forward and backward differ, Senate has one value: richtungsbezogen', () => {
  const result = classify({ ...base, maxspeed: 50, forward: '50', backward: '30' })
  expect(result.status).toBe('richtungsbezogen')
})

test('a plain match and a plain deviation stay as they are', () => {
  expect(classify(base).status).toBe('gleich')
  expect(classify({ ...base, maxspeed: 30 }).status).toBe('abweichend')
  expect(classify({ ...base, maxspeed: 30 }).erfassung).toBeNull()
})

test('OSM states permanently what the Senate orders only for certain times: zeitlich_begrenzt', () => {
  const timed = line(30, { zeit_t: '22:00-6:00' })
  const result = classify({ ...base, maxspeed: 30, senatLines: [timed] })
  expect(result.status).toBe('zeitlich_begrenzt')
  expect(result.erfassung).toContain('Dauerwert')
})

test('OSM states only for certain times what the Senate orders permanently: zeitlich_begrenzt', () => {
  const result = classify({
    ...base,
    maxspeed: 50,
    conditional: '30 @ (Mo-Fr 07:00-17:00)',
    senatLines: [line(30)],
  })
  expect(result.status).toBe('zeitlich_begrenzt')
  expect(result.erfassung).toContain('nur zeitlich')
})

test('a timed value with another speed does not explain the deviation', () => {
  const timed = line(30, { zeit_t: '22:00-6:00' })
  expect(classify({ ...base, maxspeed: 60, senatLines: [timed] }).status).toBe('abweichend')
})

test('timeLimitedReason is empty without a matching condition', () => {
  expect(timeLimitedReason([30], null, [50], null)).toBeNull()
})

test('a missing OSM value or Detailnetz edge is not classified', () => {
  expect(classify({ ...base, maxspeed: null }).status).toBe('osm_fehlt')
  expect(classify({ ...base, elementNr: null }).status).toBe('kein_detailnetz')
})
