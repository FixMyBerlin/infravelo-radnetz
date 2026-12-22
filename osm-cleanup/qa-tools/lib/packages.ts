// Split a task list into packages of about the same mapping time, each a run of neighbouring districts.

/** The districts in a ring: each one borders the next, and the last borders the first. */
export const districtRing = ['05', '04', '06', '07', '08', '09', '10', '11', '02', '01', '03', '12']

/** Hours of one package: 3 workdays of 4 hours. */
export const packageHours = 12

export type Package = { districts: string[]; hours: number }

/**
 * Cuts the ring of districts into `count` runs of neighbouring districts so that the longest run has
 * as few hours as possible. Districts without hours stay in the run they lie in.
 */
export function cutRing(hoursByDistrict: Map<string, number>, count: number): Package[] {
  const ring = districtRing
  const n = ring.length
  if (count <= 1) {
    return [{ districts: [...ring], hours: sum(ring.map((d) => hoursByDistrict.get(d) ?? 0)) }]
  }
  let best: Package[] | null = null
  let bestScore = Infinity
  // Every start of the ring and every set of count - 1 cuts after it
  for (let start = 0; start < n; start++) {
    const order = [...ring.slice(start), ...ring.slice(0, start)]
    for (const cuts of combinations(n - 1, count - 1)) {
      const bounds = [0, ...cuts.map((cut) => cut + 1), n]
      const packages = bounds.slice(0, -1).map((from, i) => {
        const districts = order.slice(from, bounds[i + 1])
        return { districts, hours: sum(districts.map((d) => hoursByDistrict.get(d) ?? 0)) }
      })
      const hours = packages.map((p) => p.hours)
      // Longest package first, then the spread
      const score = Math.max(...hours) * 1000 + (Math.max(...hours) - Math.min(...hours))
      if (score < bestScore) {
        bestScore = score
        best = packages
      }
    }
  }
  return best!
}

/** The same packages, numbered from the one that holds `district`. */
export function startWith(packages: Package[], district: string) {
  const at = packages.findIndex((pack) => pack.districts.includes(district))
  return at < 1 ? packages : [...packages.slice(at), ...packages.slice(0, at)]
}

/** Number of packages for a total: about `hours` each. */
export function packageCount(totalHours: number, hours = packageHours) {
  return Math.max(1, Math.round(totalHours / hours))
}

/** All sorted choices of `k` numbers from 0 to `n - 1`. */
export function* combinations(n: number, k: number, from = 0): Generator<number[]> {
  if (k === 0) {
    yield []
    return
  }
  for (let i = from; i <= n - k; i++) {
    for (const rest of combinations(n, k - 1, i + 1)) yield [i, ...rest]
  }
}

function sum(values: number[]) {
  return values.reduce((a, b) => a + b, 0)
}

/** Names of the districts of a package; `names` from lib/districts.ts. */
export function packageName(districts: string[], names: Record<string, string>) {
  return districts.map((d) => names[d] ?? d).join(', ')
}
