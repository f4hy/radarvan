import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import { useColorMode } from "./ColorModeContext"
import { getPlayerColorsApiPlayerColorsGet } from "../api/sdk.gen"
import {
  getColorHex,
  type PlayerPalette,
  playerColor,
  playerPalette,
} from "./utils"

const PlayerColorsContext = React.createContext<Record<string, string>>({})

/**
 * Each player's usual in-game colour, fetched once at startup. PlayerChip falls
 * back to a hashed colour for any name missing here.
 */
const NO_COLORS: Record<string, string> = {}

export function PlayerColorsProvider(props: { children: React.ReactNode }) {
  // Best-effort, and it stays that way: a failure resolves to the empty map and
  // PlayerChip falls back to its hash-based color, so no retry and no error
  // surface. Colors only change when someone plays a new one, so this is held
  // for the session rather than revalidated.
  const { data } = useQuery({
    queryKey: ["playerColors"],
    queryFn: async () => {
      const { data: raw } = await getPlayerColorsApiPlayerColorsGet()
      const clean: Record<string, string> = {}
      for (const [name, color] of Object.entries(raw)) {
        if (color) clean[name] = color
      }
      return clean
    },
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  })

  return (
    <PlayerColorsContext.Provider value={data ?? NO_COLORS}>
      {props.children}
    </PlayerColorsContext.Provider>
  )
}

export function usePlayerColors(): Record<string, string> {
  return React.useContext(PlayerColorsContext)
}

/**
 * A player's usual in-game colour, or one hashed from their name. Use it for
 * swatches, borders and markers only: yellow and lime are unreadable as text,
 * so use `usePlayerPalette().ink` there.
 */
export function usePlayerAccentColor(name: string): string {
  const actual = usePlayerColors()[name]
  return actual != null ? getColorHex(actual) : playerColor(name)
}

/** The usable form of a player's color: a swatch (`dot`), a readable text
 * color (`ink`), and the wash/border derived from the same hue. Lives here
 * beside the raw hook so a call site picks between them deliberately. */
export function usePlayerPalette(name: string): PlayerPalette {
  const { mode } = useColorMode()
  return playerPalette(usePlayerAccentColor(name), mode)
}
