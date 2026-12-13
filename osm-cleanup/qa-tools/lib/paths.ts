import { join } from 'node:path'

/** `osm-cleanup/qa-tools/` */
export const toolsRoot = join(import.meta.dir, '..')
/** Root of the infravelo-radnetz repository */
export const repoRoot = join(toolsRoot, '..', '..')

/** Absolute path of a file in the infravelo-radnetz repository. */
export function radnetzPath(relative: string) {
  return join(repoRoot, relative)
}

/** Outputs of infravelo-radnetz the lists read. */
export const radnetzFiles = {
  /** Datensatz C: the Radvorrangnetz only, one row per edge and direction */
  datensatzC: 'processing/output/aggregated_rvn_final.geojson.gz',
  /** Datensatz B: the snapped segments with their TILDA way */
  datensatzB: 'processing/output/snapping_converted_bikelanes.geojson.gz',
  /** Datensatz B of the whole REN+; its ways are the ways of the network (lib/network.ts) */
  datensatzBRen: 'processing/output/snapping_converted_bikelanes_ren.fgb',
  /** Districts of Berlin with number, name and delivery (Abgabe); the table of processing/helpers/bezirke.py */
  districts: 'data/Berlin Bezirke.gpkg',
  /** Folder with `Berlin Straßenabschnitte Detailnetz <date>.fgb` */
  detailnetzFolder: 'data',
} as const
