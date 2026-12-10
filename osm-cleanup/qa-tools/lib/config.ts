// Sources the lists load. Secrets go to `.env` in this folder.

export const config = {
  wfs: {
    senatMaxspeed: {
      url: 'https://gdi.berlin.de/services/wfs/tempolimits',
      typeName: 'tempolimits:hoechstgeschwindigkeit',
    },
  },
  tilda: {
    exportUrl: 'https://tilda-geo.de/api/export/deutschland',
    bboxBerlin: { minlon: 13.08, minlat: 52.33, maxlon: 13.77, maxlat: 52.68 },
  },
  crs: 'EPSG:25833',
} as const
