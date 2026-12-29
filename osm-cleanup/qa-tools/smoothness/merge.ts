import type { maidFile, MaidTask } from '../lib/maid.ts'
import type { OsmTags } from '../lib/osm-tags.ts'

// A new run updates the published lists and does not replace them. Maid keeps "done" and "ignored" per `list_id` and
// `task_id`, so a task stays in its list and its id always means the same way and side.

export type TaskList = ReturnType<typeof maidFile>

const taskIdPattern = /^way-(\d+)(?:-(cycleway|sidewalk)-(left|right))?(-umtragen)?$/

export function parseTaskId(taskId: string) {
  const match = taskIdPattern.exec(taskId)
  if (!match) throw new Error(`cannot read task_id ${taskId}`)
  return {
    osmId: Number(match[1]),
    prefix: match[2] ?? null,
    side: match[3] ?? null,
    retag: match[4] !== undefined,
    /** Way and side, the same for a task and its `-umtragen` task */
    base: taskId.replace(/-umtragen$/, ''),
  }
}

/** Value of `<prefix>:<side><suffix>`, else of `:both` or without side, as TILDA reads them. */
function sideValue(tags: OsmTags, prefix: string, side: string, suffix = '') {
  return (
    tags[`${prefix}:${side}${suffix}`] ??
    tags[`${prefix}:both${suffix}`] ??
    tags[`${prefix}${suffix}`]
  )
}

/** Cycleway and footway of one way are tagged with different surfaces: one value cannot fit both. */
export function surfacesDiffer(tags: OsmTags) {
  const cycleway = tags['cycleway:surface']
  const footway = tags['footway:surface']
  return cycleway !== undefined && footway !== undefined && cycleway !== footway
}

export type TaskState = 'done' | 'open' | 'obsolete'

/**
 * What live OSM says about a task. `smoothness` on the whole way also answers a task that would write
 * `cycleway:smoothness`. Obsolete: the way is gone, the cycleway is drawn as its own line now, or a value need not move.
 */
export function taskState(taskId: string, tags: OsmTags | undefined): TaskState {
  const { prefix, side, retag } = parseTaskId(taskId)
  // The OSM API gives a deleted way without tags
  if (!tags || Object.keys(tags).length === 0) return 'obsolete'
  if (prefix && side) {
    if (sideValue(tags, prefix, side, ':smoothness')) return 'done'
    return sideValue(tags, prefix, side) === 'separate' ? 'obsolete' : 'open'
  }
  if (retag) {
    if (tags['cycleway:smoothness'] && !tags.smoothness) return 'done'
    return tags.smoothness && surfacesDiffer(tags) ? 'open' : 'obsolete'
  }
  return tags.smoothness || tags['cycleway:smoothness'] ? 'done' : 'open'
}

const valueLabels: Record<string, string> = {
  excellent: 'Sehr gut',
  good: 'Gut',
  intermediate: 'Mittel',
  bad: 'Schlecht',
  very_bad: 'Sehr schlecht',
}

/**
 * The task that moves an answer from `smoothness` to `cycleway:smoothness`, or null when the value can stay. It gets
 * an id of its own: under the old one the mapper has it as done.
 */
export function retagTask(task: MaidTask, tags: OsmTags | undefined): MaidTask | null {
  const { prefix, retag } = parseTaskId(task.properties.task_id)
  const value = tags?.smoothness
  if (prefix || retag || !tags || !value || !valueLabels[value]) return null
  if (tags['cycleway:smoothness'] || !surfacesDiffer(tags)) return null
  const image = tags['smoothness:mapillary']
  return {
    ...task,
    properties: {
      ...task.properties,
      task_id: `${task.properties.task_id}-umtragen`,
      title: task.properties.title.replace(/^Oberfläche bewerten:/, 'Tag umtragen:'),
      options: [
        {
          id: 'umtragen',
          label: `Umtragen: ${valueLabels[value]} (${value})`,
          description: 'Aus `smoothness` wird `cycleway:smoothness`.',
          set: {
            'cycleway:smoothness': value,
            ...(image ? { 'cycleway:smoothness:mapillary': image } : {}),
          },
          remove: ['smoothness', ...(image ? ['smoothness:mapillary'] : [])],
        },
      ],
      description: [
        `Dieser Weg ist schon bewertet: \`smoothness=${value}\` gilt für den ganzen Weg. Rad- und Gehweg haben hier aber verschiedene Oberflächen (\`cycleway:surface=${tags['cycleway:surface']}\`, \`footway:surface=${tags['footway:surface']}\`), der Wert gehört zum Radweg.`,
        '',
        `**Was zu tun ist:** Den Wert mit dem Knopf auf \`cycleway:smoothness\` umtragen${image ? ', das Mapillary-Bild zieht mit um' : ''}. Den Zustand musst du nicht neu beurteilen. Ist der Tag schon umgetragen, überspringe die Aufgabe.`,
      ].join('\n'),
    },
  }
}

const groups = ['prone', 'unknown', 'asphalt']

/** The new tasks go behind the last task of their group. */
function insertByGroup(tasks: MaidTask[], added: MaidTask[]) {
  const result = [...tasks]
  for (const task of added) {
    const rank = groups.indexOf(String(task.properties.gruppe))
    const last = result.findLastIndex(
      (other) => groups.indexOf(String(other.properties.gruppe)) <= rank,
    )
    result.splice(last + 1, 0, task)
  }
  return result
}

/** Way and side of all tasks in the lists. */
export function knownBases(lists: TaskList[]) {
  return new Set(
    lists.flatMap((list) => list.features.map((task) => parseTaskId(task.properties.task_id).base)),
  )
}

/**
 * The published lists with live OSM tags and new tasks. Tasks that stay are not touched, done ones stay too.
 * A new task goes into the list that has its district (`bezirk`).
 */
export function mergeLists(
  published: TaskList[],
  fresh: MaidTask[],
  osmTags: Map<number, OsmTags>,
) {
  const listOfDistrict = new Map<unknown, number>()
  for (const [index, list] of published.entries()) {
    for (const task of list.features) {
      const { bezirk } = task.properties
      if (!listOfDistrict.has(bezirk)) listOfDistrict.set(bezirk, index)
    }
  }
  const tagsOf = (task: MaidTask) => osmTags.get(parseTaskId(task.properties.task_id).osmId)
  const known = knownBases(published)
  const news = fresh.filter(
    (task) =>
      !known.has(task.properties.task_id) &&
      taskState(task.properties.task_id, tagsOf(task)) === 'open',
  )
  const homeless = news.filter((task) => !listOfDistrict.has(task.properties.bezirk))
  if (homeless.length) throw new Error(`${homeless.length} new tasks in a district without a list`)

  return published.map((list, index) => {
    const counts = { added: 0, dropped: 0, retag: 0 }
    const kept = list.features.flatMap((task) => {
      const moved = retagTask(task, tagsOf(task))
      if (moved) {
        counts.retag++
        return [moved]
      }
      if (taskState(task.properties.task_id, tagsOf(task)) === 'obsolete') {
        counts.dropped++
        return []
      }
      return [task]
    })
    const added = news.filter((task) => listOfDistrict.get(task.properties.bezirk) === index)
    counts.added = added.length
    return { list: { ...list, features: insertByGroup(kept, added) }, counts }
  })
}
