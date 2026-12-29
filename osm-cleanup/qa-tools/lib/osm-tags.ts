import { mkdir, readFile } from 'node:fs/promises'
import { dirname } from 'node:path'
import { log, refresh } from './cli.ts'
import { exists } from './inputs.ts'
import { writeJson } from './sql.ts'

// Raw OSM tags of ways, for what the TILDA export does not carry (e.g. `segregated`).

const apiUrl = 'https://api.openstreetmap.org/api/0.6/ways.json'
const batchSize = 300

export type OsmTags = Record<string, string>

/** Tags per way id. Kept in `cacheFile`; only missing ways are asked for, `reload` asks for all again. */
export async function osmWayTags(wayIds: number[], cacheFile: string, reload = refresh) {
  const cached: Record<string, OsmTags> =
    !reload && (await exists(cacheFile)) ? JSON.parse(await readFile(cacheFile, 'utf8')) : {}
  const missing = [...new Set(wayIds)].filter((id) => !cached[id])
  for (let start = 0; start < missing.length; start += batchSize) {
    const batch = missing.slice(start, start + batchSize)
    const response = await fetch(`${apiUrl}?ways=${batch.join(',')}`)
    if (!response.ok)
      throw new Error(`${response.status} from the OSM API for ${batch.length} ways`)
    const data = (await response.json()) as { elements: { id: number; tags?: OsmTags }[] }
    for (const way of data.elements) cached[way.id] = way.tags ?? {}
  }
  if (missing.length) {
    await mkdir(dirname(cacheFile), { recursive: true })
    await writeJson(cached, cacheFile)
    log('osm', `tags of ${missing.length} ways loaded`)
  }
  return new Map(Object.entries(cached).map(([id, tags]) => [Number(id), tags]))
}
