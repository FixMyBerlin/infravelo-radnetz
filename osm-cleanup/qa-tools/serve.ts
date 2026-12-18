import { readdir } from 'node:fs/promises'
import { join } from 'node:path'
import { flagValue, log, today } from './lib/cli.ts'
import { exists } from './lib/inputs.ts'
import { localMaidUrl, maidLink, monthsBefore, type MaidView } from './lib/maid-link.ts'

// Serves the task lists on this computer and prints Maid links that open them with the view of
// each list. Maid fetches `tasks=<address>` itself; `http:` is allowed for localhost only, and the
// answer needs a CORS header, which this server sends.

const maxspeedDir = join(import.meta.dir, '..', 'maxspeed-2026-12', 'maid')
const smoothnessDir = join(import.meta.dir, '..', 'smoothness-2026-12', 'maid')
const groundSettDir = join(import.meta.dir, '..', 'ground-sett-2026-12', 'maid')

/** Months of photos shown on the map: the same window as the image choice of the lists. */
const photoMonths = 24

/** TILDA upload shown under the streets: the whole network, filtered to the Radvorrangnetz. */
const networkLayers = [
  'https://tilda-geo.de/api/uploads/infravelo-ren-netz.pmtiles;name:Radvorrangnetz;color:c800ff;filter:radverkehrsnetz=Radvorrangnetz',
]

/** Map filters that leave the streets editable and hide or lock the rest. */
const streetOnlyFilters = [
  'past_future:readonly',
  'address_points:hidden',
  'building_parts:hidden',
  'indoor:hidden',
  'pistes:readonly',
  'aerialways:hidden',
  'power:hidden',
  'water:hidden',
  'area_highway:readonly',
  'rail:hidden',
  'buildings:hidden',
  'landuse:hidden',
  'shops:hidden',
  'points:hidden',
  'others:readonly',
]

export const lists: { name: string; file: string; view: (asOf: string) => MaidView }[] = [
  // One list per package of the maxspeed tasks
  ...(await readdir(maxspeedDir).catch(() => []))
    .filter((name) => name.endsWith('.json'))
    .toSorted()
    .map((name) => ({
      name: name.replace(/^rvn-/, '').replace(/-2026-12|\.json$/g, ''),
      file: join(maxspeedDir, name),
      // Tobias' view for the speed check: max speed lens, Berlin aerial imagery, everything that is
      // not the street hidden or read-only, Mapillary photos with the sign dots
      view: (asOf: string): MaidView => ({
        lens: 'maxspeed',
        photoOverlay: ['mapillary', 'mapillary-signs'],
        photoType: 'flat,panoramic',
        photosFrom: monthsBefore(asOf, photoMonths),
        background: 'Berlin-2026',
        overlays: 'none',
        filters: streetOnlyFilters,
        data: networkLayers,
        comment: 'Höchstgeschwindigkeit mit Mapillary-Bildern geprüft #fmc-vorrangnetz',
        source: 'mapillary',
      }),
    })),
  // One list per package of the smoothness tasks
  ...(await readdir(smoothnessDir).catch(() => []))
    .filter((name) => name.endsWith('.json'))
    .toSorted()
    .map((name) => ({
      name: name.replace(/^rvn-/, '').replace(/-2026-12|\.json$/g, ''),
      file: join(smoothnessDir, name),
      view: (asOf: string): MaidView => ({
        lens: 'bike-infrastructure',
        photoOverlay: ['mapillary'],
        photoType: 'flat',
        photosFrom: monthsBefore(asOf, photoMonths),
        comment: 'Oberflächenzustand (smoothness) mit Mapillary-Bildern bewertet',
        source: 'mapillary',
      }),
    })),
  {
    name: 'ground-sett',
    file: join(groundSettDir, 'berlin-ground-sett-2026-12.json'),
    view: (): MaidView => ({
      photoOverlay: ['mapillary'],
      photoType: 'flat,panoramic',
      // The first place was ground in March 2025
      photosFrom: '2025-04-01',
      comment: 'Geschliffenes Kopfsteinpflaster mit Mapillary-Bildern geprüft',
      source: 'mapillary',
    }),
  },
]

async function main() {
  const port = Number(flagValue('port') ?? 8787)
  const maidUrl = flagValue('maid') ?? localMaidUrl
  const asOf = flagValue('as-of') ?? today()
  const files = new Map<string, string>()
  for (const list of lists) {
    if (!(await exists(list.file))) {
      log('serve', `${list.name}: no file yet, run bun run qa-${list.name}-tasks`)
      continue
    }
    files.set(`/${list.name}.geojson`, list.file)
  }
  Bun.serve({
    hostname: '127.0.0.1',
    port,
    fetch(request) {
      const headers = { 'Access-Control-Allow-Origin': '*' }
      const file = files.get(new URL(request.url).pathname)
      if (!file) return new Response('not found', { status: 404, headers })
      return new Response(Bun.file(file), {
        headers: { ...headers, 'Content-Type': 'application/geo+json' },
      })
    },
  })
  for (const list of lists) {
    if (!files.has(`/${list.name}.geojson`)) continue
    const address = `http://localhost:${port}/${list.name}.geojson`
    log('serve', `${list.name}: ${maidLink(maidUrl, address, list.view(asOf))}`)
  }
  log('serve', 'stop with Ctrl+C')
}

if (import.meta.main) await main()
