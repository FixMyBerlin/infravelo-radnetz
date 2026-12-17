import { expect, test } from 'bun:test'
import {
  buildOptions,
  compareRanked,
  describeTask,
  isDivided,
  listHeader,
  parseSuggestions,
  parseTildaId,
  pickTildaRow,
  smoothnessKey,
  surfaceInfo,
  taskIdOf,
  titleOf,
  type Ranked,
} from './tasks.ts'

test('TILDA ids: way of its own or side of a road', () => {
  expect(parseTildaId('way/123')).toEqual({ osmId: 123, prefix: null, side: null })
  expect(parseTildaId('way/123/cycleway/left')).toEqual({
    osmId: 123,
    prefix: 'cycleway',
    side: 'left',
  })
  expect(parseTildaId('way/9/sidewalk/right')).toEqual({
    osmId: 9,
    prefix: 'sidewalk',
    side: 'right',
  })
  expect(parseTildaId('node/1')).toBeNull()
  expect(parseTildaId('way/1/cycleway/both')).toBeNull()
})

test('task id: one per way and side', () => {
  expect(taskIdOf(parseTildaId('way/123')!)).toBe('way-123')
  expect(taskIdOf(parseTildaId('way/123/cycleway/left')!)).toBe('way-123-cycleway-left')
})

test('options: a way of its own gets `smoothness`, without a :mapillary tag', () => {
  const options = buildOptions(parseTildaId('way/1')!, false)
  expect(options.map((option) => option.id)).toEqual(['good', 'intermediate', 'bad', 'very_bad'])
  // No check_date: Maid has no placeholder for the day of the answer
  expect(options[2]!.set).toEqual({ smoothness: 'bad' })
})

test('options: a way with cycleway and footway side by side gets `cycleway:smoothness`', () => {
  // way/1014084321, Kynaststraße
  expect(isDivided({ segregated: 'yes', 'cycleway:surface': 'asphalt' })).toBe(true)
  expect(isDivided({ segregated: 'yes', surface: 'paving_stones' })).toBe(true)
  expect(isDivided({ segregated: 'no', 'cycleway:surface': 'asphalt' })).toBe(true)
  expect(isDivided({ segregated: 'no', surface: 'asphalt' })).toBe(false)
  expect(isDivided(undefined)).toBe(false)
  const options = buildOptions(parseTildaId('way/1')!, true)
  expect(options[0]!.set).toEqual({ 'cycleway:smoothness': 'good' })
})

test('options: a cycleway beside the road writes the side key on the road', () => {
  expect(smoothnessKey(parseTildaId('way/1/cycleway/right')!, false)).toBe(
    'cycleway:right:smoothness',
  )
  const options = buildOptions(parseTildaId('way/1/cycleway/left')!, false)
  expect(options[0]!.set).toEqual({ 'cycleway:left:smoothness': 'good' })
})

test('surface groups', () => {
  expect(surfaceInfo('paving_stones')).toEqual({ label: 'Pflaster', group: 'prone' })
  expect(surfaceInfo('concrete:plates')).toEqual({ label: 'Beton', group: 'prone' })
  expect(surfaceInfo('cobblestone').label).toBe('Kopfstein')
  expect(surfaceInfo('gravel').group).toBe('prone')
  expect(surfaceInfo('asphalt').group).toBe('asphalt')
  expect(surfaceInfo(null).group).toBe('unknown')
  expect(surfaceInfo('paving_stones:lanes').label).toBe('Pflaster')
  expect(surfaceInfo('wood').group).toBe('prone')
})

test('order: group, then images, then SurfaceAI confidence', () => {
  const base: Ranked = {
    group: 'prone',
    hasImages: true,
    suggestion: null,
    surface: 'paving_stones',
    tildaId: 'way/1',
  }
  const list: Ranked[] = [
    { ...base, group: 'asphalt', surface: 'asphalt', tildaId: 'way/2' },
    { ...base, hasImages: false, tildaId: 'way/3' },
    { ...base, group: 'unknown', surface: null, tildaId: 'way/4' },
    { ...base, suggestion: { value: 'bad', confidence: 0.9 }, tildaId: 'way/5' },
    { ...base, tildaId: 'way/1' },
    { ...base, suggestion: { value: 'bad', confidence: 0.4 }, tildaId: 'way/6' },
  ]
  expect(list.toSorted(compareRanked).map((item) => item.tildaId)).toEqual([
    'way/5',
    'way/6',
    'way/1',
    'way/3',
    'way/4',
    'way/2',
  ])
})

test('SurfaceAI file: way id, value, confidence', () => {
  const map = parseSuggestions(
    'way_id,value,confidence\nway/1,bad,0.8\n2,good,0.5\nway/3/cycleway/left,very_bad,0.9\nway/4,excellent,0.9\n',
  )
  expect([...map.keys()]).toEqual(['way/1', 'way/2', 'way/3/cycleway/left'])
  expect(map.get('way/1')).toEqual({ value: 'bad', confidence: 0.8 })
  expect(parseSuggestions('foo,bar\n1,2').size).toBe(0)
})

test('TILDA row: the table the segment was matched from', () => {
  const rows = [{ tilda_table: 'roads' }, { tilda_table: 'bikelanes' }]
  expect(pickTildaRow(rows, 'bikelanes')).toBe(rows[1])
  expect(pickTildaRow(rows, 'streets')).toBe(rows[0])
  expect(pickTildaRow(rows, 'paths')).toBe(rows[0])
  expect(pickTildaRow([], 'paths')).toBeUndefined()
})

test('title and description', () => {
  expect(titleOf('Hochbordradweg', 'paving_stones', 'Karl-Marx-Allee')).toBe(
    'Oberfläche bewerten: Pflaster, Hochbordradweg, Karl-Marx-Allee',
  )
  expect(titleOf('Sonstige Wege', null, null)).toBe(
    'Oberfläche bewerten: Oberfläche unbekannt, Sonstige Wege',
  )
  const text = describeTask({
    id: parseTildaId('way/7/cycleway/left')!,
    divided: false,
    surfaceKey: 'surface',
    type: 'Hochbordradweg',
    surface: 'paving_stones',
    smoothness: 'intermediate',
    smoothnessSource: 'parent_highway_surface_to_smoothness',
    imageCount: 0,
    suggestion: { value: 'bad', confidence: 0.82 },
  })
  expect(text).toContain('im Radvorrangnetz')
  expect(text).toContain('aus der Oberfläche geschätzt')
  expect(text).toContain('surface=paving_stones')
  expect(text).toContain('smoothness=intermediate')
  expect(text).toContain('von der zugehörigen Straße übernommen')
  expect(text).toContain('way/7')
  expect(text).toContain('`cycleway:left:smoothness`')
  expect(text).toContain('SurfaceAI schlägt vor:** `bad` (Sicherheit 82 %)')
  expect(text).toContain('https://osm-editor-kit.github.io/osm-surface-smoothness-tagging/')
  expect(text).toContain('infra3D')
})

test('description: a cycleway beside a road names the side also by compass', () => {
  const text = describeTask({
    id: parseTildaId('way/7/cycleway/left')!,
    divided: false,
    surfaceKey: 'surface',
    type: 'Hochbordradweg',
    surface: 'asphalt',
    smoothness: null,
    smoothnessSource: null,
    imageCount: 3,
    suggestion: null,
    compass: 'Nordseite',
  })
  expect(text).toContain('auf der **Nordseite** der Straße')
  expect(text).toContain('linken Seite')
  expect(text).toContain('in Richtung des OSM-Wegs gesehen links')
  expect(text).toContain('Die Bilder sind auf dieser Seite der Straße aufgenommen (Nordseite)')
  // No compass for a loop: the text still names the side of the OSM way
  const loop = describeTask({
    id: parseTildaId('way/7/cycleway/right')!,
    divided: false,
    surfaceKey: 'surface',
    type: 'Hochbordradweg',
    surface: null,
    smoothness: null,
    smoothnessSource: null,
    imageCount: 0,
    suggestion: null,
    compass: null,
  })
  expect(loop).toContain('rechten Seite')
  expect(loop).not.toContain('Nordseite')
})

test('description: on a divided way only the cycleway is rated', () => {
  const text = describeTask({
    id: parseTildaId('way/7')!,
    divided: true,
    surfaceKey: 'cycleway:surface',
    type: 'Hochbordradweg',
    surface: 'asphalt',
    smoothness: null,
    smoothnessSource: null,
    imageCount: 3,
    suggestion: null,
  })
  expect(text).toContain('`cycleway:surface=asphalt`')
  expect(text).toContain('Bewerte nur den Radweg')
  expect(text).toContain('`cycleway:smoothness`')
})

test('list header: one list id and title per package', () => {
  const header = listHeader(2, 3, 'Mitte, Pankow')
  expect(header.list_id).toBe('rvn-smoothness-2026-12-2')
  expect(header.title).toBe('Oberfläche bewerten im Radnetz, Paket 2 von 3')
  expect(header.description).toContain('Bezirke: Mitte, Pankow.')
  expect(header.description).toContain('`smoothness`')
})
