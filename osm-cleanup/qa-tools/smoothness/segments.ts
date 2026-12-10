import { query, sqlString, type Db } from '../lib/db.ts'

// Which ways the list looks at: segments of Datensatz B (the snapped segments with their TILDA way) on
// edge directions of Datensatz C whose cycling infrastructure is a track, a two-way track or another path.

export const cyclewayTypes = ['Hochbordradweg', 'Zweirichtungsradweg', 'Sonstige Wege'] as const
export type CyclewayType = (typeof cyclewayTypes)[number]

/** `fuehr` prefix to the type; the first entry that matches wins, so the two-way entries come first. */
const fuehrTypes: { fuehr: string; twoWay?: true; type: CyclewayType }[] = [
  { fuehr: 'Radweg', twoWay: true, type: 'Zweirichtungsradweg' },
  { fuehr: 'Radfahrstreifen', twoWay: true, type: 'Zweirichtungsradweg' },
  { fuehr: 'Geschützter Radfahrstreifen', twoWay: true, type: 'Zweirichtungsradweg' },
  { fuehr: 'Radweg', type: 'Hochbordradweg' },
  { fuehr: 'Gemeinsamer Geh- und Radweg', type: 'Sonstige Wege' },
  { fuehr: 'Gehweg mit Zusatzzeichen', type: 'Sonstige Wege' },
  { fuehr: 'Fußgängerzone', type: 'Sonstige Wege' },
  { fuehr: 'Sonstige Wege', type: 'Sonstige Wege' },
]

/**
 * Type of a `fuehr` text of Datensatz B or C, or null for every other kind (carriageway, lanes, crossings).
 * `fuehr` is matched as a prefix, so sign numbers in brackets do not matter. A two-way `Radfahrstreifen`
 * is a Zweirichtungsradweg, a one-way one is not in the list.
 */
export function cyclewayType(fuehr: string | null, verkehrsri: string | null): CyclewayType | null {
  if (!fuehr || fuehr.startsWith('Kreuzungsweg')) return null
  const twoWay = verkehrsri === 'Zweirichtungsverkehr'
  const entry = fuehrTypes.find(
    (candidate) => fuehr.startsWith(candidate.fuehr) && (!candidate.twoWay || twoWay),
  )
  return entry?.type ?? null
}

export type Segment = {
  tilda_id: string
  type: CyclewayType
  data_source: string | null
  bezirksnummer: string | null
  length_m: number
}

type SegmentRow = Omit<Segment, 'type'> & {
  fuehr: string
  verkehrsri: string | null
  edge_fuehr: string | null
  edge_verkehrsri: string | null
}

/**
 * Segments whose own type and whose edge direction's type (Datensatz C) are one of `cyclewayTypes`.
 * `skipped` counts the segments on such an edge direction whose own type is another one.
 */
export async function loadSegments(db: Db, files: { datensatzB: string; datensatzC: string }) {
  const rows = await query<SegmentRow>(
    db,
    `SELECT b.tilda_id, b.fuehr, b.verkehrsri, b.data_source, c.Bezirksnummer AS bezirksnummer,
       c.fuehr AS edge_fuehr, c.verkehrsri AS edge_verkehrsri,
       ST_Length(ST_Transform(b.geom, 'EPSG:4326', 'EPSG:25833', always_xy := true)) AS length_m
     FROM ST_Read(${sqlString(files.datensatzB)}) b
     JOIN ST_Read(${sqlString(files.datensatzC)}) c ON c.element_nr = b.element_nr AND c.ri = b.ri
     WHERE b.tilda_id IS NOT NULL`,
  )
  const segments: Segment[] = []
  let skipped = 0
  for (const row of rows) {
    if (!cyclewayType(row.edge_fuehr, row.edge_verkehrsri)) continue
    const type = cyclewayType(row.fuehr, row.verkehrsri)
    if (!type) {
      skipped++
      continue
    }
    segments.push({
      tilda_id: row.tilda_id,
      type,
      data_source: row.data_source,
      bezirksnummer: row.bezirksnummer,
      length_m: row.length_m,
    })
  }
  return { segments, skipped }
}
