// Shared helpers of the Maid task lists (see Maid `packages/tasks/FORMAT.md`).

/** Maid loads at most this many tasks from one file. */
export const maxTasks = 20_000
/** Mapillary image ids per task. */
export const maxImages = 20

export type MaidOption = {
  id: string
  label: string
  description?: string
  set?: Record<string, string>
  remove?: string[]
}

export type MaidTask = {
  type: 'Feature'
  geometry: { type: string; coordinates: unknown }
  properties: {
    task_id: string
    title: string
    description: string
    osm: string[]
    links?: string[]
    mapillary?: string[]
    options: MaidOption[]
    // Own properties are allowed and kept by Maid
    [key: string]: unknown
  }
}

export function maidFile(
  header: { list_id: string; title: string; description: string },
  tasks: MaidTask[],
) {
  if (tasks.length > maxTasks)
    throw new Error(`${tasks.length} tasks, Maid takes at most ${maxTasks}`)
  return {
    type: 'FeatureCollection' as const,
    maid_tasks: { version: 1, ...header },
    features: tasks,
  }
}

/** Mapillary image ids are digits only, at most 20 of them. */
export function isImageId(value: string) {
  return /^\d{1,20}$/.test(value)
}

/** Ids from a TILDA column (semicolon list), without anything that is not an image id, without repeats. */
export function imageIdsFromColumn(...columns: (string | null | undefined)[]) {
  const ids = columns.flatMap((column) => (column ?? '').split(';').map((id) => id.trim()))
  return [...new Set(ids.filter(isImageId))]
}

/** Deterministic 32-bit hash (FNV-1a), for samples that must stay the same between runs. */
export function hashString(text: string) {
  let hash = 0x811c9dc5
  for (let index = 0; index < text.length; index++) {
    hash ^= text.charCodeAt(index)
    hash = Math.imul(hash, 0x01000193)
  }
  return hash >>> 0
}

/** Coordinates with 7 decimals, as in the other outputs. */
export function roundCoordinates(value: unknown): unknown {
  if (typeof value === 'number') return Math.round(value * 1e7) / 1e7
  if (Array.isArray(value)) return value.map(roundCoordinates)
  return value
}

const months = [
  'Januar',
  'Februar',
  'März',
  'April',
  'Mai',
  'Juni',
  'Juli',
  'August',
  'September',
  'Oktober',
  'November',
  'Dezember',
]

/** "Mai 2025" from an ISO date or a timestamp in milliseconds. */
export function monthYear(value: string | number) {
  const date = new Date(value)
  return `${months[date.getUTCMonth()]} ${date.getUTCFullYear()}`
}

export function formatKm(metres: number) {
  return `${(metres / 1000).toFixed(1)} km`
}
