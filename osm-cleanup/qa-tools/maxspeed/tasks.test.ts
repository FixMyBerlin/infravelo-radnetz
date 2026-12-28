import { expect, test } from 'bun:test'
import { districtRing } from '../lib/packages.ts'
import {
  backingOf,
  buildOptions,
  collectImages,
  assertPublic,
  conditionOnlyWay,
  conditionText,
  describeTask,
  evidenceText,
  listHeader,
  packageDistricts,
  packageOf,
  publishedPackages,
  returnedWays,
  reviewedTask,
  wayDistricts,
  estimateKindOf,
  mergeSections,
  mergeSigns,
  mixedTrafficWays,
  timedOptions,
  wayCondition,
  osmValueKind,
  osmValueText,
  pickSignFeatures,
  sectionFromProps,
  titleOf,
  type Section,
  type Way,
  type WayImages,
} from './tasks.ts'

function section(overrides: Partial<Section>): Section {
  return {
    osmId: 1,
    name: 'Karl-Marx-Allee',
    osmSpeed: 30,
    senatSpeed: 50,
    senatOrdered: true,
    senatReason: null,
    senatCondition: null,
    mainRoad: true,
    osmSource: 'maxspeed_tag',
    medianDistanceM: 2,
    verdict: 'keine_schilder',
    signs: null,
    featureIds: [],
    lastSeen: null,
    lengthM: 50,
    ...overrides,
  }
}

test('sections of one way: the value pair with the most length counts', () => {
  const way = mergeSections([
    section({ osmSpeed: 30, senatSpeed: 50, lengthM: 40 }),
    section({ osmSpeed: 50, senatSpeed: 30, lengthM: 100 }),
    section({ osmSpeed: 30, senatSpeed: 50, lengthM: 40 }),
  ])
  // 80 m of 30/50 against 100 m of 50/30
  expect(way.osmSpeed).toBe(50)
  expect(way.senatSpeed).toBe(30)
  expect(way.lengthM).toBe(100)
  expect(way.otherPairs).toEqual([{ osmSpeed: 30, senatSpeed: 50, lengthM: 80 }])
})

test('sections of one way: verdict by length, signs and sign features merged', () => {
  const way = mergeSections([
    section({ verdict: 'keine_schilder', lengthM: 30 }),
    section({
      verdict: 'stuetzt_senat',
      lengthM: 60,
      signs: '50 ×1',
      featureIds: ['a'],
      lastSeen: '2025-01-01',
    }),
    section({
      verdict: 'stuetzt_senat',
      lengthM: 10,
      signs: '50 ×2; 30 ×1',
      featureIds: ['b', 'a'],
      lastSeen: '2026-01-01',
    }),
  ])
  expect(way.verdict).toBe('stuetzt_senat')
  expect(way.signs).toBe('50 ×3; 30 ×1')
  expect(way.featureIds).toEqual(['b', 'a'])
  expect(way.otherPairs).toEqual([])
  expect(mergeSigns([null, null])).toBeNull()
})

test('section from QA row: only Radvorrangnetz, carriageway, deviation or missing value', () => {
  const row = {
    netz_radverkehrsnetz: 'Radvorrangnetz',
    art: 'fahrbahn',
    status: 'abweichend',
    osm_id: 12,
    osm_maxspeed: 30,
    senat_maxspeed: 50,
    senat_quelle: 'implizit_50',
    netz_hauptverkehrsstrasse: 'ja',
    mapillary_urteil: 'stuetzt_osm',
    mapillary_ids: '1;2',
    mapillary_zuletzt: '2025-05-24',
    laenge_m: 42,
    name: 'Barnetstraße',
    senat_bedingung: '',
    osm_quelle: 'maxspeed:forward_tag',
    abstand_median_m: 12.5,
  }
  expect(sectionFromProps(row)).toMatchObject({
    osmId: 12,
    osmSpeed: 30,
    senatSpeed: 50,
    senatOrdered: false,
    mainRoad: true,
    verdict: 'stuetzt_osm',
    featureIds: ['1', '2'],
    senatCondition: null,
    osmSource: 'maxspeed:forward_tag',
    medianDistanceM: 12.5,
  })
  expect(sectionFromProps({ ...row, netz_radverkehrsnetz: 'Radergänzungsnetz' })).toBeNull()
  // Bicycle roads always have 30: not in the list
  expect(sectionFromProps({ ...row, art: 'fahrradstrasse' })).toBeNull()
  expect(sectionFromProps({ ...row, art: 'radweg' })).toBeNull()
  expect(sectionFromProps({ ...row, status: 'gleich' })).toBeNull()
  expect(sectionFromProps({ ...row, status: 'osm_fehlt', osm_maxspeed: null })?.osmSpeed).toBeNull()
})

test('sign features: one for each value first, then the newest', () => {
  const features = [
    { id: 'new', tempo: 30, lastSeen: '2026-03-01' },
    { id: 'mid', tempo: 30, lastSeen: '2025-03-01' },
    { id: 'senat', tempo: 50, lastSeen: '2024-03-01' },
    { id: 'other', tempo: 60, lastSeen: '2023-03-01' },
  ]
  expect(pickSignFeatures(features, { osm: 30, senat: 50 }, 3).map((f) => f.id)).toEqual([
    'senat',
    'new',
    'mid',
  ])
})

test('images: sign images newest first, then the TILDA images, at most 20, no repeats', () => {
  const picked = [
    { id: 'f30', tempo: 30, lastSeen: '2026-01-01' },
    { id: 'f50', tempo: 50, lastSeen: '2025-01-01' },
  ]
  const images = new Map([
    [
      'f30',
      [
        { id: 'a', captured_at: 100 },
        { id: 'b', captured_at: 300 },
      ],
    ],
    [
      'f50',
      [
        { id: 'c', captured_at: 200 },
        { id: 'a', captured_at: 100 },
      ],
    ],
  ])
  const result = collectImages(picked, images, ['x', 'a', 'y'])
  expect(result.ids).toEqual(['b', 'c', 'a', 'x', 'y'])
  expect(result.bySpeed.get(30)).toBe('b')
  expect(result.bySpeed.get(50)).toBe('c')
  expect(result.newestSign).toBe(300)

  const many = Array.from({ length: 30 }, (_, index) => String(1000 + index))
  expect(collectImages([], new Map(), many).ids).toHaveLength(20)
})

test('images: an image of an ordinary sign comes before one of a Zone 30 sign for the same speed', () => {
  const picked = [
    { id: 'zone', tempo: 30, lastSeen: '2026-03-01', zone: true },
    { id: 'plain', tempo: 30, lastSeen: '2025-01-01' },
    { id: 'zone-only', tempo: 20, lastSeen: '2025-01-01', zone: true },
  ]
  const images = new Map([
    ['zone', [{ id: 'z1', captured_at: 900 }]],
    ['plain', [{ id: 'p1', captured_at: 100 }]],
    ['zone-only', [{ id: 'z2', captured_at: 200 }]],
  ])
  const result = collectImages(picked, images, [])
  expect(result.bySpeed.get(30)).toBe('p1')
  expect(result.bySpeed.get(20)).toBe('z2')
  expect([...(result.zoneSpeeds ?? [])]).toEqual([20])
})

test('images: nearby images fill after the sign images and before the TILDA images', () => {
  const picked = [{ id: 'f30', tempo: 30, lastSeen: '2026-01-01' }]
  const images = new Map([['f30', [{ id: 'sign', captured_at: 100 }]]])
  const result = collectImages(picked, images, ['t1', 'n1'], { nearby: ['n1', 'n2', 'sign'] })
  expect(result.ids).toEqual(['sign', 'n1', 'n2', 't1'])
  expect(result.signImageCount).toBe(1)
  // Nearby images never push out sign images
  const many = Array.from({ length: 30 }, (_, index) => `n${index}`)
  const full = collectImages(picked, images, [], { nearby: many })
  expect(full.ids).toHaveLength(20)
  expect(full.ids[0]).toBe('sign')
})

const way: Way = {
  osmId: 1,
  name: 'Karl-Marx-Allee',
  osmSpeed: 30,
  senatSpeed: 50,
  senatOrdered: true,
  senatReason: 'Verkehrssicherheit',
  senatCondition: null,
  mainRoad: true,
  osmSource: 'maxspeed_tag',
  medianDistanceM: 2,
  verdict: 'stuetzt_senat',
  signs: '50 ×1',
  featureIds: [],
  lengthM: 100,
  otherPairs: [],
}
const images: WayImages = {
  ids: ['111', '222'],
  bySpeed: new Map([[50, '222']]),
  zoneSpeeds: new Set(),
  newestSign: Date.UTC(2025, 4, 24),
  signImageCount: 1,
}
const noSigns: WayImages = {
  ids: ['111'],
  bySpeed: new Map(),
  zoneSpeeds: new Set(),
  newestSign: null,
  signImageCount: 0,
}

test('options: tags of a value that a sign image backs', () => {
  const options = buildOptions(way, images)
  expect(options.map((option) => option.id)).toEqual(['senat-stimmt'])
  expect(options[0]!.set).toEqual({
    maxspeed: '50',
    'maxspeed:type': 'sign',
  })
  // No check_date anywhere: Maid has no placeholder for the day of the answer
  expect(JSON.stringify(options)).not.toContain('check_date')
})

test('options: no option writes an image id, and there is no OSM stimmt', () => {
  const both = buildOptions(way, {
    ...images,
    bySpeed: new Map([
      [50, '222'],
      [30, '111'],
    ]),
  })
  expect(both.map((option) => option.id)).toEqual(['senat-stimmt'])
  expect(JSON.stringify(both)).not.toContain(':mapillary"')
  expect(both[0]!.description).toContain('übernimm in der App das Bild')
})

test('options: without a sign image no sign tags, no image, and the text says to check the sign', () => {
  const options = buildOptions(way, noSigns)
  expect(options.map((option) => option.id)).toEqual(['senat-stimmt'])
  expect(options[0]!.set).toEqual({ maxspeed: '50' })
  expect(options[0]!.description).toContain('infra3D')
  expect(options[0]!.description).not.toContain('Beleg')
  // Signs for other values only: the same
  const other = buildOptions(way, { ...images, bySpeed: new Map([[60, '999']]) })
  expect(other[0]!.set).toEqual({ maxspeed: '50' })
})

test('options: maxspeed:type by what backs the value', () => {
  // Implicit 50: the Senate ordered nothing
  const implicit = { ...way, senatOrdered: false, senatReason: null }
  expect(buildOptions(implicit, noSigns)[0]!.set).toEqual({
    maxspeed: '50',
    'maxspeed:type': 'DE:urban',
  })
  // A 50 sign beats the default
  expect(backingOf(implicit, images, 50)).toEqual({ kind: 'sign', image: '222' })
  // Ordered 50 without a sign: nothing
  expect(backingOf(way, noSigns, 50)).toEqual({ kind: 'none' })
  // A value that only a Zone 30 sign backs
  const zone = { ...way, senatSpeed: 30, osmSpeed: 50 }
  const zoneImages = { ...images, bySpeed: new Map([[30, '333']]), zoneSpeeds: new Set([30]) }
  expect(buildOptions(zone, zoneImages)[0]!.set).toEqual({
    maxspeed: '30',
    'maxspeed:type': 'DE:zone30',
  })
})

test('options: no timed value when OSM and the Senate agree on it, walking speed as walk', () => {
  const agreed = {
    osm: '30 @ (Mo-Fr 07:00-17:00)',
    senat: '30 @ (Mo-Fr 07:00-17:00)',
    status: null,
  }
  const timedWay = { ...way, senatCondition: agreed.senat, condition: agreed }
  expect(buildOptions(timedWay, images).map((option) => option.id)).toEqual(['senat-stimmt'])
  expect(describeTask(timedWay, images, 100)).not.toContain('Zeitlicher Wert')
  const walk = buildOptions({ ...way, senatSpeed: 7, osmSpeed: null, osmSource: null }, noSigns)
  expect(walk.map((option) => option.id)).toEqual(['senat-stimmt'])
  expect(walk[0]!.set).toEqual({ maxspeed: 'walk' })
})

test('options: a way with only a directional value gets the directional tag', () => {
  const forward = { ...way, osmSource: 'maxspeed:forward_tag', osmForward: '30', osmBackward: '50' }
  expect(osmValueKind(forward)).toBe('forward')
  const options = buildOptions(forward, images)
  expect(options[0]!.set).toEqual({
    'maxspeed:forward': '50',
  })
  expect(options[0]!.set).not.toHaveProperty('maxspeed')
  const backward = { ...way, osmSource: 'maxspeed:backward_tag' }
  expect(buildOptions(backward, noSigns)[0]!.set).toEqual({ 'maxspeed:backward': '50' })
})

test('options: a living street has no option that sets maxspeed', () => {
  const living = { ...way, osmSpeed: 7, osmSource: 'inferred_from_highway' }
  expect(osmValueKind(living)).toBe('living_street')
  expect(buildOptions(living, images)).toEqual([])
  const text = describeTask(living, images, 100)
  expect(text).toContain('highway=living_street')
  expect(text).toContain('`highway` von Hand')
  expect(text).not.toContain('wähle „Senat stimmt“')
})

test('text says where the OSM value comes from', () => {
  expect(osmValueText(way)).toBe('In OSM steht `maxspeed=30`.')
  expect(osmValueText({ ...way, osmSpeed: null, osmSource: null })).toBe(
    'In OSM fehlt `maxspeed` an diesem Weg.',
  )
  expect(osmValueText({ ...way, osmSource: 'zone' })).toContain('Zonen-Angabe')
  expect(osmValueText({ ...way, osmSource: 'zone' })).not.toContain('`maxspeed=30`')
  expect(osmValueText({ ...way, osmSpeed: 7, osmSource: 'inferred_from_highway' })).toContain(
    'highway=living_street',
  )
  const directional = osmValueText({
    ...way,
    osmSource: 'maxspeed:forward_tag',
    osmForward: '30',
    osmBackward: '20',
  })
  expect(directional).toContain('`maxspeed:forward=30` und `maxspeed:backward=20`')
  expect(directional).not.toContain('`maxspeed=30`')
})

test('title and description', () => {
  expect(titleOf(way)).toBe('Tempo prüfen: OSM 30, Senat 50, Karl-Marx-Allee')
  expect(titleOf({ ...way, name: null })).toBe('Tempo prüfen: OSM 30, Senat 50')
  expect(titleOf({ ...way, osmSpeed: null })).toBe('Tempo fehlt in OSM: Senat 50, Karl-Marx-Allee')
  const text = describeTask(way, images, 100)
  expect(text).not.toContain('Bewertung')
  expect(text).not.toContain('Punkte')
  expect(text).toContain('Das passt zum Senatswert')
  expect(text).toContain('Mai 2025')
  expect(text).not.toContain('<')
})

test('description: no "third value" without an OSM value, and the pair length is not "the longest section"', () => {
  const missing = describeTask(
    { ...way, osmSpeed: null, osmSource: null, verdict: 'anderer_wert' },
    images,
    100,
  )
  expect(missing).not.toContain('dritten Wert')
  expect(missing).toContain('anderen Wert als dem des Senats')
  expect(describeTask({ ...way, verdict: 'anderer_wert' }, images, 100)).toContain('dritten Wert')
  const merged = describeTask(
    { ...way, otherPairs: [{ osmSpeed: 50, senatSpeed: 30, lengthM: 20 }] },
    images,
    240.4,
  )
  expect(merged).not.toContain('längste Abschnitt')
  expect(merged).toContain('Wertepaar')
  expect(merged).toContain('zusammen 240 m')
})

test('ways in mixed traffic: from tilda_id and tilda_ids of Datensatz B, other types left out', () => {
  const ids = mixedTrafficWays([
    {
      fuehr: 'Mischverkehr mit motorisiertem Verkehr',
      tilda_id: 'way/1',
      tilda_ids: 'way/1;way/2',
    },
    {
      fuehr: 'Mischverkehr mit motorisiertem Verkehr',
      tilda_id: null,
      tilda_ids: 'way/3/cycleway/left',
    },
    { fuehr: 'Fahrradstraße /-zone (Z 244)', tilda_id: 'way/4', tilda_ids: null },
    { fuehr: 'Schutzstreifen', tilda_id: 'way/5', tilda_ids: null },
    { fuehr: null, tilda_id: 'way/6', tilda_ids: null },
  ])
  expect([...ids].toSorted((a, b) => a - b)).toEqual([1, 2, 3])
})

test('timed values of a way: the pair most points have, only mismatches count', () => {
  const both = { osm: '30 @ (Mo-Fr 07:00-17:00)', senat: '30 @ (Mo-Fr 06:00-18:00)' }
  expect(
    wayCondition([
      { ...both, status: 'zeit_abweichend' },
      { ...both, status: 'zeit_abweichend' },
      { osm: null, senat: null, status: null },
    ]),
  ).toEqual({ ...both, status: 'zeit_abweichend' })
  expect(wayCondition([{ osm: 'x', senat: 'x', status: 'gleich' }]).status).toBeNull()
  expect(wayCondition([]).status).toBeNull()
})

test('options for timed values: Senate value where OSM can say it, remove where only OSM has one', () => {
  const senat = timedOptions({ osm: null, senat: '30 @ (Mo-Fr 06:00-18:00)', status: 'nur_senat' })
  expect(senat.map((option) => option.id)).toEqual(['zeitlich-senat'])
  expect(senat[0]!.set).toEqual({ 'maxspeed:conditional': '30 @ (Mo-Fr 06:00-18:00)' })
  const osm = timedOptions({ osm: '30 @ (22:00-06:00)', senat: null, status: 'nur_osm' })
  expect(osm.map((option) => option.id)).toEqual(['zeitlich-entfernen'])
  expect(osm[0]!.remove).toEqual(['maxspeed:conditional'])
  // A Senate value without an exact OSM form gets no option
  expect(timedOptions({ osm: null, senat: '30 @ (Schulzeiten)', status: 'nur_senat' })).toEqual([])
  expect(timedOptions({ osm: null, senat: null, status: null })).toEqual([])
})

test('a way that differs only in timed values: own title, no speed options, no sign verdict', () => {
  const condition = {
    osm: '30 @ (Mo-Fr 07:00-17:00)',
    senat: '30 @ (Mo-Fr 06:00-18:00)',
    status: 'zeit_abweichend' as const,
  }
  const only = conditionOnlyWay(
    [
      {
        osm_id: 9,
        name: 'Teststraße',
        osm_maxspeed: 50,
        senat_maxspeed: 50,
        senat_quelle: 'implizit_50',
      },
      {
        osm_id: 9,
        name: 'Teststraße',
        osm_maxspeed: 50,
        senat_maxspeed: 50,
        senat_quelle: 'implizit_50',
      },
    ],
    condition,
  )
  expect(only.lengthM).toBe(100)
  expect(titleOf(only)).toBe(
    'Zeitliches Tempo prüfen: OSM 30 @ (Mo-Fr 07:00-17:00), Senat 30 @ (Mo-Fr 06:00-18:00), Teststraße',
  )
  expect(buildOptions(only, noSigns).map((option) => option.id)).toEqual(['zeitlich-senat'])
  const text = describeTask(only, noSigns, 100)
  expect(text).toContain('Das dauerhafte Tempo passt also.')
  expect(text).toContain(conditionText(condition)!)
  expect(text).toContain('Zeitlich wie Senat')
  expect(() => assertPublic(text)).not.toThrow()
  // A way with both: "Senat stimmt" also writes the timed value
  const both = buildOptions({ ...way, condition }, images)
  const senat = both.find((option) => option.id === 'senat-stimmt')!
  expect(senat.set?.['maxspeed:conditional']).toBe('30 @ (Mo-Fr 06:00-18:00)')
})

test('kind of work for the time estimate', () => {
  expect(estimateKindOf(way, images)).toBe('sign')
  expect(estimateKindOf(way, noSigns)).toBe('search')
  expect(estimateKindOf({ ...way, verdict: 'keine_schilder' }, images)).toBe('search')
  expect(estimateKindOf(way, { ids: [], signImageCount: 0 })).toBe('infra3d')
})

test('description and header name no scoring, and the guard finds such words', () => {
  const text = describeTask(way, images, 100)
  expect(text).toContain('Der Senat hat dort **50** angeordnet')
  expect(text).toContain('**Mapillary:**')
  expect(text).toContain('**Was zu tun ist:**')
  expect(() => assertPublic(text)).not.toThrow()
  const living = describeTask(
    { ...way, osmSpeed: 7, osmSource: 'inferred_from_highway' },
    images,
    100,
  )
  expect(() => assertPublic(living)).not.toThrow()
  expect(() => assertPublic(listHeader(1, 2, 'Mitte, Pankow'))).not.toThrow()
  expect(() => assertPublic({ properties: { punkte_osm: 40 } })).toThrow('punkte')
  expect(() => assertPublic({ description: 'Befahrung' })).toThrow()
})

test('wayDistricts takes the district that names the way over the most length', () => {
  const districts = wayDistricts([
    { tilda_id: 'way/1', tilda_ids: 'way/1;way/2', Bezirksnummer: '01', laenge: 30 },
    { tilda_id: 'way/1', tilda_ids: 'way/1', Bezirksnummer: '02', laenge: 80 },
    { tilda_id: 'way/2/cycleway/left', tilda_ids: null, Bezirksnummer: '01', laenge: 10 },
    { tilda_id: 'way/3', tilda_ids: null, Bezirksnummer: null, laenge: 50 },
  ])
  expect(districts.get(1)).toBe('02')
  expect(districts.get(2)).toBe('01')
  expect(districts.has(3)).toBe(false)
})

test('listHeader names the package and its districts', () => {
  const header = listHeader(2, 3, 'Mitte, Pankow')
  expect(header.list_id).toBe('rvn-maxspeed-2026-12-2')
  expect(header.title).toBe('Tempo prüfen im Radvorrangnetz, Paket 2 von 3')
  expect(header.description).toContain('Bezirke: Mitte, Pankow.')
})

test('a published way keeps its package, a new way goes to the one of its district', () => {
  const published = publishedPackages([{ number: 3, osm: ['way/7'] }])
  // Even when Datensatz B moves the way to another district
  expect(packageOf(7, '09', published)).toBe(3)
  expect(packageOf(8, '04', published)).toBe(4)
  expect(packageOf(8, '05', published)).toBe(3)
  expect(() => packageOf(8, '?', published)).toThrow()
  expect(packageDistricts.flat().toSorted()).toEqual(districtRing.toSorted())
})

test('what a finished package leaves open goes to the recheck package', () => {
  const lists = [
    { number: 1, osm: ['way/7'] },
    { number: 3, osm: ['way/8'] },
  ]
  expect(packageOf(7, '09', publishedPackages(lists))).toBe(5)
  expect(packageOf(9, '01', publishedPackages(lists))).toBe(5)
  expect([...returnedWays(lists)]).toEqual([7])
})

test('a task in the recheck package says why it is there', () => {
  const way = mergeSections([section({ osmSpeed: 50, senatSpeed: 30, verdict: 'stuetzt_senat' })])
  const returned = reviewedTask(way, undefined, 'x', 'returned')
  expect(returned.task_id).toBe(`way-${way.osmId}`)
  expect(returned.title).toStartWith('Noch einmal: ')
  expect(returned.description).toContain('kein Beleg zu finden')
  expect(returned.description).toContain('Mapillary ein Schild mit dem Wert des Senats')
  expect(reviewedTask(way, undefined, 'x', 'new').description).toContain('Neu in der Liste')
  expect(reviewedTask(way, undefined, 'x').description).toBe('x')
})

test('the kind of limit moves from source:maxspeed to maxspeed:type', () => {
  const way = mergeSections([section({ osmSpeed: 30, senatSpeed: 50, senatOrdered: false })])
  const images = { ids: [], bySpeed: new Map(), newestSign: null, signImageCount: 0 }
  expect(buildOptions(way, images)[0]!.remove).toBeUndefined()
  way.limit = { maxspeed: '30', 'source:maxspeed': 'DE:zone30' }
  const [option, move] = buildOptions(way, images)
  expect(option!.set).toEqual({ maxspeed: '50', 'maxspeed:type': 'DE:urban' })
  expect(option!.remove).toEqual(['source:maxspeed'])
  expect(move!.set).toEqual({ 'maxspeed:type': 'DE:zone30' })
  expect(move!.remove).toEqual(['source:maxspeed'])
  expect(evidenceText(way.limit)).toContain(move!.label)
  expect(evidenceText({ ...way.limit, maxspeed: '50' })).toContain('widersprechen sich')
  expect(evidenceText(undefined)).toContain('source:maxspeed=infra3D YYYY-MM')
})
