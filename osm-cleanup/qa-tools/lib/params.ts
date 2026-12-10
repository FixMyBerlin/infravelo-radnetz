// Parameters shared by the QA analyses. They mirror the rules of the Befahrungsbedarf in infravelo-radnetz
// so that all analyses along the network mean the same ways.

/** Working CRS of all geometry work (metres). */
export const crs = 'EPSG:25833'

/** Buffer width in metres per `strassenklasse` of the network edge (about 95 % of cycle paths beside the road). */
export const bufferMByClass: Record<string, number> = {
  '0': 22,
  I: 22,
  II: 20,
  III: 15,
  IV: 12,
  V: 10,
}
/** Edges without a class, mostly stand-alone paths. */
export const bufferMDefault = 10

/** A way is "along the network" when at least this share of its length lies inside the buffers. */
export const minShare = 0.5
/** Shorter ways are dropped: half of all ways, but hardly any length. */
export const minLengthM = 20

/** Network attributes copied to every way, with the prefix `netz_`. */
export const networkColumns = [
  'lfd_nr',
  'element_nr',
  'radverkehrsnetz',
  'strassenklasse',
  'bezirksnummer',
  'strassenname',
  'hauptverkehrsstrasse',
  'bearbeitet_2025',
] as const
