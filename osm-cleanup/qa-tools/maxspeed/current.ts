import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { hasFlag } from '../lib/cli.ts'
import { exists } from '../lib/inputs.ts'
import type { Evidence } from './check-evidence.ts'
import type { LimitTags } from './limit-kind.ts'

const dataDir = join(import.meta.dir, 'data')

/** Written by `update-osm.ts`: the exports with the tags and geometry of a local OSM extract. */
export const currentFiles = {
  roads: join(dataDir, 'tilda-roads-current.fgb'),
  routing: join(dataDir, 'routing-current.fgb'),
  info: join(dataDir, 'osm-current.json'),
} as const

export type CurrentOsm = {
  /** Date of the OSM data */
  timestamp: string
  /** Ways cut off older ways: new way id -> way id that Datensatz B names */
  pieces: Map<number, number>
  /** Ways a mapper checked since the list began, with what shows it */
  evidence: Map<number, Evidence>
  /** Speed tags of the ways that have more than `maxspeed` */
  limits: Map<number, LimitTags>
}

/** The state `update-osm.ts` wrote; null without one or with `--base` (then the exports count). */
export async function currentOsm(): Promise<CurrentOsm | null> {
  if (hasFlag('base') || !(await exists(currentFiles.info))) return null
  const info = JSON.parse(await readFile(currentFiles.info, 'utf8')) as {
    timestamp: string
    pieces: Record<string, number>
    evidence: Record<string, Evidence>
    limits: Record<string, LimitTags>
  }
  return {
    timestamp: info.timestamp,
    pieces: new Map(Object.entries(info.pieces).map(([id, from]) => [Number(id), from])),
    evidence: new Map(Object.entries(info.evidence).map(([id, kind]) => [Number(id), kind])),
    limits: new Map(Object.entries(info.limits).map(([id, tags]) => [Number(id), tags])),
  }
}
