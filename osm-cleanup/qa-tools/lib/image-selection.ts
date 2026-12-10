// Choosing Mapillary images for a task: pure functions, no I/O.
// Input are the images near a way (from `mapillary-coverage.ts`), output the ids a task shows.

/** `[longitude, latitude]` */
export type Point = [number, number]

export type CoverImage = {
  id: string
  /** Capture time in ms */
  capturedAt: number
  lon: number
  lat: number
  isPano: boolean
  sequence: string
  /** Camera direction in degrees, not used for the choice */
  compass: number | null
}

/** Parameters of the choice. Defaults are for the smoothness list; the maxspeed list uses a larger distance. */
export type ImageParams = {
  /** Images farther from the way's line than this are not used. */
  maxDistanceM: number
  /** Images of the last this many months are preferred. */
  recentMonths: number
  /** Older images are only added when there are fewer recent ones than this. */
  minRecent: number
  /** Images per task (Maid takes at most 20). */
  limit: number
  /** The way is cut into pieces of about this length; each piece gives its newest image first. */
  bucketLengthM: number
  /** An image closer than this to the centre line counts as being on neither side. */
  sideMinOffsetM: number
}

export const imageParams: ImageParams = {
  maxDistanceM: 12,
  recentMonths: 24,
  minRecent: 5,
  limit: 20,
  bucketLengthM: 30,
  sideMinOffsetM: 1,
}

/** Wide roads of the maxspeed list: the centre line is farther from the cameras. */
export const wideRoadMaxDistanceM = 15

export type Side = 'left' | 'right'

// --- Geometry in metres ---

const metresPerDegreeLat = 111_200

export type PreparedLine = {
  /** Vertices in metres east and north of the first vertex */
  local: [number, number][]
  /** Length along the line at each vertex */
  cumulative: number[]
  lengthM: number
  origin: Point
  metresPerDegreeLon: number
}

/** The polyline in a flat local frame. Good to centimetres over the extent of a way. */
export function prepareLine(line: Point[]): PreparedLine {
  const origin = line[0]
  if (!origin) throw new Error('empty line')
  const metresPerDegreeLon = metresPerDegreeLat * Math.cos((origin[1] * Math.PI) / 180)
  const local = line.map(([lon, lat]): [number, number] => [
    (lon - origin[0]) * metresPerDegreeLon,
    (lat - origin[1]) * metresPerDegreeLat,
  ])
  const cumulative = [0]
  for (let index = 1; index < local.length; index++) {
    const [x0, y0] = local[index - 1]!
    const [x1, y1] = local[index]!
    cumulative.push(cumulative[index - 1]! + Math.hypot(x1 - x0, y1 - y0))
  }
  return { local, cumulative, lengthM: cumulative.at(-1)!, origin, metresPerDegreeLon }
}

export type Located = {
  /** Distance to the line */
  distanceM: number
  /** Position of the nearest point along the line from its start */
  alongM: number
  /** Positive: left of the line's direction, negative: right */
  lateralM: number
}

/** Nearest point of the line to a position, with the side. */
export function locate(line: PreparedLine, lon: number, lat: number): Located {
  const px = (lon - line.origin[0]) * line.metresPerDegreeLon
  const py = (lat - line.origin[1]) * metresPerDegreeLat
  let best: Located = { distanceM: Infinity, alongM: 0, lateralM: 0 }
  if (line.local.length === 1) {
    return { distanceM: Math.hypot(px, py), alongM: 0, lateralM: 0 }
  }
  for (let index = 1; index < line.local.length; index++) {
    const [ax, ay] = line.local[index - 1]!
    const [bx, by] = line.local[index]!
    const dx = bx - ax
    const dy = by - ay
    const squared = dx * dx + dy * dy
    const t =
      squared === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / squared))
    const distanceM = Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
    if (distanceM < best.distanceM) {
      const segmentLength = Math.sqrt(squared)
      // z of the cross product of the direction and the vector to the point: positive is left
      const cross = dx * (py - ay) - dy * (px - ax)
      best = {
        distanceM,
        alongM: line.cumulative[index - 1]! + t * segmentLength,
        lateralM: segmentLength === 0 ? 0 : cross / segmentLength,
      }
    }
  }
  return best
}

export type NearImage = CoverImage & Located

/** Images within `maxDistanceM` of the line, each with its position on it. Images are listed once. */
export function nearImages(line: PreparedLine, images: CoverImage[], maxDistanceM: number) {
  const xs = line.local.map(([x]) => x)
  const ys = line.local.map(([, y]) => y)
  const minX = Math.min(...xs) - maxDistanceM
  const maxX = Math.max(...xs) + maxDistanceM
  const minY = Math.min(...ys) - maxDistanceM
  const maxY = Math.max(...ys) + maxDistanceM
  const seen = new Set<string>()
  const result: NearImage[] = []
  for (const image of images) {
    if (seen.has(image.id)) continue
    const x = (image.lon - line.origin[0]) * line.metresPerDegreeLon
    const y = (image.lat - line.origin[1]) * metresPerDegreeLat
    if (x < minX || x > maxX || y < minY || y > maxY) continue
    const found = locate(line, image.lon, image.lat)
    if (found.distanceM > maxDistanceM) continue
    seen.add(image.id)
    result.push({ ...image, ...found })
  }
  return result
}

// --- Choice ---

/** First day that counts as recent: `months` calendar months before `asOf`. */
export function recentCutoff(asOf: Date, months: number) {
  const date = new Date(asOf)
  date.setUTCMonth(date.getUTCMonth() - months)
  return date.getTime()
}

/** The image is on the given side of the line, or so close to it that the side cannot be told. */
export function onSide(image: Pick<Located, 'lateralM'>, side: Side | null, minOffsetM: number) {
  if (side === null || Math.abs(image.lateralM) < minOffsetM) return true
  return (side === 'left') === image.lateralM > 0
}

/** The side of the image is known and is the given one (an image near the centre line has no known side). */
export function onKnownSide(image: Pick<Located, 'lateralM'>, side: Side, minOffsetM: number) {
  if (Math.abs(image.lateralM) < minOffsetM) return false
  return (side === 'left') === image.lateralM > 0
}

const compassNames = [
  'Nordseite',
  'Nordostseite',
  'Ostseite',
  'Südostseite',
  'Südseite',
  'Südwestseite',
  'Westseite',
  'Nordwestseite',
] as const

/**
 * Compass word for the side of a road, e.g. "Nordseite": the side of the way's start-to-end direction
 * (left or right) turned to the compass. A photo shows no OSM way direction, but it shows where the sun is.
 * Null when start and end are less than 5 m apart (a loop), where the side has no one direction.
 */
export function sideCompass(line: Point[], side: Side) {
  const first = line[0]
  const last = line.at(-1)
  if (!first || !last) return null
  const east = (last[0] - first[0]) * metresPerDegreeLat * Math.cos((first[1] * Math.PI) / 180)
  const north = (last[1] - first[1]) * metresPerDegreeLat
  if (Math.hypot(east, north) < 5) return null
  // Left of the direction of travel is a quarter turn counter-clockwise, right is clockwise
  const heading = (Math.atan2(east, north) * 180) / Math.PI + (side === 'left' ? -90 : 90)
  const index = Math.round((((heading % 360) + 360) % 360) / 45) % 8
  return compassNames[index]!
}

function newestFirst(a: NearImage, b: NearImage) {
  return b.capturedAt - a.capturedAt || a.id.localeCompare(b.id)
}

/**
 * Up to `count` images spread along the line. First the newest image of each piece of the line
 * (about `bucketLengthM` long), then the rest, preferring sequences that are not in yet. With a side,
 * images on that side of the centre line come first wherever there is a choice.
 */
export function spreadAlong(
  images: NearImage[],
  lengthM: number,
  count: number,
  options: { side: Side | null; params: ImageParams },
) {
  const { side, params } = options
  if (count <= 0 || images.length === 0) return []
  const buckets = Math.max(1, Math.min(params.limit, Math.ceil(lengthM / params.bucketLengthM)))
  const preferred = (image: NearImage) => onSide(image, side, params.sideMinOffsetM)
  const better = (a: NearImage, b: NearImage) =>
    Number(preferred(b)) - Number(preferred(a)) || newestFirst(a, b)

  const bucketOf = (image: NearImage) =>
    lengthM <= 0 ? 0 : Math.min(buckets - 1, Math.floor((image.alongM / lengthM) * buckets))
  const best = new Map<number, NearImage>()
  for (const image of images) {
    const bucket = bucketOf(image)
    const current = best.get(bucket)
    if (!current || better(image, current) < 0) best.set(bucket, image)
  }
  const picked = [...best.values()].toSorted(better).slice(0, count)

  const chosen = new Set(picked.map((image) => image.id))
  const sequences = new Set(picked.map((image) => image.sequence))
  const rest = images.filter((image) => !chosen.has(image.id))
  while (picked.length < count && rest.length > 0) {
    // New sequence first, then side, then date
    let bestIndex = 0
    for (let index = 1; index < rest.length; index++) {
      const a = rest[index]!
      const b = rest[bestIndex]!
      const newSequence = Number(!sequences.has(a.sequence)) - Number(!sequences.has(b.sequence))
      if (newSequence > 0 || (newSequence === 0 && better(a, b) < 0)) bestIndex = index
    }
    const [next] = rest.splice(bestIndex, 1)
    picked.push(next!)
    sequences.add(next!.sequence)
  }
  return picked
}

export type Selection = {
  /** Image ids, non-panoramas first, newest first inside both groups */
  ids: string[]
  images: NearImage[]
  /** How many images near the way were from the recent window */
  recentCount: number
  nearCount: number
  /** Chosen images that are on the way's side (or neutral); equals `images.length` without a side */
  onSideCount: number
  /**
   * Ids of the chosen images of which the side is known and is the task's side. Without a side all ids.
   * A tag that names an image for the side of the road takes its image from here.
   */
  sideIds: string[]
}

/**
 * The images of a task. With a side, only images of that side count (or images so close to the centre line
 * that the side cannot be told). The pool is the images of the recent window, or all images when the window
 * has fewer than `minRecent`. Ordinary photos are used first, panoramas only fill what is left.
 */
export function selectImages(
  allNear: NearImage[],
  options: {
    asOf: Date
    lengthM: number
    side?: Side | null
    params?: Partial<ImageParams>
    limit?: number
  },
): Selection {
  const params = { ...imageParams, ...options.params }
  const side = options.side ?? null
  const near = side
    ? allNear.filter((image) => onSide(image, side, params.sideMinOffsetM))
    : allNear
  const limit = Math.min(options.limit ?? params.limit, params.limit)
  const cutoff = recentCutoff(options.asOf, params.recentMonths)
  const recent = near.filter((image) => image.capturedAt >= cutoff)
  const pool = recent.length >= params.minRecent ? recent : near

  const flat = spreadAlong(
    pool.filter((image) => !image.isPano),
    options.lengthM,
    limit,
    { side, params },
  )
  const panos =
    flat.length < limit
      ? spreadAlong(
          pool.filter((image) => image.isPano),
          options.lengthM,
          limit - flat.length,
          { side, params },
        )
      : []
  const images = [...flat.toSorted(newestFirst), ...panos.toSorted(newestFirst)]
  return {
    ids: images.map((image) => image.id),
    images,
    recentCount: recent.length,
    nearCount: near.length,
    onSideCount: images.filter((image) => onSide(image, side, params.sideMinOffsetM)).length,
    sideIds: images
      .filter((image) => !side || onKnownSide(image, side, params.sideMinOffsetM))
      .map((image) => image.id),
  }
}

/** Ids in order, each once, at most `limit`. */
export function mergeIds(lists: string[][], limit: number) {
  return [...new Set(lists.flat())].slice(0, limit)
}
