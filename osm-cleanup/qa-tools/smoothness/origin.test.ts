import { expect, test } from 'bun:test'
import { originOf, smoothnessOrigin, surfaceOrigin, trafficLight } from './origin.ts'

test('originOf maps TILDA sources and marks empty and unknown values', () => {
  expect(originOf('tag', surfaceOrigin)).toBe('osm')
  expect(originOf('parent_highway_tag_transformed', surfaceOrigin)).toBe('von_strasse')
  expect(originOf('surface_to_smoothness', smoothnessOrigin)).toBe('abgeleitet')
  expect(originOf('parent_highway_surface_to_smoothness', smoothnessOrigin)).toBe(
    'von_strasse_abgeleitet',
  )
  expect(originOf(null, surfaceOrigin)).toBe('fehlt')
  expect(originOf('', surfaceOrigin)).toBe('fehlt')
  expect(originOf('something_new', surfaceOrigin)).toBe('unbekannt')
})

test('trafficLight: missing surface is red, derived smoothness yellow', () => {
  expect(trafficLight('fehlt', 'fehlt')).toBe('rot')
  expect(trafficLight('fehlt', 'osm')).toBe('rot')
  expect(trafficLight('osm', 'fehlt')).toBe('gelb')
  expect(trafficLight('osm', 'abgeleitet')).toBe('gelb')
  expect(trafficLight('von_strasse', 'von_strasse_abgeleitet')).toBe('gelb')
})

test('trafficLight: values from the street are blue, values on the way itself green', () => {
  expect(trafficLight('von_strasse', 'osm')).toBe('blau')
  expect(trafficLight('osm', 'von_strasse')).toBe('blau')
  expect(trafficLight('osm', 'osm')).toBe('gruen')
})
