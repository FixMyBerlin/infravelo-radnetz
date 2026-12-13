import { query, sqlString, type Db } from './db.ts'
import { radnetzFiles, radnetzPath } from './paths.ts'

export type District = { bezirksnummer: string; name: string; abgabeNr: number; abgabe: string }

/**
 * The districts of Berlin with their delivery (Abgabe), from `data/Berlin Bezirke.gpkg`, the GeoPackage the processing
 * intersects with. The same table as `processing/helpers/bezirke.py`; no list of districts is kept in code.
 */
export async function loadDistricts(db: Db, path = radnetzPath(radnetzFiles.districts)) {
  const rows = await query<District>(
    db,
    `SELECT bezirksnummer, namgem AS name, abgabe_nr::INTEGER AS abgabeNr, abgabe
     FROM ST_Read(${sqlString(path)}) ORDER BY bezirksnummer`,
  )
  return rows
}

/** Bezirksnummer -> name, e.g. `{ '01': 'Mitte' }`. */
export function districtNames(districts: District[]) {
  return Object.fromEntries(districts.map((d) => [d.bezirksnummer, d.name]))
}
