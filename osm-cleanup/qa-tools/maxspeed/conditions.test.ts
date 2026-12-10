import { expect, test } from 'bun:test'
import {
  conditionSpeeds,
  conditionStatus,
  isOsmCondition,
  normCondition,
  normDays,
  normTimes,
  senatCondition,
} from './conditions.ts'

test('normTimes removes blanks and pads single-digit hours', () => {
  expect(normTimes('7:00 - 17:00')).toBe('07:00-17:00')
  expect(normTimes('22:00-6:00')).toBe('22:00-06:00')
  expect(normTimes('07:00-17:00')).toBe('07:00-17:00')
})

const timed = { wert_ves: 30, zeit_t: '7:00-17:00', tag_t: null, dann_t: null }

test('senatCondition formats timed values in the OSM format', () => {
  expect(senatCondition(timed)).toBe('30 @ (07:00-17:00)')
  expect(senatCondition({ ...timed, tag_t: 'Montag bis Freitag' })).toBe('30 @ (Mo-Fr 07:00-17:00)')
})

test('senatCondition: other day texts and broken times are kept but are no OSM condition', () => {
  // "werktags" includes Saturday: it is not Mo-Fr
  const werktags = senatCondition({ ...timed, tag_t: 'werktags' })
  expect(werktags).not.toBeNull()
  expect(werktags).not.toContain('Mo-Fr')
  expect(isOsmCondition(werktags)).toBe(false)
  const broken = senatCondition({ ...timed, zeit_t: '-  - 06:00' })
  expect(broken).not.toBeNull()
  expect(isOsmCondition(broken)).toBe(false)
})

test('isOsmCondition: only HH:MM-HH:MM with an optional Mo-Fr, or wet', () => {
  expect(isOsmCondition('30 @ (Mo-Fr 07:00-17:00)')).toBe(true)
  expect(isOsmCondition('30 @ (22:00-06:00)')).toBe(true)
  expect(isOsmCondition('30 @ (22:00-24:00)')).toBe(true)
  expect(isOsmCondition('30 @ wet')).toBe(true)
  expect(isOsmCondition('30 @ (07:00-17:00); 50 @ wet')).toBe(true)
  expect(isOsmCondition('30 @ (Sa 07:00-17:00)')).toBe(false)
  expect(isOsmCondition('30 @ (7:00-17:00)')).toBe(false)
  expect(isOsmCondition('30 @ (25:00-26:00)')).toBe(false)
  expect(isOsmCondition('30 @ (07:75-17:00)')).toBe(false)
  expect(isOsmCondition('30 @ (07:00-17:00); 50 @ (--06:00)')).toBe(false)
  expect(isOsmCondition('')).toBe(false)
  expect(isOsmCondition(null)).toBe(false)
})

test('senatCondition formats "bei Nässe" and leaves permanent values alone', () => {
  const wet = { wert_ves: 30, zeit_t: null, tag_t: null, dann_t: 'bei Nässe' }
  expect(senatCondition(wet)).toBe('30 @ wet')
  expect(senatCondition({ ...wet, dann_t: null })).toBeNull()
})

test('normCondition brings OSM conditions to the same format', () => {
  expect(normCondition('30 @ (22:00-06:00)')).toBe('30 @ (22:00-06:00)')
  expect(normCondition('30 @ 7:00-17:00')).toBe('30 @ (07:00-17:00)')
  expect(normCondition('30 @ wet')).toBe('30 @ wet')
  expect(normCondition('  nonsense ')).toBe('nonsense')
  expect(normCondition(null)).toBeNull()
})

test('conditionStatus tells which side has a condition and how they differ', () => {
  expect(conditionStatus(null, null)).toBeNull()
  expect(conditionStatus(null, '30 @ (22:00-06:00)')).toBe('nur_senat')
  expect(conditionStatus('30 @ (22:00-06:00)', null)).toBe('nur_osm')
  expect(conditionStatus('30 @ (22:00-06:00)', '30 @ (22:00-06:00)')).toBe('gleich')
  expect(conditionStatus('30 @ (22:00-06:00)', '30 @ (20:00-06:00)')).toBe('zeit_abweichend')
  expect(conditionStatus('30 @ (22:00-06:00)', '40 @ (22:00-06:00)')).toBe('wert_abweichend')
})

test('conditionSpeeds lists all speeds of a condition text', () => {
  expect(conditionSpeeds('30 @ (Mo-Fr 07:00-17:00); 50 @ wet')).toEqual([30, 50])
  expect(conditionSpeeds(null)).toEqual([])
  expect(conditionSpeeds('nonsense')).toEqual([])
})

test('normCondition keeps the blank between days and times, like the Senate condition', () => {
  expect(normCondition('30 @ (Mo-Fr 06:00-18:00)')).toBe('30 @ (Mo-Fr 06:00-18:00)')
  expect(normCondition('30 @ (Mo-fr 6:00-18:00)')).toBe('30 @ (Mo-Fr 06:00-18:00)')
  expect(normCondition('30 @ (22:00-06:00)')).toBe('30 @ (22:00-06:00)')
  expect(normDays('Mo-Fr06:00-18:00')).toBe('Mo-Fr 06:00-18:00')
})
