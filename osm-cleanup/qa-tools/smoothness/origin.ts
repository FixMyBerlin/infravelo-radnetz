// Origin of the surface and smoothness values, from the `*_source` columns of TILDA
// (topic docs roads.yaml and bikelanes.yaml).

export const surfaceOrigin: Record<string, string> = {
  tag: 'osm',
  tag_transformed: 'osm',
  parent_highway_tag: 'von_strasse',
  parent_highway_tag_transformed: 'von_strasse',
}

export const smoothnessOrigin: Record<string, string> = {
  tag: 'osm',
  tag_normalized: 'osm',
  surface_to_smoothness: 'abgeleitet',
  tracktype_to_smoothness: 'abgeleitet',
  'mtb:scale_to_smoothness': 'abgeleitet',
  parent_highway_tag: 'von_strasse',
  parent_highway_tag_normalized: 'von_strasse',
  parent_highway_surface_to_smoothness: 'von_strasse_abgeleitet',
  parent_highway_tracktype_to_smoothness: 'von_strasse_abgeleitet',
  'parent_highway_mtb:scale_to_smoothness': 'von_strasse_abgeleitet',
}

/**
 * Smoothness that TILDA only estimated from the surface (e.g. asphalt gives good).
 * These ways are a list of their own: the surface is known, its condition is not.
 */
export const smoothnessFromSurface = new Set([
  'surface_to_smoothness',
  'parent_highway_surface_to_smoothness',
])

export const originValues = {
  surface: ['osm', 'von_strasse', 'fehlt', 'unbekannt'],
  smoothness: ['osm', 'von_strasse', 'abgeleitet', 'von_strasse_abgeleitet', 'fehlt', 'unbekannt'],
}

/** Origin of one value; an empty value is `fehlt`, a value that is not in the mapping `unbekannt`. */
export function originOf(source: string | null | undefined, mapping: Record<string, string>) {
  if (source === null || source === undefined || source === '') return 'fehlt'
  return mapping[source] ?? 'unbekannt'
}

export type Ampel = 'rot' | 'gelb' | 'blau' | 'gruen'

/**
 * Traffic light per way.
 * rot: surface is missing (then the smoothness is usually missing, too).
 * gelb: surface known, smoothness missing or only derived.
 * blau: both known, at least one value taken over from the assigned street.
 * gruen: both recorded directly on the way in OSM.
 */
export function trafficLight(surface: string, smoothness: string): Ampel {
  if (surface === 'fehlt') return 'rot'
  if (['fehlt', 'abgeleitet', 'von_strasse_abgeleitet'].includes(smoothness)) return 'gelb'
  if (surface === 'von_strasse' || smoothness === 'von_strasse') return 'blau'
  return 'gruen'
}
