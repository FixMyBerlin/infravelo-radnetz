import {
  conditionStatus,
  normCondition,
  senatCondition,
  type ConditionStatus,
} from './conditions.ts'
import { maxspeedStatus, params } from './params.ts'
import { normSpeed, osmAlternatives } from './speed.ts'

/** One Senate line that lies at a point (parallel, near the Detailnetz edge). */
export type SenatLine = {
  wert_ves: number
  zeit_t: string | null
  tag_t: string | null
  dann_t: string | null
  durch_t: string | null
  gisid: number
}

/** What is known at one point of an OSM way. */
export type PointInput = {
  /** Detailnetz edge at the point, null when there is none within reach. */
  elementNr: string | null
  maxspeed: number | null
  forward: string | null
  backward: string | null
  conditional: string | null
  senatLines: SenatLine[]
}

export type PointComparison = {
  /** Status by the plain rule: same, differs, OSM value missing, no Detailnetz edge. */
  basisStatus: string
  osmMaxspeed: number | null
  senatMaxspeed: number | null
  senatQuelle: 'angeordnet' | 'implizit_50' | null
  /** Permanent Senate values at the point, sorted. */
  senatValues: number[]
  /** The values the Senate stands for at the point: the permanent ones, or 50 on an edge without a line. */
  senatSet: number[]
  /** Values OSM states: `maxspeed` and the directional values. */
  osmValues: number[]
  senatGrund: string | null
  senatGisid: string | null
  osmBedingung: string | null
  senatBedingung: string | null
  bedingungStatus: ConditionStatus | null
  diffKmh: number | null
}

const unique = <T>(values: T[]) => [...new Set(values)]
const numeric = (a: number, b: number) => a - b

/**
 * Compares the OSM value with the Senate value at one point.
 * The Senate lists only exceptions from 50: a Detailnetz edge without a permanent line means 50.
 * OSM counts as the same when `maxspeed` or a directional value equals a Senate value.
 */
export function comparePoint(point: PointInput): PointComparison {
  const onDetailnetz = point.elementNr !== null
  const permanent = point.senatLines.filter((line) => senatCondition(line) === null)
  const conditional = point.senatLines.filter((line) => senatCondition(line) !== null)

  const senatValues = unique(permanent.map((line) => normSpeed(line.wert_ves)!)).sort(numeric)
  const senatQuelle = !onDetailnetz ? null : senatValues.length > 0 ? 'angeordnet' : 'implizit_50'
  const senatSet =
    senatValues.length > 0
      ? new Set(senatValues)
      : senatQuelle === 'implizit_50'
        ? new Set([params.defaultSpeed])
        : new Set<number>()
  const senatMaxspeed =
    senatValues.length > 0
      ? Math.min(...senatValues)
      : senatQuelle === 'implizit_50'
        ? params.defaultSpeed
        : null

  const osmMaxspeed = normSpeed(point.maxspeed)
  const alternatives = osmAlternatives(point)
  let basisStatus: string = maxspeedStatus.differs
  if (!onDetailnetz) basisStatus = maxspeedStatus.noDetailnetz
  else if (osmMaxspeed === null) basisStatus = maxspeedStatus.osmMissing
  else if ([...alternatives].some((value) => senatSet.has(value))) basisStatus = maxspeedStatus.same

  const osmBedingung = normCondition(point.conditional)
  const senatBedingungs = unique(conditional.map((line) => senatCondition(line)!)).sort()
  const senatBedingung = senatBedingungs.length > 0 ? senatBedingungs.join('; ') : null
  const grund = unique(
    permanent.map((line) => line.durch_t).filter((value) => value !== null),
  ).sort()
  const gisid = unique(permanent.map((line) => line.gisid)).sort(numeric)

  return {
    basisStatus,
    osmMaxspeed,
    senatMaxspeed,
    senatQuelle,
    senatValues,
    senatSet: [...senatSet].sort(numeric),
    osmValues: [...alternatives].sort(numeric),
    senatGrund: grund.length > 0 ? grund.join('; ') : null,
    senatGisid: gisid.length > 0 ? gisid.join(';') : null,
    osmBedingung,
    senatBedingung,
    bedingungStatus: onDetailnetz ? conditionStatus(osmBedingung, senatBedingung) : null,
    diffKmh: osmMaxspeed !== null && senatMaxspeed !== null ? osmMaxspeed - senatMaxspeed : null,
  }
}
