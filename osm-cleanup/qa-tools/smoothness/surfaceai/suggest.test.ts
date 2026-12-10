import { expect, test } from 'bun:test'
import { kindOfTask, tildaIdOfTask, toCsv, typeOfTask, type TaskFeature } from './aggregate.ts'
import { agreement } from './evaluate.ts'
import {
  classMargin,
  modelSurfaceOf,
  normalizeSmoothness,
  smoothnessOfQuality,
  suggest,
  usableView,
  suggestParams,
  type ImagePrediction,
  type View,
} from './suggest.ts'

const asOf = new Date('2026-11-18T00:00:00Z')
const recent = Date.parse('2026-06-01T00:00:00Z')

function image(
  id: string,
  quality: number,
  view: Partial<View> = {},
  isPano = false,
): ImagePrediction {
  return {
    imageId: id,
    capturedAt: recent,
    isPano,
    views: [
      {
        view: '',
        roadType: 'cycleway',
        roadProb: 0.9,
        surface: 'paving_stones',
        surfaceProb: 0.95,
        quality,
        ...view,
      },
    ],
  }
}

const ownWay = { surface: 'paving_stones', onRoadSide: false }

test('quality value to option: rounded like SurfaceAI, excellent becomes good', () => {
  expect(smoothnessOfQuality(1.1)).toBe('good')
  expect(smoothnessOfQuality(1.6)).toBe('good')
  expect(smoothnessOfQuality(2.49)).toBe('good')
  expect(smoothnessOfQuality(2.5)).toBe('intermediate')
  expect(smoothnessOfQuality(3.6)).toBe('bad')
  expect(smoothnessOfQuality(4.5)).toBe('very_bad')
  expect(smoothnessOfQuality(7)).toBe('very_bad')
})

test('OSM values onto the four options', () => {
  expect(normalizeSmoothness('excellent')).toBe('good')
  expect(normalizeSmoothness('horrible')).toBe('very_bad')
  expect(normalizeSmoothness('bad')).toBe('bad')
  expect(normalizeSmoothness('nonsense')).toBeNull()
  expect(normalizeSmoothness(null)).toBeNull()
})

test('OSM surface to the model class', () => {
  expect(modelSurfaceOf('small_sett')).toBe('sett')
  expect(modelSurfaceOf('compacted')).toBe('unpaved')
  expect(modelSurfaceOf('concrete:plates')).toBe('concrete')
  expect(modelSurfaceOf(null)).toBeNull()
  expect(modelSurfaceOf('wood')).toBeUndefined()
})

test('class margin: distance to the nearest border', () => {
  expect(classMargin(3)).toBeCloseTo(0.5)
  expect(classMargin(3.4)).toBeCloseTo(0.1)
  expect(classMargin(1.2)).toBeCloseTo(0.5)
  expect(classMargin(2.45)).toBeCloseTo(0.05)
  expect(classMargin(4.6)).toBeCloseTo(0.1)
})

test('usable view: road type and surface must fit, side tasks only cycleway', () => {
  const params = suggestParams
  expect(usableView(image('1', 3), 'paving_stones', ownWay, params)).not.toBeNull()
  expect(
    usableView(image('1', 3, { surface: 'asphalt' }), 'paving_stones', ownWay, params),
  ).toBeNull()
  expect(
    usableView(image('1', 3, { roadType: 'road_general' }), 'paving_stones', ownWay, params),
  ).toBeNull()
  expect(
    usableView(image('1', 3, { surfaceProb: 0.5 }), 'paving_stones', ownWay, params),
  ).toBeNull()
  const side = { surface: 'paving_stones', onRoadSide: true }
  expect(
    usableView(image('1', 3, { roadType: 'footway' }), 'paving_stones', side, params),
  ).toBeNull()
  expect(usableView(image('1', 3, { roadProb: 0.6 }), 'paving_stones', side, params)).toBeNull()
  expect(usableView(image('1', 3), 'paving_stones', side, params)).not.toBeNull()
})

test('usable view of a 360° photo: the most certain fitting view', () => {
  const pano: ImagePrediction = {
    imageId: 'p',
    capturedAt: recent,
    isPano: true,
    views: [
      {
        view: 'front',
        roadType: 'road_general',
        roadProb: 0.99,
        surface: 'asphalt',
        surfaceProb: 0.99,
        quality: 2,
      },
      {
        view: 'left',
        roadType: 'cycleway',
        roadProb: 0.8,
        surface: 'paving_stones',
        surfaceProb: 0.9,
        quality: 3,
      },
      {
        view: 'back',
        roadType: 'cycleway',
        roadProb: 0.95,
        surface: 'paving_stones',
        surfaceProb: 0.99,
        quality: 2.8,
      },
    ],
  }
  expect(usableView(pano, 'paving_stones', ownWay, suggestParams)?.view).toBe('back')
})

test('suggestion: high when enough images agree', () => {
  const images = ['1', '2', '3', '4', '5'].map((id) => image(id, 3.1))
  const result = suggest(images, ownWay, { asOf })
  expect(result.value).toBe('intermediate')
  expect(result.level).toBe('high')
  expect(result.agreeing).toBe(5)
  expect(result.counted).toBe(5)
  expect(result.confidence).toBeCloseTo(0.95)
})

test('suggestion: an image two classes away blocks high', () => {
  const images = [...['1', '2', '3', '4', '5'].map((id) => image(id, 3.1)), image('6', 4.6)]
  const result = suggest(images, ownWay, { asOf })
  expect(result.value).toBe('intermediate')
  expect(result.outliers).toBe(1)
  expect(result.level).toBe('medium')
  expect(result.reason).toContain('two classes away')
})

test('suggestion: too few images is medium, one image is low', () => {
  expect(
    suggest(
      ['1', '2', '3'].map((id) => image(id, 3)),
      ownWay,
      { asOf },
    ).level,
  ).toBe('medium')
  expect(suggest([image('1', 3)], ownWay, { asOf }).level).toBe('low')
})

test('suggestion: a median near a class border is not high', () => {
  const images = ['1', '2', '3', '4', '5'].map((id) => image(id, 3.45))
  const result = suggest(images, ownWay, { asOf })
  expect(result.value).toBe('intermediate')
  expect(result.level).toBe('medium')
})

test('suggestion: side cycleways need more images', () => {
  const images = ['1', '2', '3', '4'].map((id) => image(id, 3))
  expect(suggest(images, ownWay, { asOf }).level).toBe('high')
  expect(suggest(images, { ...ownWay, onRoadSide: true }, { asOf }).level).toBe('medium')
})

test('suggestion: old images do not count', () => {
  const images = ['1', '2', '3', '4'].map((id) => ({
    ...image(id, 3),
    capturedAt: Date.parse('2019-01-01'),
  }))
  expect(suggest(images, ownWay, { asOf }).counted).toBe(0)
})

test('suggestion: no OSM surface, the majority of the predicted surfaces counts', () => {
  const images = [
    ...['1', '2', '3', '4'].map((id) => image(id, 4, { surface: 'sett' })),
    image('5', 2, { surface: 'asphalt' }),
  ]
  const result = suggest(images, { surface: null, onRoadSide: false }, { asOf })
  expect(result.surface).toBe('sett')
  expect(result.counted).toBe(4)
  expect(result.value).toBe('bad')
  const split = [image('1', 4, { surface: 'sett' }), image('2', 2, { surface: 'asphalt' })]
  expect(suggest(split, { surface: null, onRoadSide: false }, { asOf }).value).toBeNull()
})

test('suggestion: a surface without model gives none', () => {
  expect(
    suggest([image('1', 3)], { surface: 'wood', onRoadSide: false }, { asOf }).value,
  ).toBeNull()
})

test('best image: an agreeing normal photo before a 360° photo, then the newest', () => {
  const images = [
    image('pano', 3, {}, true),
    { ...image('old', 3), capturedAt: Date.parse('2025-01-01') },
    image('new', 3),
    image('off', 4.2),
  ]
  expect(suggest(images, ownWay, { asOf }).bestImage).toBe('new')
})

test('task ids and kinds', () => {
  expect(tildaIdOfTask('way-12')).toBe('way/12')
  expect(tildaIdOfTask('way-12-cycleway-left')).toBe('way/12/cycleway/left')
  expect(tildaIdOfTask('node-1')).toBeNull()
  const task: TaskFeature = {
    properties: {
      task_id: 'way-1-cycleway-right',
      title: 'Oberfläche bewerten: Pflaster, Hochbordradweg, Hauptstraße',
      description: '**Oberfläche:** `surface=paving_stones` (Pflaster).',
    },
  }
  expect(kindOfTask(task)).toEqual({ surface: 'paving_stones', onRoadSide: true })
  expect(typeOfTask(task)).toBe('Hochbordradweg')
  expect(kindOfTask({ properties: { ...task.properties, oberflaeche: null } }).surface).toBeNull()
})

test('csv: one row per task with a value', () => {
  const task: TaskFeature = { properties: { task_id: 'way-1', title: '', description: '' } }
  const result = suggest(
    ['1', '2', '3', '4'].map((id) => image(id, 3)),
    ownWay,
    { asOf },
  )
  const csv = toCsv([
    { task, tildaId: 'way/1', suggestion: result },
    { task, tildaId: 'way/2', suggestion: { ...result, value: null } },
  ])
  const lines = csv.trim().split('\n')
  expect(lines).toHaveLength(2)
  expect(lines[1]).toStartWith('way/1,way-1,intermediate,0.95,high,4,4,4,')
})

test('agreement: same, one off, worse and the bad question', () => {
  expect(
    agreement([
      { suggested: 'good', osm: 'good' },
      { suggested: 'intermediate', osm: 'bad' },
      { suggested: 'good', osm: 'very_bad' },
      { suggested: 'bad', osm: 'very_bad' },
    ]),
  ).toEqual({
    ways: 4,
    same: 1,
    oneOff: 2,
    worse: 1,
    sameShare: 0.25,
    badSame: 2,
    badSameShare: 0.5,
  })
})
