import type { OsmTags } from '../lib/opl.ts'

// The permanent speed of a street from its raw OSM tags, as TILDA derived it until 2026-12-07 (tilda-geo
// 15bf04ada, `processing/topics/roads_bikelanes/maxspeed/`). Since then the export's `maxspeed` is the day
// speed on workdays and the raw values are gone, so the comparison reads the tags itself.

const typeByValue: Record<string, number> = {
  'DE:urban': 50,
  'DE:rural': 100,
  'DE:zone50': 50,
  'DE:zone:50': 50,
  'DE:50': 50,
  'DE:zone30': 30,
  'DE:zone:30': 30,
  'DE:30': 30,
  '30': 30,
  'DE:zone20': 20,
  'DE:zone:20': 20,
  'DE:20': 20,
  '20': 20,
  'DE:zone10': 10,
  'DE:zone:10': 10,
  'DE:10': 10,
  '10': 10,
  'DE:bicycle_road': 30,
  'DE:bicycle_zone': 30,
  'DE:living_street': 7,
  'DE:walk': 7,
}
/** Lowest priority first: a later key wins. */
const typeKeys = ['maxspeed', 'maxspeed:type', 'zone:maxspeed', 'source:maxspeed']

export type OsmSpeed = {
  maxspeed: number | null
  maxspeed_source: string | null
  osm_maxspeed_forward: string | null
  osm_maxspeed_backward: string | null
  osm_maxspeed_conditional: string | null
}

function permanentSpeed(tags: OsmTags): { speed: number; source: string } | null {
  let best: { speed: number; source: string } | null = null
  for (const key of ['maxspeed:forward', 'maxspeed:backward', 'maxspeed']) {
    const value = tags[key]
    if (value === undefined) continue
    const speed = value === 'walk' ? 7 : value.trim() === '' ? Number.NaN : Number(value)
    if (Number.isFinite(speed) && (best === null || speed > best.speed)) {
      best = { speed, source: `${key}_tag` }
    }
  }
  if (best) return best

  let type: string | null = null
  for (const key of typeKeys) if (typeByValue[tags[key] ?? ''] !== undefined) type = tags[key]!
  if (type !== null) {
    const source = type === 'DE:urban' || type === 'DE:rural' ? 'urban_rural' : 'zone'
    return { speed: typeByValue[type]!, source }
  }

  if (tags.bicycle_road === 'yes' || tags.traffic_sign?.startsWith('DE:244')) {
    return { speed: 30, source: 'inferred_from_bicycle_road' }
  }
  if (tags.highway === 'living_street' || tags.highway === 'pedestrian') {
    return { speed: 7, source: 'inferred_from_highway' }
  }
  return null
}

export function osmSpeed(tags: OsmTags): OsmSpeed {
  const permanent = permanentSpeed(tags)
  return {
    maxspeed: permanent?.speed ?? null,
    maxspeed_source: permanent?.source ?? null,
    osm_maxspeed_forward: tags['maxspeed:forward'] ?? null,
    osm_maxspeed_backward: tags['maxspeed:backward'] ?? null,
    osm_maxspeed_conditional: tags['maxspeed:conditional'] ?? null,
  }
}
