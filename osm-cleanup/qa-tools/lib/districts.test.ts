import { expect, test } from 'bun:test'
import { openDb } from './db.ts'
import { districtNames, loadDistricts } from './districts.ts'

test('the districts and their delivery come from data/Berlin Bezirke.gpkg', async () => {
  const districts = await loadDistricts(await openDb())
  expect(districts).toHaveLength(12)
  expect(districtNames(districts)['08']).toBe('Neukölln')
  expect(new Set(districts.map((d) => d.abgabeNr))).toEqual(new Set([2, 3]))
})
