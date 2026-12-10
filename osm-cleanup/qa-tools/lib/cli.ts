/** Flags of the command line, e.g. `bun run qa-maxspeed --refresh`. */
export function hasFlag(name: string, argv: string[] = process.argv) {
  return argv.includes(`--${name}`)
}

/** Value of `--name=value`, or undefined. */
export function flagValue(name: string, argv: string[] = process.argv) {
  const prefix = `--${name}=`
  return argv.find((arg) => arg.startsWith(prefix))?.slice(prefix.length)
}

/** Existing downloads are reused unless `--refresh` is passed. */
export const refresh = hasFlag('refresh')

export function today() {
  return new Date().toISOString().slice(0, 10)
}

export function log(scope: string, message: string) {
  console.log(`${scope}: ${message}`)
}
