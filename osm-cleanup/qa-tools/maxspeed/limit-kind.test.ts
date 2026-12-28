import { expect, test } from 'bun:test'
import { limitConflict, limitForSpeed, limitTags, moveLimitKind } from './limit-kind.ts'

test('only ways with more than maxspeed', () => {
  expect(limitTags({ maxspeed: '30', name: 'A' })).toBeUndefined()
  expect(limitTags({ maxspeed: '30', 'zone:maxspeed': 'DE:30', name: 'A' })).toEqual({
    maxspeed: '30',
    'zone:maxspeed': 'DE:30',
  })
})

test('the kind of limit moves out of source:maxspeed', () => {
  expect(moveLimitKind({ maxspeed: '30', 'source:maxspeed': 'sign' })).toEqual({
    set: { 'maxspeed:type': 'sign' },
    remove: ['source:maxspeed'],
  })
  expect(moveLimitKind({ maxspeed: '30', 'source:maxspeed': 'DE:zone:30' })?.set).toEqual({
    'maxspeed:type': 'DE:zone30',
  })
  // It stands in both keys: it only goes
  const both = { maxspeed: '30', 'maxspeed:type': 'DE:zone30', 'source:maxspeed': 'DE:zone30' }
  expect(moveLimitKind({ ...both, 'zone:maxspeed': 'DE:30' })).toEqual({
    set: {},
    remove: ['source:maxspeed'],
  })
  // Free text is a source and stays
  expect(moveLimitKind({ maxspeed: '30', 'source:maxspeed': 'infra3D 2025-08' })).toBeNull()
})

test('tags that contradict each other are not moved', () => {
  for (const tags of [
    { maxspeed: '50', 'source:maxspeed': 'sign;DE:urban' },
    { maxspeed: '50', 'source:maxspeed': 'DE:zone' },
    { maxspeed: '30', 'source:maxspeed': 'DE:urban' },
    { maxspeed: '30', 'maxspeed:type': 'DE:zone30', 'source:maxspeed': 'DE:urban' },
  ]) {
    expect(limitConflict(tags)).toBe(true)
    expect(moveLimitKind(tags)).toBeNull()
  }
  const inZone = { maxspeed: '50', 'zone:maxspeed': 'DE:30' }
  expect(limitConflict({ ...inZone, 'maxspeed:type': 'DE:urban' })).toBe(true)
  // A sign inside a zone is the exception that zone:maxspeed is for
  expect(limitConflict({ ...inZone, 'maxspeed:type': 'sign' })).toBe(false)
})

test('a new speed: old kinds go, zone:maxspeed only stays for a sign inside the zone', () => {
  const zone = { maxspeed: '30', 'maxspeed:type': 'DE:zone30', 'zone:maxspeed': 'DE:30' }
  expect(limitForSpeed(zone, '50', 'DE:urban')).toEqual({
    set: { 'maxspeed:type': 'DE:urban' },
    remove: ['zone:maxspeed'],
    exception: false,
  })
  expect(limitForSpeed(zone, '50', 'sign')).toMatchObject({ remove: [], exception: true })
  expect(limitForSpeed(zone, '50', undefined)).toMatchObject({
    set: {},
    remove: ['maxspeed:type'],
    exception: true,
  })
  expect(limitForSpeed({ 'source:maxspeed': 'sign' }, '50', undefined)).toEqual({
    set: { 'maxspeed:type': 'sign' },
    remove: ['source:maxspeed'],
    exception: false,
  })
  expect(limitForSpeed({ 'source:maxspeed': 'survey' }, '50', undefined).remove).toEqual([])
})
