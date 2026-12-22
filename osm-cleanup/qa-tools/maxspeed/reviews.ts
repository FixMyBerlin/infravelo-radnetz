import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { toolsRoot } from '../lib/paths.ts'

/** Checked ways that still differ from the Senate; kept by hand, next to the lists. */
export const reviewsFile = join(toolsRoot, '..', 'maxspeed-2026-12', 'geprueft.csv')

export type Review = {
  wayId: number
  /** `osm_stimmt`: no task any more; `nochmal`: a task again, `hinweis` says why */
  ergebnis: 'osm_stimmt' | 'nochmal'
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

export async function readReviews() {
  return parseReviews(await readFile(reviewsFile, 'utf8'))
}
