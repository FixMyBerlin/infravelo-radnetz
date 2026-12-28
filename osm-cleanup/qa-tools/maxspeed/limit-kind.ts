import type { OsmTags } from '../lib/opl.ts'

// The kind of a speed limit, by the rules of Maid (its ADR 0036, `packages/maxspeed`, `module-traffic-sign-zones`):
// `maxspeed:type` names the rule that sets the limit on the way (`sign`, `DE:zone30`, `DE:urban`). `source:maxspeed` is
// for the source; a kind of limit that stands there moves, free text stays. `zone:maxspeed` is only needed for the
// exception: a sign with another speed inside a zone. Tags that contradict each other are a question for the mapper.

export const limitKeys = ['maxspeed', 'maxspeed:type', 'source:maxspeed', 'zone:maxspeed'] as const
export type LimitTags = Partial<Record<(typeof limitKeys)[number], string>>

/** The speed tags of a way that has more than `maxspeed`; undefined for the others. */
export function limitTags(tags: OsmTags): LimitTags | undefined {
  const found = Object.fromEntries(
    limitKeys.flatMap((key) => (tags[key] === undefined ? [] : [[key, tags[key]]])),
  )
  return Object.keys(found).some((key) => key !== 'maxspeed') ? found : undefined
}

const kindPattern = /^(?:sign|DE:\S+)$/i

/** Whether a value of `source:maxspeed` names kinds of limit only, also two of them (`sign;DE:urban`). */
function namesKind(value: string | undefined): value is string {
  return value !== undefined && value.split(';').every((part) => kindPattern.test(part.trim()))
}

/** A kind of limit as `maxspeed:type` writes it: `DE:zone:30` becomes `DE:zone30`. */
function kindOf(value: string | undefined) {
  if (value === undefined || !kindPattern.test(value.trim())) return undefined
  const kind = value.trim()
  if (/^sign$/i.test(kind)) return 'sign'
  return `DE:${kind.slice(3)}`.replace(/^DE:zone:?(\d+)$/i, 'DE:zone$1')
}

/** The speed a kind of limit stands for; undefined for `sign` and kinds we do not know. */
function speedOfKind(kind: string) {
  const zone = /^DE:zone(\d+)$/.exec(kind)
  if (zone) return zone[1]
  return { 'DE:urban': '50', 'DE:rural': '100', 'DE:bicycle_road': '30' }[kind]
}

/** A sign holds with every speed; another kind only with its own. */
function fits(kind: string, speed: string | undefined) {
  return kind === 'sign' || (speed !== undefined && speedOfKind(kind) === speed)
}

function zoneSpeed(tags: LimitTags) {
  return /^(?:DE:)?(?:zone:?)?(\d+)$/i.exec(tags['zone:maxspeed'] ?? '')?.[1]
}

export type LimitChange = { set: LimitTags; remove: (typeof limitKeys)[number][] }

/** Whether the tags of a way say different things about its limit. */
export function limitConflict(tags: LimitTags) {
  const { maxspeed } = tags
  const type = kindOf(tags['maxspeed:type'])
  const source = namesKind(tags['source:maxspeed']) ? tags['source:maxspeed'] : undefined
  const sourceKind = kindOf(source)
  // Two kinds at once, or one that names no speed (`DE:zone`)
  if (source !== undefined && sourceKind === undefined) return true
  for (const kind of [type, sourceKind]) {
    if (kind !== undefined && maxspeed !== undefined && !fits(kind, maxspeed)) return true
  }
  // `sign` next to a zone says nothing new: a zone has a sign. The other way round it may be an exception.
  if (type !== undefined && sourceKind !== undefined && type !== sourceKind) {
    if (!(sourceKind === 'sign' && type.startsWith('DE:zone'))) return true
  }
  const zone = zoneSpeed(tags)
  return (
    zone !== undefined &&
    maxspeed !== undefined &&
    zone !== maxspeed &&
    (type ?? sourceKind) !== 'sign'
  )
}

/**
 * The change that frees `source:maxspeed` where OSM is right: the kind of limit moves to `maxspeed:type`, or only goes
 * when it stands there already. Null when `source:maxspeed` names no kind or the tags contradict each other.
 */
export function moveLimitKind(tags: LimitTags): LimitChange | null {
  if (!namesKind(tags['source:maxspeed']) || limitConflict(tags)) return null
  const kind = kindOf(tags['source:maxspeed'])!
  return {
    set: tags['maxspeed:type'] === undefined ? { 'maxspeed:type': kind } : {},
    remove: ['source:maxspeed'],
  }
}

/**
 * The tags about the kind of limit when the way gets another speed. `backed` is the kind that images or the law back;
 * without one a tagged kind stays as far as it fits the new speed. `exception`: `zone:maxspeed` names another speed and
 * stays, which is only right for a sign inside that zone.
 */
export function limitForSpeed(tags: LimitTags, speed: string, backed: string | undefined) {
  const tagged = [tags['maxspeed:type'], tags['source:maxspeed']].map(kindOf)
  const kind = backed ?? tagged.find((each) => each !== undefined && fits(each, speed))
  const change: LimitChange = { set: {}, remove: [] }
  if (kind !== undefined) {
    if (backed !== undefined || kind !== tags['maxspeed:type']) change.set['maxspeed:type'] = kind
  } else if (tags['maxspeed:type'] !== undefined) change.remove.push('maxspeed:type')
  if (namesKind(tags['source:maxspeed'])) change.remove.push('source:maxspeed')
  const zone = zoneSpeed(tags)
  const otherZone = zone !== undefined && zone !== speed
  const exception = otherZone && (kind === undefined || kind === 'sign')
  if (otherZone && !exception) change.remove.push('zone:maxspeed')
  return { ...change, exception }
}
