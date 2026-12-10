import { expect, test } from 'bun:test'
import { maidLink, monthsBefore } from './maid-link.ts'

test('link with tasks and view', () => {
  const link = maidLink('http://localhost:5176/', 'http://localhost:8787/a.geojson', {
    lens: 'bike-infrastructure',
    photoOverlay: ['mapillary', 'mapillary-signs'],
    photoType: 'flat',
    photosFrom: '2024-12-02',
    background: 'Berlin-2026',
    overlays: 'none',
    filters: ['buildings:readonly', 'points:hidden'],
  })
  const params = new URL(link).searchParams
  expect(params.get('tasks')).toBe('http://localhost:8787/a.geojson')
  expect(params.get('lens')).toBe('bike-infrastructure')
  expect(params.get('photo_overlay')).toBe('mapillary,mapillary-signs')
  expect(params.get('photo_type')).toBe('flat')
  expect(params.get('photo_dates')).toBe('2024-12-02_')
  expect(params.get('bg')).toBe('Berlin-2026')
  expect(params.get('overlays')).toBe('none')
  expect(params.get('filters')).toBe('buildings:readonly,points:hidden')
  expect(params.has('comment')).toBe(false)
})

test('months before a day', () => {
  expect(monthsBefore('2026-12-02', 24)).toBe('2024-12-02')
})
