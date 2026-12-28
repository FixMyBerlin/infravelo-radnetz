import type { OsmTags } from '../lib/opl.ts'

/** What shows in OSM that a mapper checked the speed of a way. */
export type Evidence = 'mapillary' | 'infra3d' | 'check_date'

const signImage = /^source:traffic_sign(?::(?:forward|backward))?:mapillary$/
const speedSource = /^source:maxspeed(?::(?:forward|backward))?$/

/**
 * Evidence that is new since `old`, the way before the list began: the image of the sign on Mapillary
 * (`source:traffic_sign:mapillary`), infra3D with the date of the image (`source:maxspeed=infra3D 2025-08`), or the
 * date of the image that was looked at (`check_date:maxspeed`). Older tags do not count: they were there when the way
 * became a task. A placeholder that was left in (`YYYY-MM`) does not count either.
 */
export function newEvidence(tags: OsmTags, old: OsmTags | undefined): Evidence | null {
  const added = Object.entries(tags).filter(([key, value]) => old?.[key] !== value)
  if (added.some(([key]) => signImage.test(key))) return 'mapillary'
  if (added.some(([key, value]) => speedSource.test(key) && /infra3d.*20\d\d/i.test(value))) {
    return 'infra3d'
  }
  return added.some(([key, value]) => key === 'check_date:maxspeed' && /^20\d\d/.test(value))
    ? 'check_date'
    : null
}
