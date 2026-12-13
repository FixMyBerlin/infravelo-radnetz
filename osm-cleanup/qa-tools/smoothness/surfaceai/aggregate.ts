import { Database } from 'bun:sqlite'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { flagValue, log, today } from '../../lib/cli.ts'
import { outputDir, packageListId } from '../tasks.ts'
import {
  suggest,
  type ImagePrediction,
  type ModelSurface,
  type Suggestion,
  type TaskKind,
} from './suggest.ts'

// Suggestions per task from the image predictions of `classify.py`.
//
//   bun smoothness/surfaceai/aggregate.ts                       # task list -> data/surfaceai.csv
//   bun smoothness/surfaceai/aggregate.ts --tasks=<geojson> --out=<csv>

const smoothnessDir = join(import.meta.dir, '..')
export const surfaceAiDir = join(smoothnessDir, 'data', 'surfaceai')
export const classificationsFile = join(surfaceAiDir, 'classifications.sqlite')
const defaultTasks = join(outputDir, `${packageListId(1)}.json`)
const defaultOut = join(smoothnessDir, 'data', 'surfaceai.csv')

export type TaskFeature = {
  properties: {
    task_id: string
    title: string
    description: string
    mapillary?: string[]
    /** OSM `surface` of the way */
    oberflaeche?: string | null
    /** Type of the way: Hochbordradweg, Zweirichtungsradweg, Sonstige Wege */
    typ?: string
    gruppe?: string
    [key: string]: unknown
  }
}

/** TILDA id of a task id: `way-1` -> `way/1`, `way-1-cycleway-left` -> `way/1/cycleway/left`. */
export function tildaIdOfTask(taskId: string) {
  const match = /^way-(\d+)(?:-(cycleway|sidewalk)-(left|right))?$/.exec(taskId)
  if (!match) return null
  return match[2] ? `way/${match[1]}/${match[2]}/${match[3]}` : `way/${match[1]}`
}

/** OSM surface of a task: the `oberflaeche` property, else the `surface=` in the description. */
export function surfaceOfTask(task: TaskFeature) {
  if (task.properties.oberflaeche !== undefined) return task.properties.oberflaeche
  return /`surface=([^`]+)`/.exec(task.properties.description)?.[1] ?? null
}

/** Type of the way (Hochbordradweg ...): the `typ` property, else from the title. */
export function typeOfTask(task: TaskFeature) {
  if (typeof task.properties.typ === 'string') return task.properties.typ
  return task.properties.title.replace(/^[^:]*:\s*/, '').split(', ')[1] ?? '?'
}

export function kindOfTask(task: TaskFeature): TaskKind {
  return {
    surface: surfaceOfTask(task),
    onRoadSide: /-(cycleway|sidewalk)-(left|right)$/.test(task.properties.task_id),
  }
}

type PredictionRow = {
  image_id: string
  captured_at: number | null
  is_pano: number
  view: string
  road_type: string
  road_prob: number
  surface: string
  surface_prob: number
  quality: number | null
}

/** Predictions of the images, by id; images without a prediction (gone, failed, not yet run) are missing. */
export function loadPredictions(file: string) {
  const db = new Database(file, { readonly: true })
  const rows = db
    .query(
      `SELECT p.image_id, i.captured_at, i.is_pano, p.view, p.road_type, p.road_prob, p.surface, p.surface_prob, p.quality
       FROM predictions p JOIN images i USING (image_id) WHERE i.status = 'ok'`,
    )
    .all() as PredictionRow[]
  db.close()
  const result = new Map<string, ImagePrediction>()
  for (const row of rows) {
    const image = result.get(row.image_id) ?? {
      imageId: row.image_id,
      capturedAt: row.captured_at,
      isPano: row.is_pano === 1,
      views: [],
    }
    image.views.push({
      view: row.view,
      roadType: row.road_type,
      roadProb: row.road_prob,
      surface: row.surface as ModelSurface,
      surfaceProb: row.surface_prob,
      quality: row.quality,
    })
    result.set(row.image_id, image)
  }
  return result
}

export type TaskSuggestion = { task: TaskFeature; tildaId: string; suggestion: Suggestion }

export function suggestForTasks(
  tasks: TaskFeature[],
  predictions: Map<string, ImagePrediction>,
  asOf: Date,
  params?: Parameters<typeof suggest>[2]['params'],
): TaskSuggestion[] {
  const result: TaskSuggestion[] = []
  for (const task of tasks) {
    const tildaId = tildaIdOfTask(task.properties.task_id)
    if (!tildaId) continue
    const images = (task.properties.mapillary ?? [])
      .map((id) => predictions.get(id))
      .filter((image): image is ImagePrediction => image !== undefined)
    result.push({ task, tildaId, suggestion: suggest(images, kindOfTask(task), { asOf, params }) })
  }
  return result
}

export const csvColumns = [
  'way_id',
  'task_id',
  'value',
  'confidence',
  'level',
  'agreeing',
  'counted',
  'images',
  'median',
  'surface_pred',
  'outliers',
  'best_image',
  'reason',
] as const

export function toCsv(rows: TaskSuggestion[]) {
  const lines: string[] = [csvColumns.join(',')]
  for (const { task, tildaId, suggestion: s } of rows) {
    if (!s.value) continue
    lines.push(
      [
        tildaId,
        task.properties.task_id,
        s.value,
        s.confidence,
        s.level,
        s.agreeing,
        s.counted,
        s.images,
        s.median ?? '',
        s.surface ?? '',
        s.outliers,
        s.bestImage ?? '',
        s.reason.replaceAll(',', ' '),
      ].join(','),
    )
  }
  return `${lines.join('\n')}\n`
}

/** Counts of the levels by a key of the task. */
export function levelCounts(rows: TaskSuggestion[], key: (row: TaskSuggestion) => string) {
  const result: Record<string, { tasks: number; high: number; medium: number; low: number }> = {}
  for (const row of rows) {
    const entry = (result[key(row)] ??= { tasks: 0, high: 0, medium: 0, low: 0 })
    entry.tasks++
    entry[row.suggestion.level]++
  }
  return result
}

async function main() {
  const tasksFile = flagValue('tasks') ?? defaultTasks
  const outFile = flagValue('out') ?? defaultOut
  const asOf = new Date(`${flagValue('as-of') ?? today()}T00:00:00Z`)
  const data = JSON.parse(await readFile(tasksFile, 'utf8')) as { features: TaskFeature[] }
  const predictions = loadPredictions(flagValue('db') ?? classificationsFile)
  const rows = suggestForTasks(data.features, predictions, asOf)
  await mkdir(dirname(outFile), { recursive: true })
  await writeFile(outFile, toCsv(rows))
  const withImages = rows.filter((row) => row.suggestion.images > 0).length
  log('surfaceai', `${rows.length} tasks, ${withImages} with classified images -> ${outFile}`)
  log('surfaceai', `levels ${JSON.stringify(levelCounts(rows, () => 'all'))}`)
  log(
    'surfaceai',
    `by surface ${JSON.stringify(levelCounts(rows, (row) => surfaceOfTask(row.task) ?? 'none'))}`,
  )
  log('surfaceai', `by type ${JSON.stringify(levelCounts(rows, (row) => typeOfTask(row.task)))}`)
  log(
    'surfaceai',
    `by side ${JSON.stringify(levelCounts(rows, (row) => (kindOfTask(row.task).onRoadSide ? 'road side' : 'own way')))}`,
  )
}

if (import.meta.main) await main()
