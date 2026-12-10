import { expect, test } from 'bun:test'
import {
  hashString,
  imageIdsFromColumn,
  isImageId,
  maidFile,
  maxTasks,
  monthYear,
  roundCoordinates,
} from './maid.ts'

test('image ids: digits only, at most 20, no repeats', () => {
  expect(isImageId('1012701943014476')).toBe(true)
  expect(isImageId('123456789012345678901')).toBe(false)
  expect(isImageId('abc')).toBe(false)
  expect(imageIdsFromColumn('1;2;x', null, '2; 3 ', '')).toEqual(['1', '2', '3'])
})

test('hash is stable', () => {
  expect(hashString('way/1')).toBe(hashString('way/1'))
  expect(hashString('way/1')).not.toBe(hashString('way/2'))
})

test('file header and limit', () => {
  const file = maidFile({ list_id: 'x', title: 't', description: 'd' }, [])
  expect(file.maid_tasks).toEqual({ version: 1, list_id: 'x', title: 't', description: 'd' })
  const tooMany = Array.from({ length: maxTasks + 1 }, () => ({}) as never)
  expect(() => maidFile({ list_id: 'x', title: 't', description: 'd' }, tooMany)).toThrow()
})

test('coordinates and dates', () => {
  expect(roundCoordinates([[13.123456789, 52.5]])).toEqual([[13.1234568, 52.5]])
  expect(monthYear('2025-05-24')).toBe('Mai 2025')
  expect(monthYear(Date.UTC(2026, 0, 2))).toBe('Januar 2026')
})
