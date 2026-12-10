import type { PointComparison, PointInput } from './compare.ts'
import { conditionSpeeds } from './conditions.ts'
import { maxspeedStatus } from './params.ts'

export type Classified = {
  /** Final status. */
  status: string
  /** Why the point is not a plain match or an error, in German for the output; null otherwise. */
  erfassung: string | null
}

export const erfassungReason = {
  perDirection: 'Senat und OSM stimmen nur in einer Richtung überein (maxspeed:forward/backward)',
  osmPermanentSenatTimed:
    'OSM führt als Dauerwert, was der Senat nur zeitlich anordnet (maxspeed:conditional)',
  osmTimedSenatPermanent:
    'OSM führt nur zeitlich, was der Senat dauerhaft anordnet (maxspeed:conditional)',
} as const

const overlaps = (a: number[], b: number[]) => a.some((value) => b.includes(value))
const sameValues = (a: number[], b: number[]) =>
  a.length === b.length && a.every((value) => b.includes(value))

/**
 * One direction agrees, the other one does not: OSM and the Senate share a value, but at least one of
 * them has more than one value (the Senate a value per direction, or OSM `maxspeed:forward/backward`)
 * and the two sets are not the same. The plain comparison counts such a point as the same.
 */
export function agreesInOneDirectionOnly(osmValues: number[], senatSet: number[]) {
  if (!overlaps(osmValues, senatSet)) return false
  const directional = osmValues.length >= 2 || senatSet.length >= 2
  return directional && !sameValues(osmValues, senatSet)
}

/**
 * The deviation only comes from how OSM records the value: the value OSM states permanently is a timed
 * Senate value, or the value OSM states only as `maxspeed:conditional` is a permanent Senate value.
 */
export function timeLimitedReason(
  osmValues: number[],
  osmConditional: string | null,
  senatSet: number[],
  senatConditional: string | null,
) {
  if (overlaps(osmValues, conditionSpeeds(senatConditional)))
    return erfassungReason.osmPermanentSenatTimed
  if (overlaps(conditionSpeeds(osmConditional), senatSet))
    return erfassungReason.osmTimedSenatPermanent
  return null
}

/**
 * Refines the plain status. Only `gleich` and `abweichend` are looked at:
 * - `gleich` with a match in one direction only becomes `richtungsbezogen`,
 * - `abweichend` that comes from `maxspeed:conditional` becomes `zeitlich_begrenzt`.
 * Both are not errors and stay out of the check list.
 */
export function classifyDeviation(input: PointInput, comparison: PointComparison): Classified {
  const { basisStatus, osmValues, senatSet } = comparison
  if (basisStatus === maxspeedStatus.same && agreesInOneDirectionOnly(osmValues, senatSet)) {
    return { status: maxspeedStatus.perDirection, erfassung: erfassungReason.perDirection }
  }
  if (basisStatus === maxspeedStatus.differs) {
    const reason = timeLimitedReason(
      osmValues,
      input.conditional,
      senatSet,
      comparison.senatBedingung,
    )
    if (reason) return { status: maxspeedStatus.timeLimited, erfassung: reason }
  }
  return { status: basisStatus, erfassung: null }
}
