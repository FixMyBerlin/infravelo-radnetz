import { params } from './params.ts'

/** Python-style rounding: halves go to the even number. */
export function roundHalfEven(value: number) {
  const floor = Math.floor(value)
  const diff = value - floor
  if (diff < 0.5) return floor
  if (diff > 0.5) return floor + 1
  return floor % 2 === 0 ? floor : floor + 1
}

/** Whole km/h; walking speeds (3, 5, 7) all become 7. Empty and non-numeric values become null. */
export function normSpeed(value: number | string | null | undefined) {
  if (value === null || value === undefined || value === '') return null
  const number = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(number)) return null
  const speed = roundHalfEven(number)
  return (params.walkSpeeds as readonly number[]).includes(speed) ? params.walkSpeed : speed
}

/** Leading integer of an OSM value such as "30" or "30 mph"; null for "walk" and the like. */
export function leadingSpeed(text: string | null | undefined) {
  const match = /^\s*(\d+)/.exec(text ?? '')
  return match ? normSpeed(Number(match[1])) : null
}

/** `maxspeed` plus the directional values (`maxspeed:forward`, `maxspeed:backward`). */
export function osmAlternatives(row: {
  maxspeed: number | null
  forward: string | null
  backward: string | null
}) {
  const values = new Set<number>()
  for (const value of [
    normSpeed(row.maxspeed),
    leadingSpeed(row.forward),
    leadingSpeed(row.backward),
  ]) {
    if (value !== null) values.add(value)
  }
  return values
}
