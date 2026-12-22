import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { $ } from 'bun'

// Streets of a local OSM extract (PBF) with raw tags, nodes and geometry, read with osmium.

export type OsmTags = Record<string, string>

export type OsmWay = {
  id: number
  tags: OsmTags
  nodes: number[]
  coordinates: [number, number][]
}

/** OPL writes special characters as `%<hex code point>%`. */
export function unescapeOpl(text: string) {
  return text.replace(/%([0-9a-f]+)%/gi, (_, hex: string) =>
    String.fromCodePoint(Number.parseInt(hex, 16)),
  )
}

/** One way line of an OPL file with node locations (`osmium add-locations-to-ways`); null for other lines. */
export function parseOplWay(line: string): OsmWay | null {
  if (!line.startsWith('w')) return null
  const fields = line.split(' ')
  const tagField = fields.find((field) => field.startsWith('T'))?.slice(1) ?? ''
  const nodeField = fields.find((field) => field.startsWith('N'))?.slice(1) ?? ''
  const tags: OsmTags = {}
  for (const pair of tagField.split(',').filter(Boolean)) {
    const at = pair.indexOf('=')
    tags[unescapeOpl(pair.slice(0, at))] = unescapeOpl(pair.slice(at + 1))
  }
  const nodes: number[] = []
  const coordinates: [number, number][] = []
  for (const ref of nodeField.split(',').filter(Boolean)) {
    const match = /^n(\d+)x(-?[\d.]+)y(-?[\d.]+)$/.exec(ref)
    // A node outside the extract has no location
    if (!match) continue
    nodes.push(Number(match[1]))
    coordinates.push([Number(match[2]), Number(match[3])])
  }
  return { id: Number(fields[0]!.slice(1)), tags, nodes, coordinates }
}

/** All ways with `highway` of an extract, by id. */
export async function readStreets(pbf: string) {
  const folder = await mkdtemp(join(tmpdir(), 'streets-'))
  try {
    const streets = join(folder, 'streets.osm.pbf')
    const opl = join(folder, 'streets.opl')
    await $`osmium tags-filter --no-progress -O -o ${streets} ${pbf} w/highway`.quiet()
    // Minute diffs add ways that leave the extract without the nodes outside of it
    await $`osmium add-locations-to-ways --ignore-missing-nodes --no-progress -O -o ${opl} ${streets}`.quiet()
    const ways = new Map<number, OsmWay>()
    for (const line of (await readFile(opl, 'utf8')).split('\n')) {
      const way = parseOplWay(line)
      if (way?.tags.highway) ways.set(way.id, way)
    }
    return ways
  } finally {
    await rm(folder, { recursive: true, force: true })
  }
}

/** Date of the data in an extract, e.g. `2026-12-22T10:31:00Z`. */
export async function extractTimestamp(pbf: string) {
  const text =
    await $`osmium fileinfo --no-progress -g header.option.osmosis_replication_timestamp ${pbf}`.text()
  return text.trim()
}
