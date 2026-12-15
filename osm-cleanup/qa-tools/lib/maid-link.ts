// Maid links that open a task list with the view each list starts with. A task file cannot set the map
// style, the photos or the background (Maid `packages/tasks/FORMAT.md`); Maid's URL parameters can
// (Maid `docs/architecture/08-url-state.md`).

/** Maid bicycle app, started with `bun run dev` in `apps/maid-bicycle` of the Maid repository. */
export const localMaidUrl = 'http://localhost:5176/'

export type MaidView = {
  /** Map style; `bike-infrastructure` is TILDA's bicycle classification with sign icons (maid-bicycle only), `maxspeed` colours streets by speed */
  lens?: string
  /** Photo providers and the Mapillary sign dots, e.g. `mapillary`, `mapillary-signs` */
  photoOverlay?: string[]
  /** `flat`, `panoramic` or `flat,panoramic` */
  photoType?: 'flat' | 'panoramic' | 'flat,panoramic'
  /** Day `YYYY-MM-DD` from which photos are shown; no end */
  photosFrom?: string
  /** Background imagery id, e.g. `Berlin-2026` */
  background?: string
  /** Overlay imagery ids; `none` for no overlay */
  overlays?: string
  /** Map feature filters, `<filter>:<hidden|readonly>`, e.g. `buildings:readonly` */
  filters?: string[]
  /** Data layers with their options, in the notation of Maid's `docs/architecture/08-url-state.md`, "Data layers in a link" */
  data?: string[]
  /** Changeset comment, hashtags and source, read once at start */
  comment?: string
  hashtags?: string
  source?: string
}

/** Link with `tasks=<address>` and the view. Maid takes `https:` addresses, or `http:` on this computer. */
export function maidLink(maidUrl: string, tasksUrl: string, view: MaidView) {
  const url = new URL(maidUrl)
  url.searchParams.set('tasks', tasksUrl)
  if (view.lens) url.searchParams.set('lens', view.lens)
  if (view.photoOverlay?.length) url.searchParams.set('photo_overlay', view.photoOverlay.join(','))
  if (view.photoType) url.searchParams.set('photo_type', view.photoType)
  if (view.photosFrom) url.searchParams.set('photo_dates', `${view.photosFrom}_`)
  if (view.background) url.searchParams.set('bg', view.background)
  if (view.overlays) url.searchParams.set('overlays', view.overlays)
  if (view.filters?.length) url.searchParams.set('filters', view.filters.join(','))
  if (view.data?.length) url.searchParams.set('data', view.data.join(','))
  if (view.comment) url.searchParams.set('comment', view.comment)
  if (view.hashtags) url.searchParams.set('hashtags', view.hashtags)
  if (view.source) url.searchParams.set('source', view.source)
  return url.toString()
}

/** The day `months` months before `asOf`, as `YYYY-MM-DD`. */
export function monthsBefore(asOf: string, months: number) {
  const date = new Date(`${asOf}T00:00:00Z`)
  date.setUTCMonth(date.getUTCMonth() - months)
  return date.toISOString().slice(0, 10)
}
