import { expect, test } from 'bun:test'
import type { MaidTask } from '../lib/maid.ts'
import type { OsmTags } from '../lib/osm-tags.ts'
import { mergeLists, retagTask, taskState, type TaskList } from './merge.ts'

function task(task_id: string, bezirk = '05', gruppe = 'prone'): MaidTask {
  return {
    type: 'Feature',
    geometry: { type: 'LineString', coordinates: [] },
    properties: {
      task_id,
      title: 'Oberfläche bewerten: Pflaster, Hochbordradweg',
      description: '',
      osm: [`way/${/\d+/.exec(task_id)![0]}`],
      options: [],
      bezirk,
      gruppe,
    },
  }
}

function list(number: number, tasks: MaidTask[]): TaskList {
  return {
    type: 'FeatureCollection',
    maid_tasks: { version: 1, list_id: `l-${number}`, title: '', description: '' },
    features: tasks,
  }
}

const ids = (one: TaskList) => one.features.map((entry) => entry.properties.task_id)
const path = { highway: 'path' }
const differ = { ...path, 'cycleway:surface': 'asphalt', 'footway:surface': 'paving_stones' }

test('state of a task from live OSM tags', () => {
  expect(taskState('way-1', path)).toBe('open')
  expect(taskState('way-1', { ...path, smoothness: 'good' })).toBe('done')
  expect(taskState('way-1', { ...path, 'cycleway:smoothness': 'good' })).toBe('done')
  expect(taskState('way-1', {})).toBe('obsolete')
  expect(taskState('way-1', undefined)).toBe('obsolete')
  expect(taskState('way-1-cycleway-left', { 'cycleway:left': 'track' })).toBe('open')
  expect(taskState('way-1-cycleway-left', { 'cycleway:both': 'separate' })).toBe('obsolete')
  expect(taskState('way-1-cycleway-left', { 'cycleway:both:smoothness': 'bad' })).toBe('done')
  expect(taskState('way-1-umtragen', { ...differ, smoothness: 'good' })).toBe('open')
  expect(taskState('way-1-umtragen', { ...path, smoothness: 'good' })).toBe('obsolete')
  expect(taskState('way-1-umtragen', { ...path, 'cycleway:smoothness': 'good' })).toBe('done')
})

test('a value moves only where cycleway and footway have different surfaces', () => {
  expect(retagTask(task('way-1'), { ...path, smoothness: 'good' })).toBeNull()
  expect(retagTask(task('way-1'), differ)).toBeNull()
  const moved = retagTask(task('way-1'), {
    ...differ,
    smoothness: 'good',
    'smoothness:mapillary': '7',
  })!
  expect(moved.properties.task_id).toBe('way-1-umtragen')
  expect(moved.properties.options[0]).toMatchObject({
    set: { 'cycleway:smoothness': 'good', 'cycleway:smoothness:mapillary': '7' },
    remove: ['smoothness', 'smoothness:mapillary'],
  })
})

test('no task changes its list or its way, new ones go to the list of their district', () => {
  const published = [
    list(1, [task('way-1'), task('way-2', '05', 'asphalt'), task('way-3-cycleway-left')]),
    list(2, [task('way-4', '03'), task('way-5-umtragen', '03')]),
  ]
  const fresh = [
    // Known ways, now with another district
    task('way-1', '03'),
    task('way-5', '05'),
    task('way-6', '03'),
    task('way-7', '05'),
    // Answered since the TILDA export
    task('way-8', '05'),
  ]
  const tags = new Map<number, OsmTags>([
    [1, path],
    [2, { ...path, smoothness: 'good' }],
    [3, { highway: 'residential', 'cycleway:left': 'separate' }],
    [4, { ...differ, smoothness: 'bad' }],
    [5, { ...path, 'cycleway:smoothness': 'good' }],
    [6, path],
    [7, path],
    [8, { ...path, smoothness: 'good' }],
  ])
  const merged = mergeLists(published, fresh, tags)
  expect(merged.map((entry) => ids(entry.list))).toEqual([
    ['way-1', 'way-7', 'way-2'],
    ['way-4-umtragen', 'way-5-umtragen', 'way-6'],
  ])
  expect(merged.map((entry) => entry.list.maid_tasks.list_id)).toEqual(['l-1', 'l-2'])
  // The tasks that stay are the same objects, unchanged
  expect(merged[0]!.list.features[0]).toBe(published[0]!.features[0]!)

  const again = mergeLists(
    merged.map((entry) => entry.list),
    fresh,
    tags,
  )
  expect(again.map((entry) => ids(entry.list))).toEqual(merged.map((entry) => ids(entry.list)))
})

test('a new task in a district without a list stops the run', () => {
  expect(() =>
    mergeLists([list(1, [task('way-1')])], [task('way-2', '12')], new Map([[2, path]])),
  ).toThrow('district')
})
