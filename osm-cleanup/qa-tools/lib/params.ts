// Parameters shared by the QA analyses. The ways of the network are the ways Datensatz B names (lib/network.ts).

/** Working CRS of all geometry work (metres). */
export const crs = 'EPSG:25833'

/** Attributes of Datensatz B copied to every way, with the prefix `netz_` (lib/network.ts). */
export const networkColumns = [
  'element_nr',
  'radverkehrsnetz',
  'bezirksnummer',
  'strassenname',
  'hauptverkehrsstrasse',
] as const
