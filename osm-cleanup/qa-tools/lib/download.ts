import { config } from './config.ts'

/**
 * Loads `url` into the file `path`. Errors name only `label`: the URL can carry an API key, and
 * Bun's fetch errors carry the URL.
 */
export async function fetchToFile(url: string, path: string, label: string, init?: RequestInit) {
  const response = await fetch(url, init).catch(() => {
    throw new Error(`Download failed for ${label}`)
  })
  if (!response.ok) throw new Error(`${response.status} ${response.statusText} for ${label}`)
  await Bun.write(path, response)
  return response
}

/** GetFeature request of a Berlin WFS as GeoJSON in the working CRS. */
export function wfsUrl(url: string, typeName: string) {
  const params = new URLSearchParams({
    SERVICE: 'WFS',
    VERSION: '2.0.0',
    REQUEST: 'GetFeature',
    TYPENAMES: typeName,
    OUTPUTFORMAT: 'application/json',
    SRSNAME: config.crs,
  })
  return `${url}?${params}`
}

export function tildaApiKey() {
  const apiKey = process.env.ATLAS_API_KEY_PRODUCTION
  if (!apiKey) throw new Error('ATLAS_API_KEY_PRODUCTION is missing in .env')
  return apiKey
}

/** TILDA export of one table for the Berlin bounding box, as FlatGeobuf. Holds the API key. */
export function tildaExportUrl(table: string) {
  const { minlon, minlat, maxlon, maxlat } = config.tilda.bboxBerlin
  const params = new URLSearchParams({
    minlon: String(minlon),
    minlat: String(minlat),
    maxlon: String(maxlon),
    maxlat: String(maxlat),
    format: 'fgb',
  })
  return `${config.tilda.exportUrl}/${table}?${params}&apiKey=${tildaApiKey()}`
}

/** The response file name carries the data date, e.g. roads_2026-11-17.fgb. */
export function exportFileName(response: Response) {
  return response.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1]
}
