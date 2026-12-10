// SurfaceAI suggestions per task: pure functions, no I/O.
// Input are the predictions of the images of a task (from `classify.py`), output one OSM `smoothness`
// value with a confidence level. `aggregate.ts` reads the files and writes `data/surfaceai.csv`.

/** Surface classes of the SurfaceAI type model. */
export type ModelSurface = 'asphalt' | 'concrete' | 'paving_stones' | 'sett' | 'unpaved'

/** Values of the task list's options. `excellent` of the models is suggested as `good` (see README). */
export const smoothnessScale = ['good', 'intermediate', 'bad', 'very_bad'] as const
export type Smoothness = (typeof smoothnessScale)[number]

/** OSM `surface` to the class of the SurfaceAI type model; values without a model are missing. */
export const osmToModelSurface: Record<string, ModelSurface> = {
  asphalt: 'asphalt',
  concrete: 'concrete',
  'concrete:plates': 'concrete',
  'concrete:lanes': 'concrete',
  paving_stones: 'paving_stones',
  'paving_stones:lanes': 'paving_stones',
  sett: 'sett',
  large_sett: 'sett',
  small_sett: 'sett',
  mosaic_sett: 'sett',
  cobblestone: 'sett',
  'cobblestone:flattened': 'sett',
  unhewn_cobblestone: 'sett',
  compacted: 'unpaved',
  fine_gravel: 'unpaved',
  gravel: 'unpaved',
  pebblestone: 'unpaved',
  ground: 'unpaved',
  dirt: 'unpaved',
  earth: 'unpaved',
  sand: 'unpaved',
  mud: 'unpaved',
  unpaved: 'unpaved',
}

/**
 * `null`: no surface in OSM, every predicted surface may count (the majority decides).
 * `undefined`: a surface the models do not know (`brick`, `wood`, `grass_paver`, `paved`, ...), no suggestion.
 */
export function modelSurfaceOf(osmSurface: string | null): ModelSurface | null | undefined {
  if (!osmSurface) return null
  return osmToModelSurface[osmSurface]
}

/**
 * Quality value of the models (1 excellent, 2 good, 3 intermediate, 4 bad, 5 very bad; regression) to the
 * option value. Rounded to the nearest class like SurfaceAI's `smoothness_from_quality`; 1 becomes `good`.
 */
export function smoothnessOfQuality(value: number): Smoothness {
  const rounded = Math.min(5, Math.max(1, Math.round(value)))
  return smoothnessScale[Math.max(0, rounded - 2)]!
}

/** Position on the option scale: good 0 ... very_bad 3. */
export function rankOf(value: string) {
  const normalized = normalizeSmoothness(value)
  return normalized ? smoothnessScale.indexOf(normalized) : -1
}

/** OSM values onto the four options: `excellent` is `good`, everything worse than `very_bad` is `very_bad`. */
export function normalizeSmoothness(value: string | null | undefined): Smoothness | null {
  if (!value) return null
  if (value === 'excellent' || value === 'very_good') return 'good'
  if (['horrible', 'very_horrible', 'impassable'].includes(value)) return 'very_bad'
  return (smoothnessScale as readonly string[]).includes(value) ? (value as Smoothness) : null
}

// --- One image ---

/** A prediction of one image, or of one view of a 360° photo. */
export type View = {
  view: string
  roadType: string
  roadProb: number
  surface: ModelSurface
  surfaceProb: number
  quality: number | null
}

export type ImagePrediction = {
  imageId: string
  capturedAt: number | null
  isPano: boolean
  views: View[]
}

export type TaskKind = {
  /** OSM `surface` of the way (or of the cycleway at the road) */
  surface: string | null
  /** Cycleway or sidewalk mapped on the road (`way-1-cycleway-left`): stricter rules */
  onRoadSide: boolean
}

export type SuggestParams = {
  /** Road types of the road-type model that may show the way */
  roadTypes: string[]
  /** For a cycleway on a road's side only these */
  roadTypesSide: string[]
  /** Minimum probability of the road type */
  minRoadProb: number
  minRoadProbSide: number
  /** Minimum probability of the predicted surface */
  minSurfaceProb: number
  /** Images older than this are not used (months before `asOf`) */
  maxAgeMonths: number
  /** A task without OSM surface: the most common predicted surface needs at least this share */
  minSurfaceShare: number
  /** High confidence: at least this many images agree with the suggested value */
  highMinAgree: number
  highMinAgreeSide: number
  /** High confidence: at least this share of the counted images agrees */
  highMinShare: number
  /** High confidence: mean surface probability of the counted images */
  highMinSurfaceProb: number
  /** High confidence: the median quality value is at least this far from the border of its class */
  highMinMargin: number
  /** High confidence: values the suggestion may have (for example only `bad` and worse) */
  highValues: Smoothness[]
  /** High confidence: OSM surfaces (model classes) the suggestion may be for */
  highSurfaces: ModelSurface[]
  /** Medium confidence: at least this many images agree and this share */
  mediumMinAgree: number
  mediumMinShare: number
}

export const suggestParams: SuggestParams = {
  roadTypes: ['cycleway', 'footway', 'path_unspecified'],
  roadTypesSide: ['cycleway'],
  minRoadProb: 0.5,
  minRoadProbSide: 0.7,
  minSurfaceProb: 0.7,
  maxAgeMonths: 60,
  minSurfaceShare: 2 / 3,
  highMinAgree: 4,
  highMinAgreeSide: 5,
  highMinShare: 0.75,
  highMinSurfaceProb: 0.85,
  highMinMargin: 0.1,
  highValues: ['good', 'intermediate', 'bad', 'very_bad'],
  highSurfaces: ['asphalt', 'concrete', 'paving_stones', 'sett', 'unpaved'],
  mediumMinAgree: 2,
  mediumMinShare: 0.5,
}

export type Counted = {
  imageId: string
  capturedAt: number | null
  isPano: boolean
  view: View
  value: Smoothness
}

/**
 * The view of an image that may count for the task, or null. A normal photo has one view; of a 360° photo
 * the view with the most certain surface among those that show the right kind of way.
 */
export function usableView(
  image: ImagePrediction,
  expected: ModelSurface | null,
  kind: TaskKind,
  params: SuggestParams,
): View | null {
  const roadTypes = kind.onRoadSide ? params.roadTypesSide : params.roadTypes
  const minRoadProb = kind.onRoadSide ? params.minRoadProbSide : params.minRoadProb
  const usable = image.views.filter(
    (view) =>
      view.quality !== null &&
      roadTypes.includes(view.roadType) &&
      view.roadProb >= minRoadProb &&
      view.surfaceProb >= params.minSurfaceProb &&
      (expected === null || view.surface === expected),
  )
  return (
    usable.toSorted((a, b) => b.surfaceProb * b.roadProb - a.surfaceProb * a.roadProb)[0] ?? null
  )
}

// --- One task ---

export type Level = 'high' | 'medium' | 'low'

export type Suggestion = {
  value: Smoothness | null
  level: Level
  /** 0 to 1: agreeing share times mean surface probability */
  confidence: number
  /** Images of the task with a prediction */
  images: number
  /** Images that count (right kind of way, right surface, recent) */
  counted: number
  /** Counted images in the class of the suggestion */
  agreeing: number
  /** Median quality value of the counted images */
  median: number | null
  /** Surface class the images were counted for */
  surface: ModelSurface | null
  /** Counted images two or more classes away from the suggestion */
  outliers: number
  /** The image that shows the suggestion best */
  bestImage: string | null
  /** Why there is no high confidence (for the log and the evaluation) */
  reason: string
}

function median(values: number[]) {
  const sorted = values.toSorted((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[middle]! : (sorted[middle - 1]! + sorted[middle]!) / 2
}

/** Distance of a quality value to the nearest border of its class (0 to 0.5); 1 and 5 are open at the end. */
export function classMargin(value: number) {
  if (value <= 2.5) return Math.min(0.5, 2.5 - value)
  if (value >= 4.5) return Math.min(0.5, value - 4.5)
  return 0.5 - Math.abs(value - Math.round(value))
}

const empty = (
  images: number,
  reason: string,
  surface: ModelSurface | null = null,
): Suggestion => ({
  value: null,
  level: 'low',
  confidence: 0,
  images,
  counted: 0,
  agreeing: 0,
  median: null,
  surface,
  outliers: 0,
  bestImage: null,
  reason,
})

export function suggest(
  images: ImagePrediction[],
  kind: TaskKind,
  options: { asOf: Date; params?: Partial<SuggestParams> },
): Suggestion {
  const params = { ...suggestParams, ...options.params }
  const expected = modelSurfaceOf(kind.surface)
  if (expected === undefined) return empty(images.length, 'surface without model')
  const cutoff = new Date(options.asOf)
  cutoff.setUTCMonth(cutoff.getUTCMonth() - params.maxAgeMonths)
  const recent = images.filter(
    (image) => image.capturedAt === null || image.capturedAt >= cutoff.getTime(),
  )

  let counted: Counted[] = []
  for (const image of recent) {
    const view = usableView(image, expected, kind, params)
    if (view) counted.push({ ...image, view, value: smoothnessOfQuality(view.quality!) } as Counted)
  }
  let surface = expected
  if (expected === null && counted.length > 0) {
    // No surface in OSM: the images of the most common predicted surface count
    const bySurface = new Map<ModelSurface, number>()
    for (const entry of counted)
      bySurface.set(entry.view.surface, (bySurface.get(entry.view.surface) ?? 0) + 1)
    const [top, count] = [...bySurface].toSorted((a, b) => b[1] - a[1])[0]!
    if (count / counted.length < params.minSurfaceShare)
      return empty(images.length, 'predicted surfaces disagree')
    surface = top
    counted = counted.filter((entry) => entry.view.surface === top)
  }
  if (counted.length === 0) return empty(images.length, 'no usable image', surface)

  const middle = median(counted.map((entry) => entry.view.quality!))
  const value = smoothnessOfQuality(middle)
  const rank = rankOf(value)
  const agreeing = counted.filter((entry) => entry.value === value)
  const outliers = counted.filter((entry) => Math.abs(rankOf(entry.value) - rank) >= 2).length
  const share = agreeing.length / counted.length
  const meanSurfaceProb =
    counted.reduce((sum, entry) => sum + entry.view.surfaceProb, 0) / counted.length
  const confidence = Math.round(share * meanSurfaceProb * 1000) / 1000
  const margin = classMargin(middle)
  const minAgree = kind.onRoadSide ? params.highMinAgreeSide : params.highMinAgree

  const failed: string[] = []
  if (agreeing.length < minAgree) failed.push(`${agreeing.length} of ${minAgree} images agree`)
  if (share < params.highMinShare) failed.push(`share ${share.toFixed(2)}`)
  if (outliers > 0) failed.push(`${outliers} images two classes away`)
  if (meanSurfaceProb < params.highMinSurfaceProb)
    failed.push(`surface probability ${meanSurfaceProb.toFixed(2)}`)
  if (margin < params.highMinMargin) failed.push(`median ${middle.toFixed(2)} near a border`)
  if (!params.highValues.includes(value)) failed.push(`value ${value} not allowed`)
  if (surface && !params.highSurfaces.includes(surface))
    failed.push(`surface ${surface} not allowed`)
  const level: Level =
    failed.length === 0
      ? 'high'
      : agreeing.length >= params.mediumMinAgree && share >= params.mediumMinShare
        ? 'medium'
        : 'low'

  // Best image: an agreeing normal photo before a 360° photo, then the newest, then the most certain
  const best = agreeing.toSorted(
    (a, b) =>
      Number(a.isPano) - Number(b.isPano) ||
      (b.capturedAt ?? 0) - (a.capturedAt ?? 0) ||
      b.view.surfaceProb - a.view.surfaceProb,
  )[0]

  return {
    value,
    level,
    confidence,
    images: images.length,
    counted: counted.length,
    agreeing: agreeing.length,
    median: Math.round(middle * 1000) / 1000,
    surface,
    outliers,
    bestImage: best?.imageId ?? null,
    reason: failed.join('; '),
  }
}
