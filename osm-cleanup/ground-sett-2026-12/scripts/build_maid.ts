import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, log, today } from '../../qa-tools/lib/cli.ts'
import { estimate, estimateLine } from '../../qa-tools/lib/estimate.ts'
import {
  nearImages,
  prepareLine,
  selectImages,
  type NearImage,
  type Point,
} from '../../qa-tools/lib/image-selection.ts'
import { exists } from '../../qa-tools/lib/inputs.ts'
import {
  maidFile,
  maxImages,
  roundCoordinates,
  type MaidOption,
  type MaidTask,
} from '../../qa-tools/lib/maid.ts'
import {
  cellKey,
  cellsAlongLine,
  createCoverage,
  imagesAlongLine,
} from '../../qa-tools/lib/mapillary-coverage.ts'
import { token } from '../../qa-tools/lib/mapillary-images.ts'
import { places, type Place, type PlaceWay } from './places.ts'

// MAID list "Geschliffenes Kopfsteinpflaster": one task per OSM way of `places.ts` (see README.md).
// Tags and geometry are read live from the OSM API, images from the Mapillary Graph API.
//
//   cd osm-cleanup/qa-tools
//   bun ../ground-sett-2026-12/scripts/build_maid.ts [--refresh] [--as-of=2026-12-17]

const listId = 'berlin-ground-sett-2026-12'
const root = join(import.meta.dir, '..')
const dataDir = join(root, 'data')
const outputFile = join(root, 'maid', `${listId}.json`)

const maxDistanceM = 12
/** Photos from before the works, shown for comparison only. */
const comparisonImages = 5
/** Closer than this to an end of the way a photo may stand on the crossing street. */
const endZoneM = 12

// --- OSM ---

type OsmWay = { id: number; version: number; nodes: number[]; tags: Record<string, string> }
type OsmNode = { id: number; lat: number; lon: number }

async function osmApi<T>(path: string) {
  const response = await fetch(`https://api.openstreetmap.org/api/0.6/${path}`)
  if (!response.ok) throw new Error(`OSM API ${path.slice(0, 60)}: ${response.status}`)
  return ((await response.json()) as { elements: T[] }).elements
}

async function loadWays(ids: number[], refresh: boolean) {
  const cacheFile = join(dataDir, 'osm.json')
  if (!refresh && (await exists(cacheFile))) {
    return JSON.parse(await readFile(cacheFile, 'utf8')) as { ways: OsmWay[]; nodes: OsmNode[] }
  }
  const ways = await osmApi<OsmWay>(`ways.json?ways=${ids.join(',')}`)
  const nodeIds = [...new Set(ways.flatMap((way) => way.nodes ?? []))]
  const nodes: OsmNode[] = []
  for (let index = 0; index < nodeIds.length; index += 200) {
    const part = nodeIds.slice(index, index + 200)
    nodes.push(...(await osmApi<OsmNode>(`nodes.json?nodes=${part.join(',')}`)))
  }
  await writeFile(cacheFile, JSON.stringify({ ways, nodes }))
  return { ways, nodes }
}

// --- Tags ---

/** TILDA looks for exactly the words before the year: do not change them. */
export function sentence(year: number) {
  return `Kopfsteinpflaster geschliffen (${year})`
}

/** The new `description`: an existing text stays, the sentence is appended. */
export function descriptionValue(existing: string | undefined, year: number) {
  if (existing?.includes('Kopfsteinpflaster geschliffen')) {
    throw new Error(`description has the sentence already: ${existing}`)
  }
  const value = existing ? `${existing}; ${sentence(year)}` : sentence(year)
  if (value.length > 255) throw new Error(`description is too long: ${value}`)
  return value
}

function buildOptions(tags: Record<string, string>, years: number[]) {
  const options: MaidOption[] = []
  for (const year of years) {
    const set = { description: descriptionValue(tags.description, year) }
    if (tags['sett:length']) {
      options.push({ id: `ground-${year}`, label: `Geschliffen (${year})`, set })
      continue
    }
    options.push(
      {
        id: `ground-${year}-large`,
        label: `Geschliffen (${year}), Großstein`,
        description: 'Steine etwa 15 cm und größer. Schreibt auch `sett:length=0.15`.',
        set: { ...set, 'sett:length': '0.15' },
      },
      {
        id: `ground-${year}-small`,
        label: `Geschliffen (${year}), Kleinstein`,
        description: 'Steine etwa 10 cm. Schreibt auch `sett:length=0.1`.',
        set: { ...set, 'sett:length': '0.1' },
      },
      {
        id: `ground-${year}-no-size`,
        label: `Geschliffen (${year}), Steingröße unklar`,
        set,
      },
    )
  }
  const none = (id: string, label: string, description: string) =>
    ({ id, label, description, action: 'none' }) as MaidOption
  options.push(
    none(
      'not-ground',
      'Nicht geschliffen',
      'Die Fotos von nach den Arbeiten zeigen raues Pflaster. Schreibt nichts.',
    ),
    none(
      'not-visible',
      'Nicht zu erkennen',
      'Keine passenden Fotos oder nicht eindeutig. Schreibt nichts.',
    ),
  )
  return options
}

// --- Images ---

const dayOf = (ms: number) => new Date(ms).toISOString().slice(0, 10)
const germanDate = (day: string) => day.split('-').toReversed().join('.')

/** Angle between the camera and the line of the way (0 to 90 degrees) at the photo's position. */
function angleToWay(image: NearImage, line: Point[]) {
  if (image.compass === null) return 0
  const { local, cumulative } = prepareLine(line)
  let index = cumulative.findIndex((length) => length > image.alongM)
  if (index < 1) index = cumulative.length - 1
  const [x0, y0] = local[index - 1]!
  const [x1, y1] = local[index]!
  const bearing = (Math.atan2(x1 - x0, y1 - y0) * 180) / Math.PI
  const difference = (((image.compass - bearing) % 180) + 180) % 180
  return Math.min(difference, 180 - difference)
}

/** A flat photo at an end of the way counts only when it looks along the way, not along the crossing street. */
export function showsWay(image: NearImage, line: Point[], lengthM: number) {
  const inside = image.alongM > endZoneM && image.alongM < lengthM - endZoneM
  return inside || image.isPano || angleToWay(image, line) <= 45
}

function choose(images: NearImage[], lengthM: number, asOf: Date, limit: number) {
  // The caller has cut the period already, so every image counts as recent
  const params = { maxDistanceM, recentMonths: 1200, minRecent: 0 }
  return selectImages(images, { asOf, lengthM, params, limit }).images
}

/** One line per day with the number of photos and a link to one of them, newest day first. */
function photoLines(images: NearImage[]) {
  const byDay = new Map<string, NearImage[]>()
  for (const image of images) {
    const day = dayOf(image.capturedAt)
    byDay.set(day, [...(byDay.get(day) ?? []), image])
  }
  return [...byDay]
    .toSorted(([a], [b]) => b.localeCompare(a))
    .map(
      ([day, list]) =>
        `- [${germanDate(day)}](https://www.mapillary.com/app/?pKey=${list[0]!.id}&focus=photo): ${list.length} ${list.length === 1 ? 'Foto' : 'Fotos'}`,
    )
}

// --- Text ---

function describe(
  place: Place,
  way: PlaceWay,
  tags: Record<string, string>,
  lengthM: number,
  after: NearImage[],
  before: NearImage[],
) {
  const years = way.years ?? place.years
  const doneFrom = way.doneFrom ?? place.doneFrom
  const lines = [
    `Hier wurde laut Quellen das Kopfsteinpflaster geschliffen. Prüfe auf den Fotos, ob das für diesen Weg stimmt. Wenn ja, bekommt er \`description=${descriptionValue(tags.description, years[0]!)}\`.`,
    '',
    `**Abschnitt:** ${place.section} Dieser Weg ist ${Math.round(lengthM)} m lang.`,
    `**Jahr:** ${way.yearText ?? place.yearText}`,
  ]
  if (way.doubt) lines.push(`**Genau hinsehen:** ${way.doubt}`)
  lines.push('', '**Fotos (Mapillary)**', '')
  if (after.length > 0) {
    lines.push(`Nach den Arbeiten (ab ${germanDate(doneFrom)}), nur diese zeigen das Ergebnis:`, '')
    lines.push(...photoLines(after))
  } else {
    lines.push(
      `Für diesen Weg gibt es in der Liste **keine Fotos von nach den Arbeiten** (ab ${germanDate(doneFrom)}). Schau in der Fotoebene der Karte nach, ob es inzwischen neue gibt. Wenn nicht, wähle „Nicht zu erkennen“.`,
    )
  }
  if (before.length > 0) {
    lines.push(
      '',
      way.beforeText ?? 'Fotos von vor dem Abschluss der Arbeiten, nur zum Vergleich:',
      '',
      ...photoLines(before),
    )
  }
  lines.push(
    '',
    '**Was zu tun ist**',
    '',
    '1. Ist das Pflaster wirklich geschliffen? Geschliffene Steine sind oben flach und oft fein gerillt, ungeschliffene sind oben gewölbt.',
    '2. Gilt das für den ganzen Weg? Wenn nicht, teile den Weg und wähle die Antwort nur für den geschliffenen Teil.',
    tags.smoothness
      ? `3. Passt \`smoothness=${tags.smoothness}\` noch? Wenn nicht, ändere den Wert von Hand.`
      : '3. `smoothness` fehlt. Trage den Wert von Hand ein, wenn du ihn erkennst.',
  )
  if (!tags['sett:length']) {
    lines.push(
      '4. Die Steingröße (`sett:length`) fehlt. Wähle die Antwort mit der passenden Größe.',
    )
  }
  if (tags.description) {
    lines.push('', 'Der Weg hat schon eine `description`. Sie bleibt, der Satz wird angehängt.')
  } else {
    lines.push(
      '',
      'Hat der Weg inzwischen eine `description`, behalte sie und hänge den Satz mit `; ` an.',
    )
  }
  if (tags.note) lines.push('Das vorhandene `note` bleibt, wie es ist.')
  lines.push(
    '',
    '**Quellen zum Nachprüfen** (nicht als `source` in OSM eintragen)',
    '',
    `- [Projektseite der infraVelo](${place.infravelo}): ${place.infraveloScope}`,
    ...place.sources.map((source) => `- [${source.label}](${source.url}): ${source.text}`),
    `- Zu genau diesem Weg: ${way.ownSource ?? 'Keine Quelle nennt ihn einzeln. Die Quellen gelten für den Abschnitt als Ganzes, die Zuordnung ist nach der Lage geschätzt.'}`,
  )
  return lines.join('\n')
}

// --- Run ---

async function main() {
  const asOfDay = flagValue('as-of') ?? today()
  const asOf = new Date(`${asOfDay}T23:59:59Z`)
  await mkdir(join(dataDir, 'mapillary-coverage'), { recursive: true })

  const ids = places.flatMap((place) => place.ways.map((way) => way.id))
  if (new Set(ids).size !== ids.length) throw new Error('a way is listed twice')
  const osm = await loadWays(ids, process.argv.includes('--refresh'))
  const osmWays = new Map(osm.ways.map((way) => [way.id, way]))
  const nodes = new Map(osm.nodes.map((node) => [node.id, node]))
  const lineOf = (id: number) => {
    const way = osmWays.get(id)
    if (!way?.tags) throw new Error(`way/${id} is deleted or missing`)
    return way.nodes.map((node): Point => [nodes.get(node)!.lon, nodes.get(node)!.lat])
  }

  const coverage = createCoverage(join(dataDir, 'mapillary-coverage'), token)
  const cells = new Map(
    ids
      .flatMap((id) => cellsAlongLine(lineOf(id), maxDistanceM))
      .map((cell) => [cellKey(cell), cell]),
  )
  const loaded = await coverage.loadCells([...cells.values()])

  const tasks: MaidTask[] = []
  for (const place of places) {
    for (const way of place.ways) {
      const { tags } = osmWays.get(way.id)!
      const line = lineOf(way.id)
      const prepared = prepareLine(line)
      const { lengthM } = prepared
      const found = imagesAlongLine(line, maxDistanceM, loaded)
      if (!found.complete) throw new Error(`way/${way.id}: images incomplete, run again`)
      const near = nearImages(prepared, found.images, maxDistanceM).filter(
        (image) => image.capturedAt <= asOf.getTime() && showsWay(image, line, lengthM),
      )
      const doneFrom = way.doneFrom ?? place.doneFrom
      const beforeFrom = way.beforeFrom ?? '2024-01-01'
      const day = (image: NearImage) => dayOf(image.capturedAt)
      const after = choose(
        near.filter((image) => day(image) >= doneFrom),
        lengthM,
        asOf,
        maxImages - comparisonImages,
      )
      const before = choose(
        near.filter((image) => day(image) < doneFrom && day(image) >= beforeFrom),
        lengthM,
        asOf,
        comparisonImages,
      )
      const images = [...after, ...before].map((image) => image.id)
      tasks.push({
        type: 'Feature',
        geometry: { type: 'LineString', coordinates: roundCoordinates(line) },
        properties: {
          task_id: `way-${way.id}`,
          title: `${place.name}: Pflaster geschliffen?`,
          description: describe(place, way, tags, lengthM, after, before),
          osm: [`way/${way.id}`],
          links: [place.infravelo, ...place.sources.map((source) => source.url)],
          ...(images.length > 0 ? { mapillary: images } : {}),
          options: buildOptions(tags, way.years ?? place.years),
          ort: place.name,
          bezirk: place.bezirk,
          laenge_m: Math.round(lengthM),
          fotos_nach_arbeiten: after.length,
          neuestes_foto: after[0] ? after.map(day).toSorted().at(-1) : '',
          unsicher: Boolean(way.doubt),
        },
      })
      log(
        'tasks',
        `${place.name} way/${way.id} ${Math.round(lengthM)} m: ${after.length} after (${[...new Set(after.map(day))].join(' ')}), ${before.length} before (${[...new Set(before.map(day))].join(' ')})${way.doubt ? ', doubtful' : ''}`,
      )
    }
  }

  const list = maidFile(
    {
      list_id: listId,
      title: 'Berlin: geschliffenes Kopfsteinpflaster',
      description:
        'An sechs Orten in Berlin wurde Kopfsteinpflaster geschliffen. Je Aufgabe ein OSM-Weg: Prüfe auf den Mapillary-Fotos, ob er wirklich geschliffen ist. Wenn ja, schreibt die Antwort `description=Kopfsteinpflaster geschliffen (<Jahr>)`. Der Wortlaut muss genau so bleiben.\n\n' +
        'Nur Fotos von nach den Arbeiten zählen als Beleg. Die Projektseiten der infraVelo sind nur zum Nachprüfen da. Als Quelle des Changesets bitte nur `mapillary` angeben.\n\n' +
        'Mapillary-Bilder: CC BY-SA 4.0, © Mapillary. OSM-Daten: ODbL.',
    },
    tasks,
  )
  await mkdir(join(root, 'maid'), { recursive: true })
  await writeFile(outputFile, `${JSON.stringify(list, null, 2)}\n`)

  const withPhotos = (task: MaidTask) => Number(task.properties.fotos_nach_arbeiten) > 0
  const time = estimate(
    tasks,
    [
      { key: 'photos', label: 'mit Fotos von nach den Arbeiten', seconds: 180 },
      { key: 'none', label: 'ohne', seconds: 90 },
    ],
    (task) => (withPhotos(task) ? 'photos' : 'none'),
    (task) => Number(task.properties.laenge_m),
  )
  log(
    'tasks',
    `${tasks.filter(withPhotos).length} with, ${tasks.filter((task) => !withPhotos(task)).length} without photos from after the works`,
  )
  log('tasks', `${estimateLine(time)} -> ${outputFile}`)
}

if (import.meta.main) await main()
