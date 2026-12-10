// Time conditions in the OSM format, e.g. "30 @ (Mo-Fr 07:00-17:00)".

/** Removes all blanks and pads single-digit hours: "7:00 - 17:00" becomes "07:00-17:00". */
export function normTimes(text: string) {
  return text.replace(/\s+/g, '').replace(/(?<!\d)(\d):/g, '0$1:')
}

type SenatTimeFields = {
  wert_ves: number
  zeit_t: string | null
  tag_t: string | null
  dann_t: string | null
}

/** The only day text of the Senate data that has an exact OSM form (`Mo-Fr`). */
export const mondayToFriday = 'Montag bis Freitag'

/**
 * Timed or otherwise conditional Senate value; null for a permanent value. In the OSM format when the day
 * and time texts are known: `Mo-Fr` for "Montag bis Freitag", times as `HH:MM-HH:MM`. A text that has no
 * exact OSM form (another day text, a time like "-  - 06:00") is kept as it is, so the value still counts as
 * timed, and `isOsmCondition` is false for it.
 */
export function senatCondition(row: SenatTimeFields) {
  if (row.zeit_t !== null) {
    const days = row.tag_t === null ? '' : `${row.tag_t === mondayToFriday ? 'Mo-Fr' : row.tag_t} `
    return `${row.wert_ves} @ (${days}${normTimes(row.zeit_t)})`
  }
  if (row.dann_t === 'bei Nässe') return `${row.wert_ves} @ wet`
  return null
}

const hhmm = '(?:[01]\\d|2[0-4]):[0-5]\\d'
const conditionPart = new RegExp(`^\\d+ @ (?:wet|\\((?:Mo-Fr )?${hhmm}-${hhmm}\\))$`)

/** The text is a valid `maxspeed:conditional` of this list: parts "30 @ (Mo-Fr 07:00-17:00)" or "30 @ wet", joined by "; ". */
export function isOsmCondition(text: string | null | undefined) {
  if (!text) return false
  return text.split(';').every((part) => conditionPart.test(part.trim()))
}

/** OSM `maxspeed:conditional` in the same format as the Senate condition. */
export function normCondition(text: string | null | undefined) {
  if (text === null || text === undefined) return null
  const trimmed = text.trim()
  const match = /^(\d+)\s*@\s*\(?(.*?)\)?$/.exec(trimmed)
  if (!match) return trimmed
  const [, speed, when] = match
  return when === 'wet' ? `${speed} @ wet` : `${speed} @ (${normDays(normTimes(when ?? ''))})`
}

const capitalize = (day: string) => day.charAt(0).toUpperCase() + day.slice(1).toLowerCase()

/**
 * Puts the blank back between the days and the times that `normTimes` removed, as in the Senate condition:
 * "Mo-fr06:00-18:00" becomes "Mo-Fr 06:00-18:00".
 */
export function normDays(when: string) {
  const match = /^([A-Za-z]{2})(?:-([A-Za-z]{2}))?(\d.*)$/.exec(when)
  if (!match) return when
  const [, from, to, times] = match
  return `${capitalize(from!)}${to ? `-${capitalize(to)}` : ''} ${times}`
}

export type ConditionStatus =
  | 'nur_senat'
  | 'nur_osm'
  | 'gleich'
  | 'zeit_abweichend'
  | 'wert_abweichend'

export function conditionStatus(osm: string | null, senat: string | null): ConditionStatus | null {
  if (osm === null && senat === null) return null
  if (osm === null) return 'nur_senat'
  if (senat === null) return 'nur_osm'
  if (osm === senat) return 'gleich'
  if (osm.split('@')[0]?.trim() === senat.split('@')[0]?.trim()) return 'zeit_abweichend'
  return 'wert_abweichend'
}

/** All speeds named in a condition text: "30 @ (..); 50 @ wet" gives [30, 50]. */
export function conditionSpeeds(text: string | null | undefined) {
  return [...(text ?? '').matchAll(/(\d+)\s*@/g)].map((match) => Number(match[1]))
}
