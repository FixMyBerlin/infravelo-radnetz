import { copyFile, mkdir, readdir, readFile, stat, writeFile } from 'node:fs/promises'
import { basename, join } from 'node:path'
import { log, refresh } from './cli.ts'
import { config } from './config.ts'
import {
  exportFileName,
  fetchToFile as fetchFile,
  tildaApiKey,
  tildaExportUrl,
  wfsUrl,
} from './download.ts'
import { radnetzFiles, radnetzPath } from './paths.ts'

export type InputInfo = { source: string; loadedAt: string }

/** One input file of an analysis. */
export type InputSpec = {
  /** File name inside the analysis' own `data/` folder. A file placed there by hand is used as it is. */
  name: string
  /** Loads the file into `target`; returns where it came from. Without it a missing file is an error. */
  load?: (target: string) => Promise<string>
}

export async function exists(path: string) {
  return stat(path).then(
    () => true,
    () => false,
  )
}

/**
 * Finds an input in its own data folder, else loads it. `--refresh` loads files again.
 * Returns the path and keeps a `sources.json` in the data folder for the statistics.
 */
export async function resolveInput(dataDir: string, spec: InputSpec) {
  await mkdir(dataDir, { recursive: true })
  const manifestPath = join(dataDir, 'sources.json')
  const manifest: Record<string, InputInfo> = (await exists(manifestPath))
    ? JSON.parse(await readFile(manifestPath, 'utf8'))
    : {}
  const own = join(dataDir, spec.name)

  const reload = refresh && spec.load !== undefined
  if (!reload && (await exists(own))) {
    log('input', `keep ${spec.name}`)
    return { path: own, info: manifest[spec.name] ?? { source: 'data folder', loadedAt: '?' } }
  }
  if (!spec.load) {
    throw new Error(`${own} is missing. Put the file there.`)
  }
  const source = await spec.load(own)
  manifest[spec.name] = { source, loadedAt: new Date().toISOString() }
  await writeFile(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`)
  log('input', `loaded ${spec.name} (${source})`)
  return { path: own, info: manifest[spec.name]! }
}

/** Loads `url` into the file `target`; errors name only the file, the URL can carry an API key. */
export function fetchToFile(url: string, target: string, init?: RequestInit) {
  return fetchFile(url, target, basename(target), init)
}

/** Senate speed limits (WFS) as GeoJSON. */
export async function loadSenatWfs(target: string) {
  const { url, typeName } = config.wfs.senatMaxspeed
  await fetchToFile(wfsUrl(url, typeName), target)
  return `${url} ${typeName}`
}

/** TILDA export of one table for Berlin. */
export async function loadTildaTable(table: string, target: string) {
  const response = await fetchToFile(tildaExportUrl(table), target)
  return `TILDA export ${exportFileName(response) ?? table}`
}

export { exportFileName, tildaApiKey }

export async function copyRenNetz(target: string) {
  await copyFile(radnetzPath(radnetzFiles.renNetz), target)
  return radnetzFiles.renNetz
}

export const renNetzSpec: InputSpec = {
  name: 'ren-netz.gpkg',
  load: copyRenNetz,
}

export function tildaSpec(table: string): InputSpec {
  return {
    name: `tilda-${table}.fgb`,
    load: (target) => loadTildaTable(table, target),
  }
}

export const senatSpec: InputSpec = {
  name: 'senat-maxspeed.geojson',
  load: loadSenatWfs,
}

/** Newest file `<prefix> <date>.<extension>` in a folder (the date in the name decides). */
export async function newestDated(folder: string, prefix: string, extension: string) {
  const names = (await readdir(folder)).filter(
    (name) => name.startsWith(`${prefix} `) && name.endsWith(`.${extension}`),
  )
  const dated = names.filter((name) => /\d{4}-\d{2}-\d{2}/.test(name)).sort()
  return dated.at(-1) ?? names.sort().at(-1)
}
