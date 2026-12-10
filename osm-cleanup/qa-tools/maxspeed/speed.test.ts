import { expect, test } from 'bun:test'
import { leadingSpeed, normSpeed, osmAlternatives, roundHalfEven } from './speed.ts'

test('normSpeed rounds to whole km/h and merges walking speeds to 7', () => {
  expect(normSpeed(30)).toBe(30)
  expect(normSpeed(29.6)).toBe(30)
  expect(normSpeed('50')).toBe(50)
  for (const walk of [3, 5, 7]) expect(normSpeed(walk)).toBe(7)
  expect(normSpeed(10)).toBe(10)
})

test('normSpeed returns null for empty and non-numeric values', () => {
  expect(normSpeed(null)).toBeNull()
  expect(normSpeed(undefined)).toBeNull()
  expect(normSpeed('')).toBeNull()
  expect(normSpeed('walk')).toBeNull()
  expect(normSpeed(Number.NaN)).toBeNull()
})

test('roundHalfEven rounds halves to the even number like Python', () => {
  expect(roundHalfEven(2.5)).toBe(2)
  expect(roundHalfEven(3.5)).toBe(4)
  expect(roundHalfEven(7.4)).toBe(7)
})

test('leadingSpeed reads the number at the start of an OSM value', () => {
  expect(leadingSpeed('30')).toBe(30)
  expect(leadingSpeed(' 50 mph')).toBe(50)
  expect(leadingSpeed('walk')).toBeNull()
  expect(leadingSpeed(null)).toBeNull()
})

test('osmAlternatives collects maxspeed and the directional values', () => {
  const values = osmAlternatives({ maxspeed: 50, forward: '30', backward: 'walk' })
  expect([...values].toSorted((a, b) => a - b)).toEqual([30, 50])
  expect(osmAlternatives({ maxspeed: null, forward: null, backward: null }).size).toBe(0)
})
