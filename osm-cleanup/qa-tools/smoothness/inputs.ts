import { join } from 'node:path'
import { resolveInput, tildaSpec } from '../lib/inputs.ts'
import { radnetzFiles, radnetzPath } from '../lib/paths.ts'

const dataDir = join(import.meta.dir, 'data')

/** Datensatz B and C, read by DuckDB straight from the gzipped outputs of this repository. */
export const radnetzInputs = {
  datensatzB: `/vsigzip/${radnetzPath(radnetzFiles.datensatzB)}`,
  datensatzC: `/vsigzip/${radnetzPath(radnetzFiles.datensatzC)}`,
}

/** TILDA export of one table in `data/`, loaded when it is missing (`--refresh` loads it again). */
export async function tildaPath(table: string) {
  return (await resolveInput(dataDir, tildaSpec(table))).path
}
