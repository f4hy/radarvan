// TS twin of radarvan/replay_files.py's map_full_name / map_display_name / map_key.
// tests/map_name_cases.json holds the shared cases; mapName.test.ts asserts
// this side, tests/test_map_key_parity.py the other. Change one, change both.

const MAP_SUFFIX = /\.map$/i
// "[rank] ", "[go][rank] ": who published the map, not its name.
const MAP_TAGS = /^(\s*\[[^\]]*\])+\s*(?=\S)/

/** The map's own name, path and `.map` suffix off. Use it for links and lookups. */
export function mapFullName(name: string): string {
  // "Unknown" for the empty string mirrors map_basename — a match with no
  // recorded map still has to render something.
  if (!name) return "Unknown"
  const base = name.split("/").pop() ?? name
  return base.replace(MAP_SUFFIX, "")
}

/** The full name without its leading `[tags]`. Not unique: only for showing. */
export function mapDisplayName(name: string): string {
  return mapFullName(name).replace(MAP_TAGS, "")
}

/** Labels for a list of maps: the display name, or the full one where two match. */
export function mapLabeler(names: string[]): (name: string) => string {
  const keysByLabel = new Map<string, Set<string>>()
  for (const name of names) {
    const label = mapKey(mapDisplayName(name))
    const keys = keysByLabel.get(label) ?? new Set()
    keysByLabel.set(label, keys.add(mapKey(name)))
  }
  return (name) =>
    (keysByLabel.get(mapKey(mapDisplayName(name)))?.size ?? 0) > 1
      ? mapFullName(name)
      : mapDisplayName(name)
}

/** Join key between a stored map path and a map name held as a literal. */
export function mapKey(name: string): string {
  return mapFullName(name).replace(/\s+/g, "").toLowerCase()
}
