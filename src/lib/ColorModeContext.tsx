import { useColorScheme } from "@mui/material/styles"

export type ColorModePreference = "light" | "dark" | "system"
export type ColorMode = "light" | "dark"

interface ColorModeValue {
  /** The mode actually in effect — what recharts (which can't read MUI's
   * theme/CSS variables) and other non-MUI color logic should read. */
  mode: ColorMode
  /** What the user asked for — "system" tracks the OS setting live. */
  preference: ColorModePreference
  setPreference: (preference: ColorModePreference) => void
}

/**
 * A thin wrapper over MUI's `useColorScheme`, which owns the system preference,
 * the stored choice and the `data-color-mode` attribute.
 */
export function useColorMode(): ColorModeValue {
  const { mode, colorScheme, setMode } = useColorScheme()
  return {
    mode: colorScheme ?? "light",
    preference: mode ?? "system",
    setPreference: setMode,
  }
}
