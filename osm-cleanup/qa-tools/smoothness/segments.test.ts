import { expect, test } from 'bun:test'
import { cyclewayType } from './segments.ts'

test('type of a segment from fuehr and direction', () => {
  expect(cyclewayType('Radweg', 'Einrichtungsverkehr')).toBe('Hochbordradweg')
  expect(cyclewayType('Radweg (Z237)', 'Einrichtungsverkehr')).toBe('Hochbordradweg')
  expect(cyclewayType('Radweg', 'Zweirichtungsverkehr')).toBe('Zweirichtungsradweg')
  expect(cyclewayType('Radfahrstreifen', 'Zweirichtungsverkehr')).toBe('Zweirichtungsradweg')
  expect(cyclewayType('Geschützter Radfahrstreifen', 'Zweirichtungsverkehr')).toBe(
    'Zweirichtungsradweg',
  )
  expect(cyclewayType('Gemeinsamer Geh- und Radweg mit Z240', null)).toBe('Sonstige Wege')
  expect(cyclewayType('Gehweg mit Zusatzzeichen "Radverkehr frei"', null)).toBe('Sonstige Wege')
  expect(cyclewayType('Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)', null)).toBe(
    'Sonstige Wege',
  )
  // Lanes on the carriageway, mixed traffic and crossings are not in the list
  expect(cyclewayType('Radfahrstreifen', 'Einrichtungsverkehr')).toBeNull()
  expect(cyclewayType('Geschützter Radfahrstreifen', 'Einrichtungsverkehr')).toBeNull()
  expect(cyclewayType('Schutzstreifen', 'Einrichtungsverkehr')).toBeNull()
  expect(cyclewayType('Mischverkehr mit motorisiertem Verkehr', null)).toBeNull()
  expect(cyclewayType('Kreuzungsweg', null)).toBeNull()
  expect(cyclewayType('Kreuzungsweg (Konvertiert)', null)).toBeNull()
  expect(cyclewayType(null, null)).toBeNull()
})
