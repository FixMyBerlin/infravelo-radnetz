import { expect, test } from 'bun:test'
import { estimate } from './estimate.ts'

const kinds = [
  { key: 'image', label: 'mit Bild', seconds: 30 },
  { key: 'none', label: 'ohne Bild', seconds: 120 },
]

test('sums seconds per kind and compares with 4 km/h', () => {
  const items = [
    { kind: 'image', m: 2000 },
    { kind: 'image', m: 1000 },
    { kind: 'none', m: 1000 },
  ]
  const result = estimate(
    items,
    kinds,
    (item) => item.kind,
    (item) => item.m,
  )
  expect(result.aufgaben).toBe(3)
  expect(result.km).toBe(4)
  expect(result.minuten_je_art['mit Bild']).toEqual({
    aufgaben: 2,
    sekunden_je_aufgabe: 30,
    minuten: 1,
  })
  expect(result.stunden_nach_aufgaben).toBe(0.1)
  expect(result.stunden_nach_km).toBe(1)
  expect(result.sekunden_je_aufgabe_mittel).toBe(60)
})

test('an unknown kind is an error', () => {
  expect(() =>
    estimate(
      [{}],
      kinds,
      () => 'x',
      () => 0,
    ),
  ).toThrow()
})
