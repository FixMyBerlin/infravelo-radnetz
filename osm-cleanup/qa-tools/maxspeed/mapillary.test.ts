import { expect, test } from 'bun:test'
import {
  needsDirection,
  signLabel,
  signSpeed,
  summarizeSigns,
  tilesFor,
  verdict,
  windowStart,
} from './mapillary.ts'

test('signSpeed gives the ordered speed, zones are 30 and living streets walking speed', () => {
  expect(signSpeed('regulatory--maximum-speed-limit-50--g1')).toBe(50)
  expect(signSpeed('regulatory--maximum-speed-limit-5--g1')).toBe(7)
  expect(signSpeed('regulatory--speed-limit-zone--g1')).toBe(30)
  expect(signSpeed('information--living-street--g1')).toBe(7)
  expect(signSpeed('regulatory--end-of-maximum-speed-limit-30--g1')).toBeNull()
  expect(signSpeed('regulatory--end-of-speed-limit-zone--g1')).toBeNull()
})

test('signLabel names signs for the check list', () => {
  expect(signLabel('regulatory--maximum-speed-limit-30--g1')).toBe('30')
  expect(signLabel('regulatory--speed-limit-zone--g1')).toBe('Zone 30')
  expect(signLabel('information--living-street--g1')).toBe('verkehrsberuhigt')
  expect(signLabel('regulatory--end-of-maximum-speed-limit-30--g1')).toBe('Ende 30')
  expect(signLabel('regulatory--end-of-speed-limit-zone--g1')).toBe('Ende Zone 30')
})

test('verdict says which value the signs back', () => {
  expect(verdict(30, 50, new Set())).toBe('keine_schilder')
  expect(verdict(30, 50, new Set([30]))).toBe('stuetzt_osm')
  expect(verdict(30, 50, new Set([50]))).toBe('stuetzt_senat')
  expect(verdict(30, 50, new Set([30, 50]))).toBe('beide_werte')
  expect(verdict(30, 50, new Set([60]))).toBe('anderer_wert')
  expect(verdict(null, 50, new Set([30]))).toBe('anderer_wert')
})

test('the direction matters for conflicting signs and on one-way roads', () => {
  expect(needsDirection('no', 'beide_werte')).toBe(true)
  expect(needsDirection('no', 'stuetzt_osm')).toBe(false)
  expect(needsDirection('yes', 'stuetzt_osm')).toBe(true)
  expect(needsDirection('yes', 'keine_schilder')).toBe(false)
})

test('summarizeSigns counts signs per section and lists the newest first', () => {
  const pairs = [
    { seg: 0, sign_id: 'a', schild: '30', tempo: 30, last_seen_at: '2025-01-01' },
    { seg: 0, sign_id: 'b', schild: '30', tempo: 30, last_seen_at: '2026-02-03T10:00:00+0000' },
    { seg: 0, sign_id: 'c', schild: 'Ende 30', tempo: null, last_seen_at: '2025-06-01' },
  ]
  const result = summarizeSigns(pairs).get(0)!
  expect(result.schilder).toBe('30 ×2; Ende 30 ×1')
  expect(result.ids).toBe('b;c;a')
  expect(result.zuletzt).toBe('2026-02-03')
  expect([...result.speeds]).toEqual([30])
  expect(summarizeSigns([]).size).toBe(0)
})

test('windowStart goes back 24 months of 30.44 days', () => {
  expect(windowStart(24, new Date('2026-11-14'))).toBe('2024-11-13')
})

test('tilesFor covers the bounds with tiles of 0.02 degrees once', () => {
  const tiles = tilesFor([
    { x0: 13.119, y0: 52.399, x1: 13.121, y1: 52.401 },
    { x0: 13.1195, y0: 52.3995, x1: 13.1205, y1: 52.4005 },
  ])
  expect(tiles).toHaveLength(4)
})
