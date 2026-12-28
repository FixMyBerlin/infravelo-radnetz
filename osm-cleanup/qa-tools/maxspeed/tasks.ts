import { readdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, log, today } from '../lib/cli.ts'
import { openDb, query, sqlString } from '../lib/db.ts'
import { districtNames, loadDistricts } from '../lib/districts.ts'
import { estimate, estimateLine, type EstimateKind } from '../lib/estimate.ts'
import { wideRoadMaxDistanceM } from '../lib/image-selection.ts'
import {
  imageIdsFromColumn,
  maidFile,
  maxImages,
  monthYear,
  roundCoordinates,
  type MaidOption,
  type MaidTask,
} from '../lib/maid.ts'
import { featureImages, type ImageRef } from '../lib/mapillary-images.ts'
import { districtRing, packageName } from '../lib/packages.ts'
import { radnetzFiles, radnetzPath, toolsRoot } from '../lib/paths.ts'
import { writeJson } from '../lib/sql.ts'
import {
  imageBands,
  imagesForWays,
  lineFromGeometry,
  type WayImages as NearbyImages,
  type WayQuery,
} from '../lib/way-images.ts'
import { isOsmCondition } from './conditions.ts'
import { currentFiles, currentOsm } from './current.ts'
import {
  limitConflict,
  limitForSpeed,
  limitKeys,
  moveLimitKind,
  type LimitTags,
} from './limit-kind.ts'
import { params } from './params.ts'
import { readReviews, type Review } from './reviews.ts'

// Maid task list "Tempo prüfen" for the Radvorrangnetz: ways where OSM and the Senate differ in
// maxspeed or maxspeed:conditional on carriageways in mixed traffic. README: osm-cleanup/maxspeed-2026-12/README.md

const dataDir = join(import.meta.dir, 'data')
const outputDir = join(dataDir, 'output')
export const listId = 'rvn-maxspeed-2026-12'
/**
 * Districts of packages 1 to 4, cut on 2026-12-22 into about 10 hours each. Fixed since then: Maid keeps the progress
 * in the browser by list id and task id, so a task that changes its list would be open again.
 */
export const packageDistricts = [
  ['09', '10', '11'],
  ['02', '01'],
  ['03', '12', '05'],
  ['04', '06', '07', '08'],
]
/** The lists are committed next to their README, one per package. */
export const listDir = join(toolsRoot, '..', 'maxspeed-2026-12', 'maid')
export function packageListId(number: number) {
  return `${listId}-${number}`
}

/** Packages the mapper has finished: their files stay as they were published. */
export const closedPackages = [1, 2]
/** Collects what a finished package leaves open, run after run: ways without evidence and new ways. */
export const recheckPackage = packageDistricts.length + 1

/** Way id to package number, from the lists as they are published. */
export function publishedPackages(lists: { number: number; osm: string[] }[]) {
  return new Map(
    lists.flatMap(({ number, osm }) => osm.map((id) => [Number(id.replace('way/', '')), number])),
  )
}

/** Ways that were a task in a finished package. */
export function returnedWays(lists: { number: number; osm: string[] }[]) {
  const closed = lists.filter(({ number }) => closedPackages.includes(number))
  return new Set(closed.flatMap(({ osm }) => osm.map((id) => Number(id.replace('way/', '')))))
}

/**
 * A published way stays in its list, also when its district changes; a new way goes to the list of its district. What
 * belongs to a finished package goes to the recheck package.
 */
export function packageOf(wayId: number, district: string, published: Map<number, number>) {
  const number =
    published.get(wayId) ?? packageDistricts.findIndex((pack) => pack.includes(district)) + 1
  if (number < 1) throw new Error(`way ${wayId}: no package for district "${district}"`)
  return closedPackages.includes(number) ? recheckPackage : number
}

async function readPublishedPackages() {
  const names = await readdir(listDir)
  const lists = await Promise.all(
    [...packageDistricts.keys(), packageDistricts.length].map(async (index) => {
      const number = index + 1
      const name = `${packageListId(number)}.json`
      if (!names.includes(name)) return { number, osm: [] }
      const file = JSON.parse(await readFile(join(listDir, name), 'utf8')) as {
        features: { properties: { osm: string[] } }[]
      }
      return { number, osm: file.features.flatMap(({ properties }) => properties.osm) }
    }),
  )
  return { published: publishedPackages(lists), returned: returnedWays(lists) }
}
const statisticsFile = join(outputDir, `${listId}.statistik.json`)

// --- Ways in mixed traffic ---

/** `fuehr` of Datensatz B where cycling shares the carriageway with motor traffic. */
export const mixedTrafficPrefix = 'Mischverkehr mit motorisiertem Verkehr'

/**
 * District of each OSM way: the Bezirksnummer of Datensatz B that names the way over the most length.
 */
export function wayDistricts(
  segments: {
    tilda_id: string | null
    tilda_ids: string | null
    Bezirksnummer: string | null
    laenge: number | null
  }[],
) {
  const lengths = new Map<number, Map<string, number>>()
  for (const segment of segments) {
    if (!segment.Bezirksnummer) continue
    for (const id of new Set(wayIdsOf(`${segment.tilda_id ?? ''};${segment.tilda_ids ?? ''}`))) {
      const byDistrict = lengths.get(id) ?? new Map<string, number>()
      byDistrict.set(
        segment.Bezirksnummer,
        (byDistrict.get(segment.Bezirksnummer) ?? 0) + (segment.laenge ?? 0),
      )
      lengths.set(id, byDistrict)
    }
  }
  const districts = new Map<number, string>()
  for (const [id, byDistrict] of lengths) {
    const [best] = [...byDistrict].toSorted((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    if (best) districts.set(id, best[0])
  }
  return districts
}

/** OSM way ids of a `tilda_ids` list; `way/<id>/cycleway/<side>` names the road `<id>`. */
export function wayIdsOf(tildaIds: string | null) {
  return (tildaIds ?? '').split(';').flatMap((entry) => {
    const match = /^way\/(\d+)(?:\/|$)/.exec(entry.trim())
    return match ? [Number(match[1])] : []
  })
}

/**
 * OSM ways that a segment of Datensatz B in mixed traffic names (`tilda_id`, `tilda_ids`). Only there the
 * speed of the road is the speed cycling rides with. Bicycle roads (always 30), bus lanes and lanes are left out.
 */
export function mixedTrafficWays(
  segments: { fuehr: string | null; tilda_id: string | null; tilda_ids: string | null }[],
) {
  const ids = new Set<number>()
  for (const segment of segments) {
    if (!segment.fuehr?.startsWith(mixedTrafficPrefix)) continue
    for (const id of wayIdsOf(`${segment.tilda_id ?? ''};${segment.tilda_ids ?? ''}`)) ids.add(id)
  }
  return ids
}

// --- Timed values ---

/** Condition status of the comparison where OSM and the Senate do not agree on `maxspeed:conditional`. */
export const conditionMismatches = [
  'nur_senat',
  'nur_osm',
  'zeit_abweichend',
  'wert_abweichend',
] as const
export type ConditionMismatch = (typeof conditionMismatches)[number]

export type WayCondition = {
  osm: string | null
  senat: string | null
  /** null: both agree, or neither has a timed value */
  status: ConditionMismatch | null
}

/** Timed values of a way: the pair of OSM and Senate condition that the most points of the way have. */
export function wayCondition(
  points: { osm: string | null; senat: string | null; status: string | null }[],
): WayCondition {
  const counts = new Map<string, { point: (typeof points)[number]; n: number }>()
  for (const point of points) {
    const key = `${point.osm ?? ''}|${point.senat ?? ''}`
    const entry = counts.get(key) ?? { point, n: 0 }
    entry.n++
    counts.set(key, entry)
  }
  const best = [...counts.values()].toSorted((a, b) => b.n - a.n)[0]?.point
  if (!best) return { osm: null, senat: null, status: null }
  const status = (conditionMismatches as readonly string[]).includes(best.status ?? '')
    ? (best.status as ConditionMismatch)
    : null
  return { osm: best.osm, senat: best.senat, status }
}

// --- Time per task ---

// Measured in December 2026: the first 25 tasks took a little over an hour, about 2.6 minutes each. That is
// twice the first assumption (45, 90, 180, 60 s), so all kinds are doubled.
export const estimateKinds: EstimateKind[] = [
  { key: 'sign', label: 'Schild auf den Bildern', seconds: 90 },
  { key: 'search', label: 'Bilder ohne Schild durchsehen', seconds: 180 },
  { key: 'infra3d', label: 'ohne Bilder, infra3D', seconds: 360 },
  { key: 'living_street', label: 'Spielstraße prüfen', seconds: 120 },
]

/** Kind of work of a task for the time estimate. */
export function estimateKindOf(way: Way, images: Pick<WayImages, 'ids' | 'signImageCount'>) {
  if (osmValueKind(way) === 'living_street' && way.speedDiffers !== false) return 'living_street'
  if (images.ids.length === 0) return 'infra3d'
  if (way.verdict !== 'keine_schilder' && images.signImageCount > 0) return 'sign'
  return 'search'
}

// --- Sections to ways ---

export type Verdict =
  | 'stuetzt_senat'
  | 'beide_werte'
  | 'anderer_wert'
  | 'stuetzt_osm'
  | 'keine_schilder'
/** Order of the list: ways with a sign verdict first. */
export const verdictOrder: Verdict[] = [
  'stuetzt_senat',
  'beide_werte',
  'anderer_wert',
  'stuetzt_osm',
  'keine_schilder',
]

export type Section = {
  osmId: number
  name: string | null
  osmSpeed: number | null
  senatSpeed: number
  senatOrdered: boolean
  senatReason: string | null
  senatCondition: string | null
  mainRoad: boolean
  /** TILDA `maxspeed_source`: where the OSM value comes from (null without a value) */
  osmSource: string | null
  /** Median distance (m) of the way's points to the Detailnetz edge they matched */
  medianDistanceM: number | null
  /** Detailnetz `element_nr` the section matched */
  elementNr?: string | null
  verdict: Verdict
  /** Sign list as in the QA output, e.g. "30 ×1; 50 ×2" */
  signs: string | null
  /** Mapillary map feature ids (signs), newest first */
  featureIds: string[]
  lastSeen: string | null
  lengthM: number
}

export type Way = {
  osmId: number
  name: string | null
  osmSpeed: number | null
  senatSpeed: number
  senatOrdered: boolean
  senatReason: string | null
  senatCondition: string | null
  mainRoad: boolean
  osmSource: string | null
  medianDistanceM: number | null
  /** Raw `maxspeed:forward` and `maxspeed:backward` of the way (from the TILDA roads export) */
  osmForward?: string | null
  osmBackward?: string | null
  verdict: Verdict
  signs: string | null
  featureIds: string[]
  lengthM: number
  /** Value pairs of other sections of the same way, longest first (empty when all sections agree) */
  otherPairs: { osmSpeed: number | null; senatSpeed: number; lengthM: number }[]
  /** false: only the timed values differ, `maxspeed` agrees with the Senate */
  speedDiffers?: boolean
  /** Timed values of OSM and the Senate */
  condition?: WayCondition
  /** Speed tags in OSM, when there are more than `maxspeed` */
  limit?: LimitTags
}

/** Merges sections of signs lists: "30 ×1; 50 ×2" and "30 ×2" give "30 ×3; 50 ×2". */
export function mergeSigns(lists: (string | null)[]) {
  const counts = new Map<string, number>()
  for (const list of lists) {
    for (const part of (list ?? '').split(';')) {
      const match = /^\s*(.+?) ×(\d+)\s*$/.exec(part)
      if (match) counts.set(match[1]!, (counts.get(match[1]!) ?? 0) + Number(match[2]))
    }
  }
  if (counts.size === 0) return null
  return [...counts]
    .toSorted((a, b) => b[1] - a[1])
    .map(([label, count]) => `${label} ×${count}`)
    .join('; ')
}

/**
 * One way from all its sections. When the value pairs differ between sections, the pair with the most
 * length counts (and the others are kept in `otherPairs`); verdict and signs come from that pair's sections.
 */
export function mergeSections(sections: Section[]): Way {
  const byPair = new Map<string, Section[]>()
  for (const section of sections) {
    const key = `${section.osmSpeed ?? ''}|${section.senatSpeed}`
    byPair.set(key, [...(byPair.get(key) ?? []), section])
  }
  const pairs = [...byPair.values()]
    .map((group) => ({ group, lengthM: group.reduce((sum, section) => sum + section.lengthM, 0) }))
    .toSorted((a, b) => b.lengthM - a.lengthM)
  const best = pairs[0]
  if (!best) throw new Error('mergeSections needs at least one section')
  const first = best.group[0]!

  const verdictLength = new Map<Verdict, number>()
  for (const section of best.group) {
    verdictLength.set(section.verdict, (verdictLength.get(section.verdict) ?? 0) + section.lengthM)
  }
  const verdict = [...verdictLength].toSorted(
    (a, b) => b[1] - a[1] || verdictOrder.indexOf(a[0]) - verdictOrder.indexOf(b[0]),
  )[0]![0]

  // Newest sign features first: sections with the latest sighting first
  const featureIds = [
    ...new Set(
      best.group
        .toSorted((a, b) => (b.lastSeen ?? '').localeCompare(a.lastSeen ?? ''))
        .flatMap((section) => section.featureIds),
    ),
  ]
  return {
    osmId: first.osmId,
    name: first.name,
    osmSpeed: first.osmSpeed,
    senatSpeed: first.senatSpeed,
    senatOrdered: first.senatOrdered,
    senatReason: first.senatReason,
    senatCondition: best.group.find((section) => section.senatCondition)?.senatCondition ?? null,
    mainRoad: first.mainRoad,
    osmSource: first.osmSource,
    medianDistanceM: first.medianDistanceM,
    verdict,
    signs: mergeSigns(best.group.map((section) => section.signs)),
    featureIds,
    lengthM: best.lengthM,
    otherPairs: pairs.slice(1).map(({ group, lengthM }) => ({
      osmSpeed: group[0]!.osmSpeed,
      senatSpeed: group[0]!.senatSpeed,
      lengthM,
    })),
  }
}

// --- Images ---

export type SignFeature = {
  id: string
  tempo: number | null
  lastSeen: string
  /** A Zone 30 sign (`schild` "Zone 30"): backs `DE:zone30`, not `sign` */
  zone?: boolean
}

/** Up to `limit` sign features of a way: first one for the Senate value and one for the OSM value, then the newest. */
export function pickSignFeatures(
  features: SignFeature[],
  speeds: { osm: number | null; senat: number },
  limit = 6,
) {
  const newest = features.toSorted((a, b) => b.lastSeen.localeCompare(a.lastSeen))
  const picked: SignFeature[] = []
  for (const speed of [speeds.senat, speeds.osm]) {
    const feature = newest.find((candidate) => speed !== null && candidate.tempo === speed)
    if (feature && !picked.includes(feature)) picked.push(feature)
  }
  for (const feature of newest) {
    if (picked.length >= limit) break
    if (!picked.includes(feature)) picked.push(feature)
  }
  return picked
}

export type WayImages = {
  /** All image ids of the task: sign images newest first, then the other images of the way */
  ids: string[]
  /** Newest image per speed that a sign shows; an image of an ordinary sign before one of a Zone 30 sign */
  bySpeed: Map<number, string>
  /** Speeds of `bySpeed` where the image shows a Zone 30 sign (no ordinary sign for that speed) */
  zoneSpeeds?: ReadonlySet<number>
  /** Capture time (ms) of the newest sign image */
  newestSign: number | null
  signImageCount: number
}

/**
 * Images for a task. Sign images come from the images that saw the picked sign features: the newest
 * `perFeature` of each, taken round-robin, at most `maxSign` in all, newest first. Then the images found
 * near the way (`nearby`, already chosen and ordered), then the images the TILDA columns name for the
 * way, up to the limit of 20.
 */
export function collectImages(
  picked: SignFeature[],
  imagesOfFeature: Map<string, ImageRef[]>,
  tildaIds: string[],
  options: { perFeature?: number; maxSign?: number; limit?: number; nearby?: string[] } = {},
): WayImages {
  const { perFeature = 3, maxSign = 12, limit = maxImages, nearby = [] } = options
  const lists = picked.map((feature) => ({
    feature,
    images: (imagesOfFeature.get(feature.id) ?? []).toSorted(
      (a, b) => b.captured_at - a.captured_at,
    ),
  }))
  const sign: { id: string; capturedAt: number; tempo: number | null; zone: boolean }[] = []
  const seen = new Set<string>()
  for (let rank = 0; rank < perFeature && sign.length < maxSign; rank++) {
    for (const { feature, images } of lists) {
      const image = images[rank]
      if (!image || seen.has(image.id) || sign.length >= maxSign) continue
      seen.add(image.id)
      sign.push({
        id: image.id,
        capturedAt: image.captured_at,
        tempo: feature.tempo,
        zone: feature.zone === true,
      })
    }
  }
  sign.sort((a, b) => b.capturedAt - a.capturedAt)
  // An image of an ordinary sign backs `maxspeed:type=sign`; one of a Zone 30 sign only where there is no other
  const bySpeed = new Map<number, string>()
  for (const image of sign) {
    if (image.tempo !== null && !image.zone && !bySpeed.has(image.tempo)) {
      bySpeed.set(image.tempo, image.id)
    }
  }
  const zoneSpeeds = new Set<number>()
  for (const image of sign) {
    if (image.tempo !== null && image.zone && !bySpeed.has(image.tempo)) {
      bySpeed.set(image.tempo, image.id)
      zoneSpeeds.add(image.tempo)
    }
  }
  const ids = sign.map((image) => image.id)
  for (const id of [...nearby, ...tildaIds]) {
    if (ids.length >= limit) break
    if (!seen.has(id)) {
      seen.add(id)
      ids.push(id)
    }
  }
  return {
    ids: ids.slice(0, limit),
    bySpeed,
    zoneSpeeds,
    newestSign: sign[0]?.capturedAt ?? null,
    signImageCount: sign.length,
  }
}

// --- Text ---

/** 7 is walking speed (TILDA `maxspeed=walk`). */
export function speedTag(speed: number) {
  return speed === 7 ? 'walk' : String(speed)
}

export function speedText(speed: number) {
  return speed === 7 ? 'Schritttempo' : String(speed)
}

/**
 * Where the OSM value of the way sits, by TILDA `maxspeed_source`:
 * `tag` a plain `maxspeed`, `forward`/`backward` only a directional value, `zone` a zone or type tag
 * (`maxspeed:type`, `zone:maxspeed`, `source:maxspeed`), `living_street` derived from `highway=living_street`,
 * `missing` no value.
 */
export type OsmValueKind = 'tag' | 'forward' | 'backward' | 'zone' | 'living_street' | 'missing'

const kindBySource: Record<string, OsmValueKind> = {
  inferred_from_highway: 'living_street',
  zone: 'zone',
  'maxspeed:forward_tag': 'forward',
  'maxspeed:backward_tag': 'backward',
}

export function osmValueKind(way: Pick<Way, 'osmSpeed' | 'osmSource'>): OsmValueKind {
  if (way.osmSpeed === null) return 'missing'
  return kindBySource[way.osmSource ?? ''] ?? 'tag'
}

/** Keys the options write: a way with only a directional value gets the directional tag, not a plain `maxspeed`. */
export function speedKeys(kind: OsmValueKind) {
  const suffix = kind === 'forward' ? ':forward' : kind === 'backward' ? ':backward' : ''
  return {
    maxspeed: `maxspeed${suffix}`,
  }
}

/** The sentence that says what OSM has and where the value comes from. */
export function osmValueText(way: Way) {
  if (way.osmSpeed === null) return 'In OSM fehlt `maxspeed` an diesem Weg.'
  const value = speedTag(way.osmSpeed)
  const kind = osmValueKind(way)
  if (kind === 'living_street') {
    return `In OSM steht kein \`maxspeed\`. Der Weg ist \`highway=living_street\`, daraus folgt ${speedText(way.osmSpeed)} (\`maxspeed=${value}\`).`
  }
  if (kind === 'zone') {
    return `In OSM steht kein \`maxspeed\`. Der Wert ${speedText(way.osmSpeed)} kommt aus einer Zonen-Angabe (\`maxspeed:type\`, \`zone:maxspeed\` oder \`source:maxspeed\`).`
  }
  if (kind === 'forward' || kind === 'backward') {
    const tags = [
      way.osmForward ? `\`maxspeed:forward=${way.osmForward}\`` : null,
      way.osmBackward ? `\`maxspeed:backward=${way.osmBackward}\`` : null,
    ].filter((tag) => tag !== null)
    const used = `maxspeed:${kind}`
    const named = tags.length > 0 ? tags.join(' und ') : `\`${used}=${value}\``
    return tags.length > 1
      ? `In OSM steht ${named}. Verglichen wurde der höchste Wert, \`${used}=${value}\`.`
      : `In OSM steht ${named}.`
  }
  return `In OSM steht \`maxspeed=${value}\`.`
}

const verdictText: Record<Verdict, (way: Way) => string> = {
  stuetzt_senat: (way) =>
    `Auf Mapillary-Bildern der letzten 24 Monate steht ein Schild mit ${speedText(way.senatSpeed)}. Das passt zum Senatswert.`,
  stuetzt_osm: (way) =>
    `Auf Mapillary-Bildern der letzten 24 Monate steht ein Schild mit ${speedText(way.osmSpeed ?? 0)}. Das passt zum OSM-Wert.`,
  beide_werte: () =>
    'Auf Mapillary-Bildern der letzten 24 Monate stehen Schilder für beide Werte. Vielleicht gelten sie in verschiedenen Abschnitten oder Richtungen.',
  anderer_wert: (way) =>
    way.osmSpeed === null
      ? 'Auf Mapillary-Bildern der letzten 24 Monate steht ein Schild mit einem anderen Wert als dem des Senats.'
      : 'Auf Mapillary-Bildern der letzten 24 Monate steht ein Schild mit einem dritten Wert, der weder zum OSM-Wert noch zum Senatswert passt.',
  keine_schilder: () =>
    'Auf Mapillary wurde in den letzten 24 Monaten kein Tempo-Schild in der Nähe gefunden. Das heißt nicht, dass es keins gibt.',
}

/**
 * How a mapper shows that OSM is right, on every way: Maid keeps "Erledigt" in the browser, so only a tag tells us
 * (`check-evidence.ts`). TILDA reads the image from `source:traffic_sign:mapillary`. `source:maxspeed` holds what was
 * looked at and when, like `source:width` ("Luftbild 2026"); the kind of limit (`sign`, `DE:zone30`) goes to
 * `maxspeed:type`. `YYYY-MM` is a placeholder: only the mapper sees the date of the image. The list names no image,
 * because the one it would name is often not the best.
 */
export function evidenceText(limit: LimitTags | undefined) {
  const lines = [
    '**Beleg:** Jeder geprüfte Weg braucht einen, auch mitten in einer Zone. Einer davon reicht. Ersetze `YYYY-MM` durch Jahr und Monat des Bildes, nicht der Bearbeitung:',
    '- Schild auf Mapillary: das beste Bild in der App als `source:traffic_sign:mapillary` übernehmen',
    '- Schild in infra3D: [copyable "source:maxspeed=infra3D YYYY-MM"]',
    '- An diesem Weg steht kein eigenes Schild: [copyable "check_date:maxspeed=YYYY-MM"]',
  ]
  if (limit && limitConflict(limit)) {
    const tags = limitKeys.flatMap((key) => (limit[key] ? [`\`${key}=${limit[key]}\``] : []))
    lines.push(
      '',
      `**Achtung, die Tags widersprechen sich:** ${tags.join(', ')}. Stelle sie von Hand richtig, wenn du den OSM-Wert behältst: \`maxspeed:type\` nennt die Regel auf dem Weg (\`sign\`, \`DE:zone30\` oder \`DE:urban\`), \`source:maxspeed\` nur die Quelle. \`zone:maxspeed\` braucht es nur, wenn mitten in einer Zone ein eigenes Schild mit anderem Tempo steht.`,
    )
  } else if (limit && moveLimitKind(limit)) {
    lines.push(
      '',
      `In \`source:maxspeed\` steht hier noch die Art des Limits (\`${limit['source:maxspeed']}\`). Stimmt OSM, wähle zuerst „${moveLabel}“ und trage danach den Beleg ein.`,
    )
  }
  return lines.join('\n')
}
const moveLabel = 'OSM stimmt: Art des Limits verschieben'
const addEvidence = 'trage einen Beleg ein (siehe unten)'
const addImageText =
  'übernimm in der App das Bild, auf dem das Schild am besten zu sehen ist, als `source:traffic_sign:mapillary`'

/** What to do. */
function todoText(way: Way) {
  if (osmValueKind(way) === 'living_street') {
    return 'Dieser Weg ist in OSM als Spielstraße (`highway=living_street`) eingetragen, deshalb gilt dort Schritttempo. Prüfe, ob der Straßentyp stimmt: Steht dort das Zeichen „Verkehrsberuhigter Bereich“? Wenn nicht, ändere `highway` von Hand. Diese Aufgabe hat keine Antwort, die `maxspeed` setzt. Ist der Straßentyp richtig, trage einen Beleg ein (siehe unten) und wähle „Erledigt“.'
  }
  const keep = `lass den Wert stehen, ${addEvidence} und wähle „Erledigt“`
  switch (way.verdict) {
    case 'stuetzt_senat':
      return 'Schau dir das Schild auf den Bildern an. Prüfe, ob es zu diesem Weg gehört und in Fahrtrichtung steht. Wenn ja, wähle „Senat stimmt“.'
    case 'stuetzt_osm':
      return `Schau dir das Schild auf den Bildern an. Prüfe, ob es zu diesem Weg gehört und in Fahrtrichtung steht. Wenn ja, ${keep}.`
    case 'beide_werte':
      return 'Schau dir die Schilder auf den Bildern an und prüfe, welches für diesen Weg gilt. Gelten beide in verschiedenen Abschnitten, teile den Weg in OSM, trage die Werte von Hand ein und wähle „Erledigt“.'
    case 'anderer_wert':
      return 'Schau dir das Schild auf den Bildern an. Wenn es für diesen Weg gilt, trage den Wert von Hand ein und wähle „Erledigt“. Sonst wähle „Ignorieren“.'
    case 'keine_schilder':
      return `Schau in infra3D nach oder suche ältere Mapillary-Bilder. Findest du ein Schild, wähle die passende Antwort. Findest du nichts, wähle „Ignorieren“.`
  }
}

/** The sentence on the timed values, or null when OSM and the Senate agree on them. */
export function conditionText(condition: WayCondition | undefined) {
  if (!condition?.status) return null
  const osm = `\`maxspeed:conditional=${condition.osm}\``
  const senat = `\`${condition.senat}\``
  switch (condition.status) {
    case 'nur_senat':
      return `**Zeitlicher Wert:** In OSM fehlt er. Der Senat ordnet zusätzlich ${senat} an.`
    case 'nur_osm':
      return `**Zeitlicher Wert:** In OSM steht ${osm}. Der Senat hat dort keinen zeitlichen Wert.`
    case 'zeit_abweichend':
    case 'wert_abweichend':
      return `**Zeitlicher Wert:** In OSM steht ${osm}, der Senat ordnet ${senat} an.`
  }
}

const conditionTodo =
  'Suche auf den Bildern das Tempo-Schild mit Zusatzzeichen (zum Beispiel „Mo–Fr 7–17 h“ oder „22–6 h“). Die Schilderprüfung erkennt Zusatzzeichen nicht, deshalb gibt es dazu keinen Befund.'

/** Description of a task. */
export function describeTask(way: Way, images: WayImages, pairLengthM: number) {
  const missing = way.osmSpeed === null
  const speedDiffers = way.speedDiffers !== false
  const lines: string[] = []
  const senatPart = way.senatOrdered
    ? `Der Senat hat dort **${speedText(way.senatSpeed)}** angeordnet${way.senatReason ? ` (${way.senatReason})` : ''}.`
    : `Der Senat hat dort ${way.condition?.senat ? 'dauerhaft ' : ''}nichts angeordnet, es gilt die Regelgeschwindigkeit **${speedText(way.senatSpeed)}**.`
  lines.push(
    speedDiffers
      ? `${osmValueText(way)} ${senatPart}`
      : `${osmValueText(way)} ${senatPart} Das dauerhafte Tempo passt also.`,
  )
  const timed = conditionText(way.condition)
  if (timed) lines.push(timed)
  lines.push('')
  if (speedDiffers) {
    lines.push(`**Mapillary:** ${verdictText[way.verdict](way)}`)
    if (way.signs) lines.push(`Gefundene Schilder: ${way.signs}.`)
    if (images.newestSign !== null) {
      lines.push(`Das neueste Bild mit Schild ist von ${monthYear(images.newestSign)}.`)
    }
  } else {
    lines.push(`**Mapillary:** ${conditionTodo}`)
  }
  if (way.otherPairs.length > 0) {
    const others = way.otherPairs
      .map(
        (pair) =>
          `OSM ${pair.osmSpeed === null ? 'fehlt' : speedText(pair.osmSpeed)}, Senat ${speedText(pair.senatSpeed)}`,
      )
      .join('; ')
    lines.push('')
    lines.push(
      `**Achtung:** Der Weg hat Abschnitte mit anderen Werten (${others}). Hier zählt das Wertepaar, das am längsten vorkommt: OSM ${missing ? 'fehlt' : speedText(way.osmSpeed!)}, Senat ${speedText(way.senatSpeed)}, zusammen ${Math.round(pairLengthM)} m.`,
    )
  }
  lines.push('')
  const options = buildOptions(way, images)
  if (!speedDiffers) {
    lines.push(`**Was zu tun ist:** ${timedTodo(way.condition, options)}`)
  } else {
    lines.push(`**Was zu tun ist:** ${todoText(way)}`)
    if (timed)
      lines.push(`Prüfe dabei auch den zeitlichen Wert. ${timedTodo(way.condition, options)}`)
  }
  if (
    speedDiffers &&
    !missing &&
    osmValueKind(way) !== 'living_street' &&
    way.verdict !== 'stuetzt_osm'
  ) {
    lines.push(
      `Stimmt der OSM-Wert, lass ihn stehen, ${addEvidence} und wähle „Erledigt“. Ist es unklar, wähle „Ignorieren“.`,
    )
  }
  if (images.ids.length === 0) {
    lines.push('Zu diesem Weg gibt es keine Mapillary-Bilder in der Liste. Nutze infra3D.')
  }
  lines.push('', evidenceText(osmValueKind(way) === 'living_street' ? undefined : way.limit))
  return lines.join('\n')
}

/** What to do about the timed values, by the options the task has. */
function timedTodo(condition: WayCondition | undefined, options: MaidOption[]) {
  const ids = new Set(options.map((option) => option.id))
  const parts: string[] = []
  if (ids.has('zeitlich-senat'))
    parts.push('Passt das Zusatzzeichen zum Senat, wähle „Zeitlich wie Senat“.')
  else if (condition?.senat)
    parts.push(
      'Der Wert des Senats lässt sich nicht genau als `maxspeed:conditional` schreiben; trage ihn bei Bedarf von Hand ein.',
    )
  if (ids.has('zeitlich-entfernen'))
    parts.push('Steht dort kein Zusatzzeichen mit Zeiten, wähle „Kein zeitlicher Wert“.')
  parts.push(
    'Stimmt OSM, trage einen Beleg ein (siehe unten) und wähle „Erledigt“; ist es unklar, „Ignorieren“.',
  )
  return parts.join(' ')
}

/** What backs the value of an option. */
type Backing =
  | { kind: 'sign'; image: string }
  | { kind: 'zone'; image: string }
  | { kind: 'urban' }
  | { kind: 'none' }

/**
 * `maxspeed:type` and image for a value, only as far as something backs it: an image of a sign with that
 * value (`sign`, or `DE:zone30` when only a Zone 30 sign shows it); the implicit 50 where the Senate ordered
 * nothing (`DE:urban`). Otherwise nothing: the mapper has to check the sign in infra3D or on site.
 */
export function backingOf(way: Way, images: WayImages, speed: number): Backing {
  const image = images.bySpeed.get(speed)
  if (image)
    return images.zoneSpeeds?.has(speed) ? { kind: 'zone', image } : { kind: 'sign', image }
  if (!way.senatOrdered && speed === way.senatSpeed && speed === params.defaultSpeed) {
    return { kind: 'urban' }
  }
  return { kind: 'none' }
}

const checkSignText =
  'Auf den Bildern ist kein Schild mit diesem Wert zu sehen. Prüfe das Schild in infra3D oder vor Ort, bevor du das wählst.'

/**
 * Options of a task. There is no `check_date`: Maid has no placeholder for the day the mapper answers, and the
 * day the list was made would be wrong. No option writes an image id: the mapper picks the image in Maid (see
 * `evidenceText`). So there is no "OSM stimmt" either, it would write nothing: the mapper marks the task done.
 */
export function buildOptions(way: Way, images: WayImages): MaidOption[] {
  const kind = osmValueKind(way)
  // A living street has no `maxspeed` to set: the way needs another `highway` or nothing
  if (kind === 'living_street') return []
  const options = way.speedDiffers === false ? [] : speedOptions(way, images, kind)
  options.push(...timedOptions(way.condition))
  const move = way.limit && moveLimitKind(way.limit)
  if (move) {
    const source = way.limit!['source:maxspeed']
    const type = move.set['maxspeed:type']
    options.push({
      id: 'art-verschieben',
      label: moveLabel,
      description: type
        ? `Verschiebt die Art des Limits: \`source:maxspeed=${source}\` wird zu \`maxspeed:type=${type}\`. Das Tempo bleibt. Trage den Beleg danach noch ein, auch wenn die Aufgabe dann schon „Erledigt“ ist.`
        : `Entfernt \`source:maxspeed=${source}\`, die Art steht schon in \`maxspeed:type\`. Das Tempo bleibt. Trage den Beleg danach noch ein, auch wenn die Aufgabe dann schon „Erledigt“ ist.`,
      ...(type ? { set: { 'maxspeed:type': type } } : {}),
      remove: move.remove,
    })
  }
  return options
}

/**
 * Options for the timed values: the Senate value where it has an exact OSM form, and removing an OSM value
 * the Senate does not have. "Senat stimmt" of the speed also writes the Senate's timed value then.
 */
export function timedOptions(condition: WayCondition | undefined): MaidOption[] {
  if (!condition?.status) return []
  const options: MaidOption[] = []
  if (condition.status !== 'nur_osm' && isOsmCondition(condition.senat)) {
    options.push({
      id: 'zeitlich-senat',
      label: `Zeitlich wie Senat: ${condition.senat}`,
      description: `Setzt \`maxspeed:conditional=${condition.senat}\`. \`maxspeed\` bleibt unverändert.`,
      set: { 'maxspeed:conditional': condition.senat! },
    })
  }
  if (condition.status === 'nur_osm') {
    options.push({
      id: 'zeitlich-entfernen',
      label: 'Kein zeitlicher Wert',
      description: `Entfernt \`maxspeed:conditional=${condition.osm}\`. Wähle das nur, wenn auf aktuellen Bildern kein Tempo-Schild mit Zusatzzeichen für Zeiten steht.`,
      remove: ['maxspeed:conditional'],
    })
  }
  return options
}

function speedOptions(way: Way, images: WayImages, kind: OsmValueKind): MaidOption[] {
  const keys = speedKeys(kind)
  const options: MaidOption[] = []

  const senat = backingOf(way, images, way.senatSpeed)
  const speed = speedTag(way.senatSpeed)
  const backed = { sign: 'sign', zone: `DE:zone${speed}`, urban: 'DE:urban', none: undefined }[
    senat.kind
  ]
  // The other keys speak for the whole way, so a value of one direction leaves them alone
  const oneWay = kind === 'forward' || kind === 'backward'
  const limit = oneWay ? null : limitForSpeed(way.limit ?? {}, speed, backed)
  const senatTags: Record<string, string> = { [keys.maxspeed]: speed, ...limit?.set }
  const type = limit?.set['maxspeed:type']
  let senatText = `Setzt \`${keys.maxspeed}=${speed}\`${type ? ` und \`maxspeed:type=${type}\`` : ''}.`
  if (senat.kind === 'sign') {
    senatText += ` Das Bild ${senat.image} zeigt das Schild; ${addImageText}.`
  } else if (senat.kind === 'zone') {
    senatText += ` Auf dem Bild ${senat.image} ist das Schild der Zone ${speed} zu sehen; ${addImageText}.`
  } else if (senat.kind === 'urban') {
    senatText += ' Der Senat hat nichts angeordnet, es gilt die Regelgeschwindigkeit innerorts.'
  } else {
    senatText += ` ${checkSignText}`
  }
  for (const key of limit?.remove ?? []) {
    const reason =
      key === 'source:maxspeed'
        ? 'die Art des Limits gehört in `maxspeed:type`'
        : 'das passt nicht zum neuen Tempo'
    senatText += ` Entfernt \`${key}=${way.limit![key]}\`: ${reason}.`
  }
  if (limit?.exception) {
    senatText += ` \`zone:maxspeed=${way.limit!['zone:maxspeed']}\` bleibt stehen: Das ist nur richtig, wenn hier mitten in der Zone ein eigenes Schild steht. Sonst entferne es von Hand.`
  }
  const condition = way.condition
  if (condition?.status && condition.status !== 'nur_osm' && isOsmCondition(condition.senat)) {
    senatTags['maxspeed:conditional'] = condition.senat!
    senatText += ` Setzt außerdem den zeitlichen Wert des Senats, \`maxspeed:conditional=${condition.senat}\`.`
  }
  options.push({
    id: 'senat-stimmt',
    label: `Senat stimmt: ${speedText(way.senatSpeed)}`,
    description: senatText,
    set: senatTags,
    ...(limit?.remove.length ? { remove: limit.remove } : {}),
  })

  return options
}

// --- List ---

/** Header of the list. */
export function listHeader(number: number, count: number, districts: string) {
  return {
    list_id: packageListId(number),
    title:
      number === recheckPackage
        ? `Tempo prüfen im Radvorrangnetz, Paket ${number}: Nachprüfung`
        : `Tempo prüfen im Radvorrangnetz, Paket ${number} von ${count}`,
    description:
      `Straßen im Radvorrangnetz, auf denen der Radverkehr im Mischverkehr mit dem Autoverkehr fährt und bei denen OSM und die Tempolimits des Senats voneinander abweichen: beim dauerhaften Tempo (\`maxspeed\`) oder beim zeitlichen (\`maxspeed:conditional\`). Bezirke: ${districts}. ` +
      'Schau dir die Mapillary-Bilder an und wähle, welcher Wert stimmt. Ist es unklar, wähle „Ignorieren“: diese Stellen prüfen wir vor Ort. Stimmt OSM, trage einen Beleg ein, wie in der Aufgabe beschrieben. ' +
      'Mapillary-Bilder: CC BY-SA 4.0, © Mapillary. Senatsdaten: dl-de/zero-2.0. OSM-Daten: ODbL.',
  }
}

/** Words that must not be in the list: it stays a plain data check. */
export const privateWords = /bewertung|punkte|zustand|tabelle|zuschlag|infravelo|befahrung|ofm/i

/** Throws when the list names one of `privateWords` anywhere (keys or values). */
export function assertPublic(file: unknown) {
  const text = JSON.stringify(file)
  const match = privateWords.exec(text)
  if (match) {
    const at = Math.max(0, match.index - 60)
    throw new Error(`The list contains "${match[0]}": …${text.slice(at, match.index + 60)}…`)
  }
}

export function titleOf(way: Way) {
  const name = way.name ? `, ${way.name}` : ''
  if (way.speedDiffers === false) {
    const osm = way.condition?.osm ?? 'fehlt'
    const senat = way.condition?.senat ?? 'fehlt'
    return `Zeitliches Tempo prüfen: OSM ${osm}, Senat ${senat}${name}`
  }
  return way.osmSpeed === null
    ? `Tempo fehlt in OSM: Senat ${speedText(way.senatSpeed)}${name}`
    : `Tempo prüfen: OSM ${speedText(way.osmSpeed)}, Senat ${speedText(way.senatSpeed)}${name}`
}

/** Why a task is in the recheck package: it comes back from a finished package, or it is new there. */
export type RecheckReason = 'returned' | 'new'

function recheckText(way: Way, reason: RecheckReason) {
  if (reason === 'new') {
    return '**Neu in der Liste:** Dieser Weg war noch in keinem Paket. Er liegt in einem Bezirk, dessen Paket schon fertig ist, und weicht erst seit einer Änderung in OSM oder in den Vergleichsdaten ab.'
  }
  const sign =
    way.speedDiffers !== false && way.verdict === 'stuetzt_senat'
      ? ' Dazu zeigt Mapillary ein Schild mit dem Wert des Senats, OSM könnte hier also falsch sein.'
      : ''
  return `**Noch einmal ansehen:** Diese Aufgabe war in einem fertigen Paket schon „Erledigt“, aber OSM weicht weiter vom Senat ab und es ist kein Beleg zu finden, weder an diesem Weg noch in der Straße.${sign} Stimmt der Wert in OSM, trage einen Beleg ein.`
}

/**
 * Id, title and text of a task. A line `nochmal` gives a new id: Maid keeps the old one as done. A way in the recheck
 * package says why it is there; it is in another list than before, so its id can stay.
 */
export function reviewedTask(
  way: Way,
  review: Review | undefined,
  description: string,
  recheck?: RecheckReason,
) {
  const id = `way-${way.osmId}`
  const title = `Noch einmal: ${titleOf(way)}`
  if (review?.ergebnis === 'nochmal') {
    return {
      task_id: `${id}-nochmal`,
      title,
      description: `**Noch einmal ansehen:** ${review.hinweis}\n\n${description}`,
    }
  }
  return {
    task_id: id,
    title: recheck === 'returned' ? title : titleOf(way),
    description: recheck ? `${recheckText(way, recheck)}\n\n${description}` : description,
  }
}

// --- Run ---

type Props = Record<string, unknown>

/** Sections of the comparison that can become tasks: Radvorrangnetz, carriageway, deviation or missing OSM value. */
export function sectionFromProps(props: Props): Section | null {
  if (props.netz_radverkehrsnetz !== 'Radvorrangnetz') return null
  // Bicycle roads always have 30 and are not in the list
  if (props.art !== 'fahrbahn') return null
  if (props.status !== 'abweichend' && props.status !== 'osm_fehlt') return null
  const text = (value: unknown) => (typeof value === 'string' && value !== '' ? value : null)
  return {
    osmId: Number(props.osm_id),
    name: text(props.name),
    osmSpeed: typeof props.osm_maxspeed === 'number' ? props.osm_maxspeed : null,
    senatSpeed: Number(props.senat_maxspeed),
    senatOrdered: props.senat_quelle === 'angeordnet',
    senatReason: text(props.senat_grund),
    senatCondition: text(props.senat_bedingung),
    mainRoad: props.netz_hauptverkehrsstrasse === 'ja',
    osmSource: text(props.osm_quelle),
    medianDistanceM: typeof props.abstand_median_m === 'number' ? props.abstand_median_m : null,
    elementNr: text(props.element_nr),
    verdict: (text(props.mapillary_urteil) ?? 'keine_schilder') as Verdict,
    signs: text(props.mapillary_schilder),
    featureIds: (text(props.mapillary_ids) ?? '').split(';').filter(Boolean),
    lastSeen: text(props.mapillary_zuletzt),
    lengthM: Number(props.laenge_m),
  }
}

/** A way whose sections differ only in the timed values, built from its sample points. */
export function conditionOnlyWay(points: Props[], condition: WayCondition): Way {
  const counts = new Map<string, { props: Props; n: number }>()
  for (const props of points) {
    const key = JSON.stringify([props.osm_maxspeed, props.senat_maxspeed])
    const entry = counts.get(key) ?? { props, n: 0 }
    entry.n++
    counts.set(key, entry)
  }
  const props = [...counts.values()].toSorted((a, b) => b.n - a.n)[0]!.props
  const text = (value: unknown) => (typeof value === 'string' && value !== '' ? value : null)
  return {
    osmId: Number(props.osm_id),
    name: text(props.name),
    osmSpeed: typeof props.osm_maxspeed === 'number' ? props.osm_maxspeed : null,
    senatSpeed: Number(props.senat_maxspeed),
    senatOrdered: props.senat_quelle === 'angeordnet',
    senatReason: text(props.senat_grund),
    senatCondition: condition.senat,
    mainRoad: props.netz_hauptverkehrsstrasse === 'ja',
    osmSource: text(props.osm_quelle),
    medianDistanceM: null,
    verdict: 'keine_schilder',
    signs: null,
    featureIds: [],
    lengthM: points.length * params.stepM,
    otherPairs: [],
    speedDiffers: false,
    condition,
  }
}

/** Sample points that count for the timed values: Radvorrangnetz, carriageway, on a Detailnetz edge. */
function conditionPoint(props: Props) {
  return (
    props.netz_radverkehrsnetz === 'Radvorrangnetz' &&
    props.art === 'fahrbahn' &&
    props.status !== 'kein_detailnetz'
  )
}

async function main() {
  const day = today()

  const readGeoJson = async (name: string) =>
    JSON.parse(await readFile(join(outputDir, name), 'utf8')) as {
      features: { properties: Props }[]
    }
  const abweichungen = await readGeoJson('abweichungen.geojson')
  const schilder = await readGeoJson('mapillary_schilder.geojson')
  const signFeatures = new Map<string, SignFeature>()
  for (const { properties } of schilder.features) {
    signFeatures.set(String(properties.id), {
      id: String(properties.id),
      tempo: typeof properties.tempo === 'number' ? properties.tempo : null,
      lastSeen: typeof properties.last_seen_at === 'string' ? properties.last_seen_at : '',
      zone: properties.schild === 'Zone 30',
    })
  }

  // Only ways in mixed traffic: type of cycle route from Datensatz B
  const db = await openDb()
  const datensatzB = radnetzPath(radnetzFiles.datensatzB)
  const segments = await query<{
    fuehr: string | null
    tilda_id: string | null
    tilda_ids: string | null
    Bezirksnummer: string | null
    laenge: number | null
  }>(
    db,
    `SELECT fuehr, tilda_id, tilda_ids, Bezirksnummer, "Länge"::DOUBLE AS laenge
     FROM ST_Read(${sqlString(`/vsigzip/${datensatzB}`)})`,
  )
  const mixed = mixedTrafficWays(segments)
  const districtOf = wayDistricts(segments)
  // A piece cut off a way since the delivery is not named in Datensatz B: it counts like that way
  const current = await currentOsm()
  for (const [id, from] of current?.pieces ?? []) {
    const district = districtOf.get(from)
    if (districtOf.has(id) || !district) continue
    districtOf.set(id, district)
    if (mixed.has(from)) mixed.add(id)
  }
  const reviews = await readReviews()
  const names = districtNames(await loadDistricts(db))
  log(
    'tasks',
    `${segments.length} segments in Datensatz B, ${mixed.size} OSM ways in mixed traffic`,
  )

  const sectionsByWay = new Map<number, Section[]>()
  let relevantSections = 0
  let notMixed = 0
  for (const { properties } of abweichungen.features) {
    const section = sectionFromProps(properties)
    if (!section) continue
    relevantSections++
    if (!mixed.has(section.osmId)) {
      notMixed++
      continue
    }
    sectionsByWay.set(section.osmId, [...(sectionsByWay.get(section.osmId) ?? []), section])
  }
  log(
    'tasks',
    `${relevantSections} sections in the Radvorrangnetz, ${sectionsByWay.size} ways in mixed traffic, ${notMixed} sections not in mixed traffic`,
  )

  // Timed values per way from the sample points
  const pointsByWay = new Map<number, Props[]>()
  for (const { properties } of (await readGeoJson('punkte.geojson')).features) {
    const osmId = Number(properties.osm_id)
    if (!mixed.has(osmId) || !conditionPoint(properties)) continue
    pointsByWay.set(osmId, [...(pointsByWay.get(osmId) ?? []), properties])
  }
  const text = (value: unknown) => (typeof value === 'string' && value !== '' ? value : null)
  const conditionOf = (osmId: number) =>
    wayCondition(
      (pointsByWay.get(osmId) ?? []).map((props) => ({
        osm: text(props.osm_bedingung),
        senat: text(props.senat_bedingung),
        status: text(props.bedingung_status),
      })),
    )

  // Geometry and image ids of the ways from the TILDA roads export
  const conditionOnly = [...pointsByWay.keys()].filter(
    (osmId) => !sectionsByWay.has(osmId) && conditionOf(osmId).status !== null,
  )
  const wayIds = [...sectionsByWay.keys(), ...conditionOnly]
    .map((id) => sqlString(`way/${id}`))
    .join(', ')
  const roads = await query<{
    id: string
    mapillary: string | null
    mapillary_forward: string | null
    mapillary_backward: string | null
    osm_maxspeed_forward: string | null
    osm_maxspeed_backward: string | null
    geometry: string
  }>(
    db,
    `SELECT id, mapillary, mapillary_forward, mapillary_backward, osm_maxspeed_forward,
            osm_maxspeed_backward, ST_AsGeoJSON(geom) AS geometry
     FROM ST_Read(${sqlString(current ? currentFiles.roads : join(dataDir, 'tilda-roads.fgb'))}) WHERE id IN (${wayIds})`,
  )
  const roadById = new Map(roads.map((road) => [road.id, road]))
  const directional = (way: Way): Way => {
    const road = roadById.get(`way/${way.osmId}`)
    return {
      ...way,
      osmForward: road?.osm_maxspeed_forward ?? null,
      osmBackward: road?.osm_maxspeed_backward ?? null,
    }
  }

  let candidates: Way[] = []
  let withoutRoad = 0
  let farFromEdge = 0
  for (const sections of sectionsByWay.values()) {
    const merged = mergeSections(sections)
    const way = directional({ ...merged, condition: conditionOf(merged.osmId) })
    // Far from its Detailnetz edge, and the Senate side is only the implicit 50: probably the second
    // carriageway, which took the edge (and the 50) of the main one. Not a task.
    if (
      !way.senatOrdered &&
      way.medianDistanceM !== null &&
      way.medianDistanceM > params.farFromEdgeM
    ) {
      farFromEdge++
      continue
    }
    if (!roadById.has(`way/${way.osmId}`)) withoutRoad++
    candidates.push(way)
  }
  for (const osmId of conditionOnly) {
    if (!roadById.has(`way/${osmId}`)) withoutRoad++
    candidates.push(directional(conditionOnlyWay(pointsByWay.get(osmId)!, conditionOf(osmId))))
  }
  for (const way of candidates) {
    const limit = current?.limits.get(way.osmId)
    if (limit) way.limit = limit
  }
  // Checked by a mapper: OSM is right although the Senate says something else. A line in geprueft.csv counts first,
  // then evidence in OSM, then an ignored task (images do not settle it, so it is checked on site).
  const resultOf = ({ osmId }: Way) => {
    const result = reviews.get(osmId)?.ergebnis
    if (result === 'osm_stimmt' || result === 'nochmal') return result
    return current?.evidence.has(osmId) ? 'beleg' : result
  }
  const settled = candidates.filter((way) => resultOf(way) === 'osm_stimmt')
  const proven = candidates.filter((way) => resultOf(way) === 'beleg')
  const onSite = candidates.filter((way) => resultOf(way) === 'vor_ort')
  const reviewed = new Set([...settled, ...proven, ...onSite])
  candidates = candidates.filter((way) => !reviewed.has(way))
  log('tasks', `${settled.length} ways left out, checked with OSM right`)
  log('tasks', `${proven.length} ways left out, new evidence in OSM that the value was checked`)
  log('tasks', `${onSite.length} ways left out, ignored by the mapper, to be checked on site`)
  log(
    'tasks',
    `${candidates.length} ways (${conditionOnly.length} only timed values), ${farFromEdge} ways left out (median distance to the Detailnetz edge over ${params.farFromEdgeM} m, Senate side implicit 50)`,
  )

  // Images of the sign features
  const picks = new Map<number, SignFeature[]>()
  for (const way of candidates) {
    const features = way.featureIds.flatMap((id) => {
      const feature = signFeatures.get(id)
      return feature ? [feature] : []
    })
    picks.set(way.osmId, pickSignFeatures(features, { osm: way.osmSpeed, senat: way.senatSpeed }))
  }
  const allFeatureIds = [...picks.values()].flat().map((feature) => feature.id)
  log(
    'tasks',
    `${new Set(allFeatureIds).size} sign features: asking the Mapillary API for their images`,
  )
  const imagesOfFeature = await featureImages(allFeatureIds, join(dataDir, 'mapillary-images'))

  // Images near the way (Graph API `images`) fill what the sign images leave free
  const withRoad = candidates.filter((way) => roadById.has(`way/${way.osmId}`))
  const signOnly = new Map(
    withRoad.map((way) => [
      way.osmId,
      collectImages(picks.get(way.osmId) ?? [], imagesOfFeature, []),
    ]),
  )
  const ways: WayQuery[] = withRoad.map((way) => {
    const signIds = signOnly.get(way.osmId)!.ids
    return {
      key: String(way.osmId),
      line: lineFromGeometry(roadById.get(`way/${way.osmId}`)!.geometry),
      side: null,
      maxDistanceM: wideRoadMaxDistanceM,
      limit: maxImages - signIds.length,
      exclude: new Set(signIds),
    }
  })
  const asOf = new Date(`${flagValue('as-of') ?? day}T00:00:00Z`)
  const run = await imagesForWays(ways, { cacheDir: join(dataDir, 'mapillary-coverage'), asOf })
  const wayImages = new Map<number, WayImages>()
  for (const way of withRoad) {
    const road = roadById.get(`way/${way.osmId}`)!
    wayImages.set(
      way.osmId,
      collectImages(
        picks.get(way.osmId) ?? [],
        imagesOfFeature,
        imageIdsFromColumn(road.mapillary, road.mapillary_forward, road.mapillary_backward),
        { nearby: (run.images.get(String(way.osmId)) as NearbyImages).ids },
      ),
    )
  }
  log(
    'tasks',
    `images per task: ${JSON.stringify(imageBands([...wayImages.values()].map((images) => images.ids.length)))}`,
  )

  // Order: speed before timed values only, verdict, ways with images before ways without, length
  // (descending), way id
  const hasImages = (osmId: number) => (wayImages.get(osmId)?.ids.length ?? 0) > 0
  candidates.sort(
    (a, b) =>
      Number(a.speedDiffers === false) - Number(b.speedDiffers === false) ||
      verdictOrder.indexOf(a.verdict) - verdictOrder.indexOf(b.verdict) ||
      Number(hasImages(b.osmId)) - Number(hasImages(a.osmId)) ||
      b.lengthM - a.lengthM ||
      a.osmId - b.osmId,
  )

  const tasks: MaidTask[] = []
  const placed: { way: Way; images: WayImages; task: MaidTask; district: string }[] = []
  const counts = {
    byVerdict: {} as Record<string, number>,
    byKind: {} as Record<string, number>,
    byCondition: {} as Record<string, number>,
    withImages: 0,
    withSignImages: 0,
    metres: 0,
  }
  const { published, returned } = await readPublishedPackages()
  const recheckReason = (osmId: number, district: string): RecheckReason | undefined => {
    if (returned.has(osmId)) return 'returned'
    return packageOf(osmId, district, published) === recheckPackage ? 'new' : undefined
  }
  for (const way of candidates) {
    const road = roadById.get(`way/${way.osmId}`)
    // Without a TILDA geometry we cannot place the task
    if (!road) continue
    const images = wayImages.get(way.osmId)!
    const geometry = JSON.parse(road.geometry) as { type: string; coordinates: unknown }
    const district = districtOf.get(way.osmId) ?? '?'
    const task: MaidTask = {
      type: 'Feature',
      geometry: { type: geometry.type, coordinates: roundCoordinates(geometry.coordinates) },
      properties: {
        ...reviewedTask(
          way,
          reviews.get(way.osmId),
          describeTask(way, images, way.lengthM),
          recheckReason(way.osmId, district),
        ),
        osm: [`way/${way.osmId}`],
        ...(images.ids.length > 0 ? { mapillary: images.ids } : {}),
        options: buildOptions(way, images),
        art: way.speedDiffers === false ? 'nur_zeitlich' : 'tempo',
        ...(way.speedDiffers === false ? {} : { urteil: way.verdict }),
        ...(way.condition?.status ? { zeitlich: way.condition.status } : {}),
        bezirk: district,
      },
    }
    tasks.push(task)
    placed.push({ way, images, task, district })
    const kind = way.speedDiffers === false ? 'nur_zeitlich' : 'tempo'
    counts.byKind[kind] = (counts.byKind[kind] ?? 0) + 1
    if (kind === 'tempo') counts.byVerdict[way.verdict] = (counts.byVerdict[way.verdict] ?? 0) + 1
    if (way.condition?.status) {
      counts.byCondition[way.condition.status] = (counts.byCondition[way.condition.status] ?? 0) + 1
    }
    if (images.ids.length > 0) counts.withImages++
    if (images.signImageCount > 0) counts.withSignImages++
    counts.metres += way.lengthM
  }

  const unknownDistricts = placed.filter((item) => !districtRing.includes(item.district))
  if (unknownDistricts.length) {
    throw new Error(`${unknownDistricts.length} tasks without a known district`)
  }
  const timeOf = (items: typeof placed) =>
    estimate(
      items,
      estimateKinds,
      ({ way, images }) => estimateKindOf(way, images),
      ({ way }) => way.lengthM,
    )
  const packageStatistics = []
  const allDistricts = [...packageDistricts, packageDistricts.flat()]
  for (const [index, pack] of allDistricts.entries()) {
    const number = index + 1
    if (closedPackages.includes(number)) continue
    const items = placed.filter(
      (item) => packageOf(item.way.osmId, item.district, published) === number,
    )
    const districts = packageName(pack, names)
    const file = maidFile(
      listHeader(number, packageDistricts.length, districts),
      items.map((item) => item.task),
    )
    assertPublic(file)
    const path = join(listDir, `${packageListId(number)}.json`)
    await writeJson(file, path)
    const time = timeOf(items)
    log('tasks', `package ${number} (${districts}): ${estimateLine(time)} -> ${path}`)
    packageStatistics.push({
      liste: packageListId(number),
      bezirke: pack.map((district) => `${district} ${names[district]}`),
      aufgaben: items.length,
      nach_art: {
        tempo: items.filter((item) => item.way.speedDiffers !== false).length,
        nur_zeitlich: items.filter((item) => item.way.speedDiffers === false).length,
      },
      zeit: time,
    })
  }
  log('tasks', `${tasks.length} tasks in ${packageStatistics.length} open packages`)
  log('tasks', `by verdict ${JSON.stringify(counts.byVerdict)}`)
  log(
    'tasks',
    `by kind ${JSON.stringify(counts.byKind)}, timed ${JSON.stringify(counts.byCondition)}`,
  )
  log(
    'tasks',
    `${(counts.metres / 1000).toFixed(1)} km, ${farFromEdge} ways dropped (far from the Detailnetz edge, implicit 50), ${withoutRoad} ways without TILDA entry`,
  )
  log('tasks', `${counts.withImages} tasks with images, ${counts.withSignImages} with sign images`)

  const time = timeOf(placed)
  log('tasks', `time: ${estimateLine(time)}`)
  await writeJson(
    {
      liste: listId,
      lauf: day,
      osm_stand: current?.timestamp ?? null,
      aufgaben: tasks.length,
      km: Math.round(counts.metres / 100) / 10,
      nach_art: counts.byKind,
      nach_urteil: counts.byVerdict,
      zeitlich: counts.byCondition,
      mit_bildern: counts.withImages,
      mit_schildbildern: counts.withSignImages,
      ausgelassen: {
        abschnitte_nicht_mischverkehr: notMixed,
        weit_vom_detailnetz_implizit_50: farFromEdge,
        ohne_tilda_geometrie: withoutRoad,
        geprueft_osm_stimmt: settled.length,
        beleg_in_osm: proven.length,
        ignoriert_vor_ort: onSite.length,
      },
      zeit: time,
      pakete: packageStatistics,
    },
    statisticsFile,
  )
}

if (import.meta.main) await main()
