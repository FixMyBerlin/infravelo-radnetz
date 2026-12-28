import { readdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { toolsRoot } from '../lib/paths.ts'

/** Checked ways that still differ from the Senate; kept by hand, next to the lists. */
export const reviewsFile = join(toolsRoot, '..', 'maxspeed-2026-12', 'geprueft.csv')
/** Files with the ignored tasks as Maid exports them, one per package. */
export const ignoredDir = join(toolsRoot, '..', 'maxspeed-2026-12', 'ignoriert')

export type Review = {
  wayId: number
  /**
   * `osm_stimmt`: no task any more; `nochmal`: a task again, `hinweis` says why;
   * `vor_ort`: ignored in Maid because images do not settle it, no task, to be checked on site
   */
  ergebnis: 'osm_stimmt' | 'nochmal' | 'vor_ort'
  hinweis: string
}

/** Lines `way_id;ergebnis;hinweis` below a header. */
export function parseReviews(text: string) {
  const reviews = new Map<number, Review>()
  for (const line of text.trim().split('\n').slice(1)) {
    const [id, ergebnis, ...hinweis] = line.split(';')
    const wayId = Number(id)
    if (!Number.isInteger(wayId) || (ergebnis !== 'osm_stimmt' && ergebnis !== 'nochmal')) {
      throw new Error(`geprueft.csv: cannot read "${line}"`)
    }
    if (reviews.has(wayId)) throw new Error(`geprueft.csv: way ${wayId} twice`)
    reviews.set(wayId, { wayId, ergebnis, hinweis: hinweis.join(';') })
  }
  return reviews
}

/** Ways of an export of ignored tasks (Maid list menu "⋯"). */
export function parseIgnored(text: string) {
  const { list_id, ignored } = JSON.parse(text) as {
    list_id: string
    ignored: { task_id: string; title: string; osm: string[] }[]
  }
  return ignored.map(({ task_id, title, osm }): Review => {
    const wayId = Number(/^way\/(\d+)$/.exec(osm[0] ?? '')?.[1])
    if (osm.length !== 1 || !wayId) throw new Error(`${list_id}: cannot read the way of ${task_id}`)
    return { wayId, ergebnis: 'vor_ort', hinweis: title }
  })
}

/** A line in geprueft.csv is the later decision, so it wins over an ignored task. */
export function mergeReviews(reviews: Map<number, Review>, ignored: Review[]) {
  return new Map([...ignored.map((review) => [review.wayId, review] as const), ...reviews])
}

export async function readReviews() {
  const names = (await readdir(ignoredDir)).filter((name) => name.endsWith('.json'))
  const ignored = await Promise.all(
    names.map(async (name) => parseIgnored(await readFile(join(ignoredDir, name), 'utf8'))),
  )
  return mergeReviews(parseReviews(await readFile(reviewsFile, 'utf8')), ignored.flat())
}
