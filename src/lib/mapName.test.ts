import { describe, expect, it } from "vitest"
import cases from "../../tests/map_name_cases.json"
import { mapDisplayName, mapKey, mapLabeler } from "./mapName"

describe("mapName parity with radarvan/replay_files.py", () => {
  it.each(cases.cases)("$input", ({ input, key, display }) => {
    expect(mapKey(input)).toBe(key)
    expect(mapDisplayName(input)).toBe(display)
  })
})

describe("mapLabeler", () => {
  it("keeps the tag only where two maps would read the same", () => {
    const names = [
      "maps/[rank] icy frontier zh v1",
      "icy frontier zh v1",
      "[rank] vendetta zh v1",
    ]
    expect(names.map(mapLabeler(names))).toEqual([
      "[rank] icy frontier zh v1",
      "icy frontier zh v1",
      "vendetta zh v1",
    ])
  })
})
