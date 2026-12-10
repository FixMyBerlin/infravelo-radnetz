// Time estimate of a Maid task list: per task by kind, and by length (4 km per hour).

/** Mapping speed by length: kilometres of ways per hour. */
export const kmPerHour = 4

export type EstimateKind = { key: string; label: string; seconds: number }

export type Estimate = {
  aufgaben: number
  km: number
  minuten_je_art: Record<string, { aufgaben: number; sekunden_je_aufgabe: number; minuten: number }>
  stunden_nach_aufgaben: number
  stunden_nach_km: number
  sekunden_je_aufgabe_mittel: number
}

/** Sum of seconds per kind; `kindOf` picks the kind of each task. */
export function estimate<T>(
  items: T[],
  kinds: EstimateKind[],
  kindOf: (item: T) => string,
  lengthM: (item: T) => number,
): Estimate {
  const byKey = new Map(kinds.map((kind) => [kind.key, kind]))
  const result: Estimate['minuten_je_art'] = {}
  let seconds = 0
  let metres = 0
  for (const item of items) {
    const kind = byKey.get(kindOf(item))
    if (!kind) throw new Error(`no time for kind ${kindOf(item)}`)
    const entry = (result[kind.label] ??= {
      aufgaben: 0,
      sekunden_je_aufgabe: kind.seconds,
      minuten: 0,
    })
    entry.aufgaben++
    entry.minuten = round1((entry.aufgaben * kind.seconds) / 60)
    seconds += kind.seconds
    metres += lengthM(item)
  }
  const km = metres / 1000
  return {
    aufgaben: items.length,
    km: round1(km),
    minuten_je_art: result,
    stunden_nach_aufgaben: round1(seconds / 3600),
    stunden_nach_km: round1(km / kmPerHour),
    sekunden_je_aufgabe_mittel: items.length ? Math.round(seconds / items.length) : 0,
  }
}

function round1(value: number) {
  return Math.round(value * 10) / 10
}

/** One line for the log. */
export function estimateLine(result: Estimate) {
  return `${result.aufgaben} tasks, ${result.km} km: about ${result.stunden_nach_aufgaben} h by task (mean ${result.sekunden_je_aufgabe_mittel} s), ${result.stunden_nach_km} h by length at ${kmPerHour} km/h`
}
