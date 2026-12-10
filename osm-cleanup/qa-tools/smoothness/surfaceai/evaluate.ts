import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, log, today } from '../../lib/cli.ts'
import { writeJson } from '../../lib/sql.ts'
import {
  classificationsFile,
  loadPredictions,
  suggestForTasks,
  surfaceOfTask,
  surfaceAiDir,
  typeOfTask,
  type TaskFeature,
  type TaskSuggestion,
} from './aggregate.ts'
import { controlFile } from './control.ts'
import { normalizeSmoothness, rankOf, suggestParams, type SuggestParams } from './suggest.ts'

// Agreement of the suggestions with the own `smoothness` of the control ways.
//
//   bun smoothness/surfaceai/evaluate.ts   # -> data/surfaceai/evaluation.json

export const evaluationFile = join(surfaceAiDir, 'evaluation.json')

export type Agreement = {
  ways: number
  same: number
  oneOff: number
  worse: number
  /** Share with the same class */
  sameShare: number | null
  /** Same answer to "bad or worse?" (what the scoring uses) */
  badSame: number
  badSameShare: number | null
}

/** Agreement of the suggested values with the OSM values (both on the four options). */
export function agreement(pairs: { suggested: string; osm: string }[]): Agreement {
  let same = 0
  let oneOff = 0
  let worse = 0
  let badSame = 0
  for (const { suggested, osm } of pairs) {
    const distance = Math.abs(rankOf(suggested) - rankOf(osm))
    if (distance === 0) same++
    else if (distance === 1) oneOff++
    else worse++
    if (rankOf(suggested) >= 2 === rankOf(osm) >= 2) badSame++
  }
  const share = (count: number) =>
    pairs.length ? Math.round((count / pairs.length) * 1000) / 1000 : null
  return {
    ways: pairs.length,
    same,
    oneOff,
    worse,
    sameShare: share(same),
    badSame,
    badSameShare: share(badSame),
  }
}

type Control = TaskFeature & { properties: TaskFeature['properties'] & { smoothness_osm: string } }

function pairsOf(rows: TaskSuggestion[], filter: (row: TaskSuggestion) => boolean) {
  return rows
    .filter((row) => row.suggestion.value && filter(row))
    .map((row) => ({
      suggested: row.suggestion.value!,
      osm: normalizeSmoothness((row.task as Control).properties.smoothness_osm)!,
    }))
}

function groupBy(rows: TaskSuggestion[], key: (row: TaskSuggestion) => string) {
  const groups = new Map<string, TaskSuggestion[]>()
  for (const row of rows) groups.set(key(row), [...(groups.get(key(row)) ?? []), row])
  return groups
}

/** Agreement overall, for each level and for the high level by surface, type and side. */
export function evaluate(rows: TaskSuggestion[]) {
  const high = rows.filter((row) => row.suggestion.level === 'high')
  const perKey = (list: TaskSuggestion[], key: (row: TaskSuggestion) => string) =>
    Object.fromEntries(
      [...groupBy(list, key)].map(([name, group]) => [name, agreement(pairsOf(group, () => true))]),
    )
  const surfaceKey = (row: TaskSuggestion) => String(surfaceOfTask(row.task) ?? 'none')
  const sideKey = (row: TaskSuggestion) =>
    /-(cycleway|sidewalk)-/.test(row.task.properties.task_id) ? 'road side' : 'own way'
  return {
    ways: rows.length,
    withSuggestion: rows.filter((row) => row.suggestion.value).length,
    high: high.length,
    medium: rows.filter((row) => row.suggestion.level === 'medium').length,
    all: agreement(pairsOf(rows, () => true)),
    byLevel: {
      high: agreement(pairsOf(rows, (row) => row.suggestion.level === 'high')),
      medium: agreement(pairsOf(rows, (row) => row.suggestion.level === 'medium')),
      low: agreement(pairsOf(rows, (row) => row.suggestion.level === 'low')),
    },
    allBySurface: perKey(rows, surfaceKey),
    highBySurface: perKey(high, surfaceKey),
    highByType: perKey(high, (row) => typeOfTask(row.task)),
    highBySide: perKey(high, sideKey),
    highByOsmValue: perKey(high, (row) =>
      String(normalizeSmoothness((row.task as Control).properties.smoothness_osm)),
    ),
    highBySuggestedValue: perKey(high, (row) => String(row.suggestion.value)),
  }
}

/** Variants of the thresholds for the sweep in the evaluation file. */
export const variants: Record<string, Partial<SuggestParams>> = {
  chosen: {},
  loose: { highMinAgree: 3, highMinAgreeSide: 3, highMinShare: 0.6, highMinSurfaceProb: 0.7 },
  strict: { highMinAgree: 6, highMinAgreeSide: 6, highMinShare: 0.85, highMinSurfaceProb: 0.9 },
  noMargin: { highMinMargin: 0 },
  wideMargin: { highMinMargin: 0.2 },
  footwayOnlyNot: { roadTypes: ['cycleway', 'path_unspecified'] },
}

async function main() {
  const asOf = new Date(`${flagValue('as-of') ?? today()}T00:00:00Z`)
  const data = JSON.parse(await readFile(flagValue('control') ?? controlFile, 'utf8')) as {
    features: Control[]
  }
  const controls = data.features.filter((feature) =>
    normalizeSmoothness(feature.properties.smoothness_osm),
  )
  const predictions = loadPredictions(flagValue('db') ?? classificationsFile)
  const sweep: Record<string, ReturnType<typeof evaluate>> = {}
  for (const [name, params] of Object.entries(variants))
    sweep[name] = evaluate(suggestForTasks(controls, predictions, asOf, params))
  const chosen = sweep.chosen!
  const osmValues: Record<string, number> = {}
  for (const control of controls) {
    const value = normalizeSmoothness(control.properties.smoothness_osm)!
    osmValues[value] = (osmValues[value] ?? 0) + 1
  }
  await writeJson(
    {
      asOf: asOf.toISOString().slice(0, 10),
      controlWays: controls.length,
      osmValues,
      params: suggestParams,
      ...chosen,
      sweep: Object.fromEntries(
        Object.entries(sweep).map(([name, result]) => [
          name,
          { params: variants[name], high: result.high, highAgreement: result.byLevel.high },
        ]),
      ),
    },
    evaluationFile,
  )
  log('evaluate', `${controls.length} control ways -> ${evaluationFile}`)
  log('evaluate', `all ${JSON.stringify(chosen.all)}`)
  log('evaluate', `high ${JSON.stringify(chosen.byLevel.high)}`)
  log('evaluate', `medium ${JSON.stringify(chosen.byLevel.medium)}`)
  for (const [name, result] of Object.entries(sweep))
    log('evaluate', `${name}: ${result.high} high, ${JSON.stringify(result.byLevel.high)}`)
}

if (import.meta.main) await main()
