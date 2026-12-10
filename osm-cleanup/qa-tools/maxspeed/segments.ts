import { params } from './params.ts'

/** A point with everything the sections need. */
export type PointRow = {
  ptId: number
  /** Index of the OSM way piece the point lies on. */
  part: number
  /** Metres from the start of the piece. */
  dist: number
  status: string
  osmMaxspeed: number | null
  senatMaxspeed: number | null
  attributes: Record<string, unknown>
}

export type SegmentRow = {
  seg: number
  part: number
  von: number
  bis: number
  punkte: number
  status: string
  attributes: Record<string, unknown>
}

/** Same key: same status and same pair of values (null prints as "null"). */
const segmentKey = (point: PointRow) =>
  `${point.status}|${point.osmMaxspeed}|${point.senatMaxspeed}`

/**
 * Joins consecutive points of one way piece with the same status and values into a section.
 * A gap of more than 1.5 steps starts a new section. Attributes come from the first point.
 */
export function buildSegments(points: PointRow[], statuses: readonly string[]): SegmentRow[] {
  const selected = points
    .filter((point) => statuses.includes(point.status))
    .sort((a, b) => a.part - b.part || a.dist - b.dist)
  const segments: SegmentRow[] = []
  let previous: PointRow | undefined
  for (const point of selected) {
    const startsNew =
      !previous ||
      point.part !== previous.part ||
      segmentKey(point) !== segmentKey(previous) ||
      point.dist - previous.dist > params.stepM * 1.5
    if (startsNew) {
      segments.push({
        seg: segments.length,
        part: point.part,
        von: point.dist,
        bis: point.dist,
        punkte: 1,
        status: point.status,
        attributes: point.attributes,
      })
    } else {
      const last = segments.at(-1)!
      last.bis = point.dist
      last.punkte += 1
    }
    previous = point
  }
  return segments
}

/** Median of the numbers; null for none. */
export function median(values: number[]) {
  if (values.length === 0) return null
  const sorted = values.toSorted((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 === 1 ? sorted[middle]! : (sorted[middle - 1]! + sorted[middle]!) / 2
}
