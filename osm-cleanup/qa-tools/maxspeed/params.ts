// Parameters of the maxspeed comparison (OSM via TILDA against the Senate speed limits).

export const params = {
  /** One point every `stepM` metres along the OSM ways, in the middle of each piece. */
  stepM: 50,
  /** Point to Detailnetz or Senate line. */
  maxDistanceM: 20,
  /** Lines must run roughly parallel (no side streets at junctions). */
  maxAngleDeg: 30,
  /**
   * The Senate draws one line per direction 2.5 m beside the Detailnetz edge. A Senate line counts for a
   * point when it is at most this much farther away than the edge itself.
   */
  senatExtraM: 4,
  /**
   * A Senate line that has an `elem_nr` belongs to the Detailnetz edge of the same `element_nr`, however far
   * beside the edge it is drawn; this is only the largest distance that still counts (sanity check).
   */
  senatElemMaxM: 15,
  /**
   * A way whose points are farther than this (median) from the Detailnetz edge they matched is probably a
   * carriageway that is not in the Detailnetz (the second carriageway of a dual one), which took the edge of
   * the main carriageway. Where the Senate side is the implicit 50 there, it does not become a task.
   */
  farFromEdgeM: 10,
  /** The Senate lists only exceptions: no line on a Detailnetz edge means 50. */
  defaultSpeed: 50,
  /** Walking speed: Senate mostly 5, TILDA 7 (`maxspeed=walk`). */
  walkSpeeds: [3, 5, 7],
  walkSpeed: 7,
  /** Signs that Mapillary saw within this many months. */
  mapillaryMonths: 24,
} as const

/** Mapillary signs and API tiles. */
export const mapillaryParams = {
  /** A sign belongs to a section when it is at most this far away. */
  signDistanceM: 25,
  /** With the API's `aligned_direction` a sign counts when it is at most this much turned from the road. */
  signMaxAngleDeg: 45,
  tileDeg: 0.02,
  /** Boxes are not split below this size. */
  minTileDeg: 0.0025,
  /** The API answers with at most this many objects per request; full answers are split into four. */
  apiLimit: 2000,
  workers: 8,
  apiUrl: 'https://graph.mapillary.com/map_features',
  /** All Mapillary detections of Berlin as GeoParquet: https://github.com/vizsim/mapillary_trafficsigns */
  vizsimUrl:
    'https://data.vizsim.de/mapillary_trafficsigns/mapillary_traffic-signs_DE-BE_latest.parquet',
} as const

/** TILDA export of the region infravelo (routing network). */
export const routingUrl = 'https://tilda-geo.de/api/export/infravelo/routing'

/** Roads that are compared: carriageways and bicycle roads. Driveways, pedestrian zones and tracks are not. */
export const roadExcludePrefixes = ['service', 'pedestrian', 'track'] as const
export const bicycleRoadPrefix = 'bicycleRoad'

export const maxspeedStatus = {
  same: 'gleich',
  differs: 'abweichend',
  osmMissing: 'osm_fehlt',
  noDetailnetz: 'kein_detailnetz',
  /** Deviation that only comes from `maxspeed:forward/backward` (Senate has a value per direction). */
  perDirection: 'richtungsbezogen',
  /** Deviation that only comes from `maxspeed:conditional` (timed value on one side, permanent on the other). */
  timeLimited: 'zeitlich_begrenzt',
} as const

/**
 * Statuses that need a decision and go to the Mapillary check and the check list. A way without an OSM
 * value (`osm_fehlt`) is in the list like a deviation, as in the earlier analysis.
 */
export const checkStatuses = [maxspeedStatus.differs, maxspeedStatus.osmMissing] as const

/** Statuses of cases that come from how OSM records the value; they are not errors. */
export const recordingStatuses = [maxspeedStatus.perDirection, maxspeedStatus.timeLimited] as const

export const sqlList = (values: readonly string[]) => values.map((value) => `'${value}'`).join(', ')
