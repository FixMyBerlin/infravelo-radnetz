import { expect, test } from 'bun:test'
import { combinations, cutRing, districtRing, packageCount, startWith } from './packages.ts'

test('the ring holds every district once', () => {
  expect(new Set(districtRing).size).toBe(12)
})

test('combinations', () => {
  expect([...combinations(4, 2)]).toEqual([
    [0, 1],
    [0, 2],
    [0, 3],
    [1, 2],
    [1, 3],
    [2, 3],
  ])
  expect([...combinations(3, 0)]).toEqual([[]])
})

test('package count: about 12 hours each', () => {
  expect(packageCount(5)).toBe(1)
  expect(packageCount(20)).toBe(2)
  expect(packageCount(31)).toBe(3)
})

test('cut the ring into runs of neighbouring districts with balanced hours', () => {
  const hours = new Map(districtRing.map((d) => [d, 1]))
  hours.set('01', 6)
  const packages = cutRing(hours, 2)
  expect(packages.map((p) => p.hours).toSorted((a, b) => a - b)).toEqual([8, 9])
  // Every district once, and each package is a run of the ring
  expect(packages.flatMap((p) => p.districts).toSorted()).toEqual(districtRing.toSorted())
  const ring = [...districtRing, ...districtRing].join(',')
  for (const p of packages) expect(ring).toContain(p.districts.join(','))
})

test('one package holds the whole ring', () => {
  const packages = cutRing(new Map([['01', 3]]), 1)
  expect(packages).toEqual([{ districts: districtRing, hours: 3 }])
})

test('the numbering starts with the package of a district', () => {
  const packages = [['01'], ['02', '09'], ['03']].map((districts) => ({ districts, hours: 1 }))
  expect(startWith(packages, '09').map((p) => p.districts[0])).toEqual(['02', '03', '01'])
  expect(startWith(packages, '01')).toEqual(packages)
})
