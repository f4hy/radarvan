import type { MapPoint, Player, PlayerRole } from "../api/types.gen"
import { INK, INK_DARK, LOSS_COLOR, NEUTRAL_COLOR, WIN_COLOR } from "./theme"

// The generated PlayerRole is a bare 0 | 1 | 2 - Python IntEnum member names
// don't survive into the OpenAPI schema. Alias them so call sites read as
// something other than magic numbers.
export const PLAYER_ROLE = {
  HUMAN: 0,
  CPU: 1,
  OBSERVER: 2,
} as const satisfies Record<string, PlayerRole>

/** True for a spectator slot - someone in the lobby who didn't play.
 *
 * Prefer this over inspecting `team`. Observer-ness lives in `role`, which the
 * backend derives from the replay header; `team` only carries it for matches
 * re-parsed since that fix, so most historical observers still sit on team 0
 * and a `team === -1` check misses them. `role` is null only for the handful of
 * rows the backfill couldn't classify, hence the fallback.
 */
export function isObserver(p: Player): boolean {
  if (p.role != null) return p.role === PLAYER_ROLE.OBSERVER
  return p.team === -1
}

/** True for anyone who actually played - humans and AI, observers excluded. */
export function isCompetitor(p: Player): boolean {
  return !isObserver(p)
}

const compactNumber = new Intl.NumberFormat("en-US", {
  notation: "compact",
  maximumFractionDigits: 1,
})

// e.g. 1400000 -> "1.4M".
export function formatCompact(n: number): string {
  return compactNumber.format(n)
}

// Format a dollar amount compactly, e.g. 1400000 -> "$1.4M".
export function formatCash(amount: number): string {
  return `$${formatCompact(amount)}`
}

// Sum of cash available across a map's supply piles (mapparse's `supply`
// category, MapPoint.amount) - the total money on the map to collect, not
// what any player actually gathered.
/** Match minutes as a game clock, "12:05". */
export function formatClock(minutes: number): string {
  const seconds = Math.max(0, Math.round(minutes * 60))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`
}

export function totalMapSupply(supply: MapPoint[] | undefined): number {
  return (supply ?? []).reduce((sum, p) => sum + (p.amount ?? 0), 0)
}

export function winRate(wins: number, losses: number): number {
  const tot = wins + losses
  return tot > 0 ? wins / tot : 0
}

// The history-cutoff toggle shared by Player Stats, Generals Stats and Player
// Ratings: player skill drifts over the community's multi-year history, so an
// "All time" win rate can be dominated by an era that no longer reflects
// anyone's current play. "All" maps to `undefined` (no `monthsBack` sent)
// rather than a large number, so the request matches the server's own
// optional-parameter default. Default to 30mo, not "All": the exact case this
// toggle exists for.
export const HISTORY_CUTOFFS = [
  "6mo",
  "12mo",
  "18mo",
  "24mo",
  "30mo",
  "All",
] as const
export type HistoryCutoff = (typeof HISTORY_CUTOFFS)[number]
export const DEFAULT_HISTORY_CUTOFF: HistoryCutoff = "30mo"

export function monthsBackFor(cutoff: HistoryCutoff): number | undefined {
  return cutoff === "All" ? undefined : parseInt(cutoff, 10)
}

// The {gameFormat, monthsBack} query params every Player/Generals Stats fetch
// sends - one shape so the "All" sentinel (omit the param) is encoded once
// rather than re-typed at each call site.
export function statsQueryParams<F extends string>(
  gameFormat: F,
  cutoff: HistoryCutoff,
): { game_format?: F; months_back?: number } {
  return {
    ...(gameFormat === "All" ? {} : { game_format: gameFormat }),
    months_back: monthsBackFor(cutoff),
  }
}

// Below this many games a win rate is treated as too noisy to trust — used to
// dim/grey such cells so a 1-0 record doesn't read as a confident 100%.
export const LOW_SAMPLE_GAMES = 5

// Wilson score interval for a binomial proportion (default z = 1.96 → 95% CI).
// Unlike the naive wins/n, it accounts for sample size: small n yields a wide
// interval pulled toward 0.5. `rate` is the point estimate; `low`/`high` are the
// confidence bounds; all in 0..1. Returns a degenerate interval for n = 0.
export function wilsonInterval(
  wins: number,
  losses: number,
  z = 1.96,
): { rate: number; low: number; high: number; n: number } {
  const n = wins + losses
  if (n <= 0) return { rate: 0, low: 0, high: 0, n: 0 }
  const phat = wins / n
  const z2 = z * z
  const denom = 1 + z2 / n
  const center = (phat + z2 / (2 * n)) / denom
  const margin = (z * Math.sqrt((phat * (1 - phat) + z2 / (4 * n)) / n)) / denom
  return {
    rate: phat,
    low: Math.max(0, center - margin),
    high: Math.min(1, center + margin),
    n,
  }
}

// The Wilson lower bound — the statistically-honest key for ranking win rates
// ("how not to sort by average rating"): a 9-1 record outranks a 1-0 one
// because we're more confident it's genuinely good.
export function wilsonLowerBound(wins: number, losses: number): number {
  return wilsonInterval(wins, losses).low
}

// Above this many games a record is treated as fully sampled — the point where
// `confidence` below saturates at 1.
const FULL_SAMPLE_GAMES = 15

export type WinRateToneName = "positive" | "negative" | "inconclusive"

export interface WinRateVerdict {
  /** Which side of even the record is on, once uncertainty is accounted for. */
  tone: WinRateToneName
  /** Solid hex, for sx values and recharts (which can't read the theme). */
  hex: string
  /** 0..1 by sample size — how loudly to render the verdict (opacity, alpha). */
  confidence: number
  /** 0..1 by distance from even — 0 at 50%, 1 at 0% or 100%. */
  margin: number
  rate: number
  low: number
  high: number
  n: number
  /** Too few games to read as anything; render dimmed. */
  lowSample: boolean
}

/**
 * The single rule for "is this win rate good?".
 *
 * Color comes from the 95% Wilson interval, not the raw rate: green only when
 * we're confident the record is above even, red only when confident it's below,
 * neutral when the sample can't tell us — which is exactly the case a naive
 * threshold gets loudly wrong (a 3-0 record is not a 100% player).
 *
 * This used to be spelled four different ways across the app: a 0.55/0.45
 * threshold copy-pasted into TeamStats and MapStats, an rgb() ramp in Matches,
 * and an alpha tint in GameNight — so the same record read green on one page
 * and grey on another. Everything routes through here now; `confidence` and
 * `margin` are separate so a caller can pick which one drives its intensity
 * without inventing a second rule.
 */
// `baseline` is the rate that counts as average: 0.5 for a two-sided game, about
// 1/N for an N-player free-for-all.
export function winRateTone(
  wins: number,
  losses: number,
  baseline = 0.5,
): WinRateVerdict {
  const { rate, low, high, n } = wilsonInterval(wins, losses)
  const tone: WinRateToneName =
    n > 0 && low > baseline
      ? "positive"
      : n > 0 && high < baseline
        ? "negative"
        : "inconclusive"
  return {
    tone,
    hex:
      tone === "positive"
        ? WIN_COLOR
        : tone === "negative"
          ? LOSS_COLOR
          : NEUTRAL_COLOR,
    confidence: Math.min(1, n / FULL_SAMPLE_GAMES),
    margin: Math.min(1, Math.abs(rate - baseline) * 2),
    rate,
    low,
    high,
    n,
    lowSample: n < LOW_SAMPLE_GAMES,
  }
}

// Format a 0..1 fraction as a whole-number percent, e.g. 0.732 -> "73%".
export function formatPercent(fraction: number): string {
  return `${(fraction * 100).toFixed(0)}%`
}

/**
 * Parse the backend's game-night date key ("YYYY-MM-DD") as a local calendar
 * day. `new Date("YYYY-MM-DD")` parses as UTC midnight, which renders as the
 * previous evening anywhere west of UTC — so every page showing a night key
 * needs this, and each used to carry its own copy.
 */
export function localDate(key: string): Date {
  const [year, month, day] = key.split("-").map(Number)
  return new Date(year, month - 1, day)
}

// Re-exported so the many existing call sites keep their import; mapName.ts is
// the copy that's pinned against the Python original.
export { mapDisplayName as displayMapName } from "./mapName"

// Module scope, not rebuilt per call: getColorHex runs once per player per
// chart series on every render.
// Toned-down stand-ins for the game's pure hues (#FF0000, #00FF00, …), which
// glare next to the muted UI. Each still reads as its color name, and the
// close pairs (yellow/gold, green/lime, purple/violet, red/maroon) stay apart.
const COLOR_MAP: { [key: string]: string } = {
  pink: "#F7A8C4",
  red: "#E53935",
  blue: "#2547D0",
  skyblue: "#5BB8E8",
  green: "#2DBE4E",
  yellow: "#F2D50F",
  purple: "#8E3AB8",
  orange: "#F98C1A",
  gold: "#D9A520",
  black: "#212121",
  lime: "#A6E22E",
  silver: "#C0C0C0",
  maroon: "#8C1C1C",
  metallicgrey: "#808080",
  violet: "#6D3FE0",
}

// What a replay stores when it has no colour for a player.
const UNRECORDED_COLOR = "-1"

export function getColorHex(colorName: string): string {
  if (colorName === UNRECORDED_COLOR) return "#000000"
  const mapped = COLOR_MAP[colorName.toLowerCase()]
  if (mapped) return mapped
  if (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(colorName)) return colorName
  if (/^(rgb|rgba|hsl|hsla|color)\(/i.test(colorName)) return colorName
  return "#808080"
}

// Stable, deterministic color for a player name, so the same player reads as
// the same color everywhere (team stats, records, leaderboards). Uses a fixed
// palette of readable, saturated hues picked by hashing the name.
const PLAYER_HUE_PALETTE = [
  "#2f6df0",
  "#7c4dff",
  "#00897b",
  "#e0457b",
  "#f5871f",
  "#3949ab",
  "#0b8043",
  "#c2185b",
  "#00838f",
  "#5e35b1",
  "#d81b60",
  "#1565c0",
]

export function playerColor(name: string): string {
  let hash = 0
  for (let i = 0; i < name.length; i++) {
    hash = (hash * 31 + name.charCodeAt(i)) | 0
  }
  const idx = Math.abs(hash) % PLAYER_HUE_PALETTE.length
  return PLAYER_HUE_PALETTE[idx]
}

/** Some replays don't record a player's colour. Give those players their usual
 * one, or the first the match isn't using, so no two look the same. */
export function fillMissingColors<T extends { Name: string; Color: string }>(
  players: readonly T[],
  usual: Record<string, string>,
): T[] {
  const taken = new Set(players.map((p) => p.Color.toLowerCase()))
  return players.map((p) => {
    if (p.Color !== UNRECORDED_COLOR) return p
    // Replays write "Tactical AI"; the usual colours are keyed "TacticalAI".
    const own = usual[p.Name.replaceAll(" ", "")]
    const free = [own, ...Object.keys(COLOR_MAP)].find(
      (color) => color && !taken.has(color.toLowerCase()),
    )
    if (!free) return p
    taken.add(free.toLowerCase())
    return { ...p, Color: free }
  })
}

export function buildPlayerColorMap(
  playerSummaries: Array<{ Name: string; Color: string }>,
  transform: (color: string) => string = (c) => c,
): Record<string, string> {
  return Object.fromEntries(
    playerSummaries.map((ps) => [ps.Name, transform(ps.Color)]),
  )
}

// --- Player identity color ---------------------------------------------

/** Hex -> HSL. Returns null for anything not a 3/6-digit hex. */
function hexToHsl(hex: string): { h: number; s: number; l: number } | null {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(hex.trim())
  if (!m) return null
  const raw = m[1]
  const full =
    raw.length === 3
      ? raw
          .split("")
          .map((c) => c + c)
          .join("")
      : raw
  const r = parseInt(full.slice(0, 2), 16) / 255
  const g = parseInt(full.slice(2, 4), 16) / 255
  const b = parseInt(full.slice(4, 6), 16) / 255
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  const l = (max + min) / 2
  if (max === min) return { h: 0, s: 0, l: l * 100 }
  const d = max - min
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
  let h: number
  if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6
  else if (max === g) h = ((b - r) / d + 2) / 6
  else h = ((r - g) / d + 4) / 6
  return { h: h * 360, s: s * 100, l: l * 100 }
}

export interface PlayerPalette {
  /** The player's actual in-game color, unmodified — the honest swatch. */
  dot: string
  /** Very light wash of that hue, for a chip background. */
  tint: string
  /** A deeper wash, for hover. */
  tintStrong: string
  /** Same hue darkened to stay readable as text on `tint`. */
  ink: string
  /** Same hue, for a hairline border. */
  edge: string
}

/**
 * Turn a raw in-game color into a set that can actually be used in the UI.
 *
 * Player colors are bright, saturated hues — yellow and lime especially —
 * which are unreadable as text and clash with the app's muted palette if used
 * directly. Clamping saturation and pinning lightness per role keeps each
 * player recognisably *their* color while letting twelve of them sit next to
 * each other without the page turning into a bag of highlighters. The raw
 * value still shows as `dot`, so the color someone actually plays isn't lost.
 *
 * `mode` flips the tint/ink lightness roles: light mode washes toward white
 * with dark ink text, dark mode washes toward the canvas with light ink text
 * — same hue, same recognisability, correct contrast either way.
 */
export function playerPalette(
  color: string,
  mode: "light" | "dark" = "light",
): PlayerPalette {
  const hsl = hexToHsl(color)
  if (hsl === null) {
    // A color we can't parse (rgb()/hsl() strings): fall back to neutral
    // surfaces and let `dot` carry it verbatim.
    return mode === "dark"
      ? {
          dot: color,
          tint: "rgba(231, 235, 242, 0.06)",
          tintStrong: "rgba(231, 235, 242, 0.12)",
          ink: INK_DARK,
          edge: "rgba(231, 235, 242, 0.22)",
        }
      : {
          dot: color,
          tint: "rgba(26, 34, 48, 0.04)",
          tintStrong: "rgba(26, 34, 48, 0.08)",
          ink: INK,
          edge: "rgba(26, 34, 48, 0.18)",
        }
  }
  const h = Math.round(hsl.h)
  // Near-greys (black, silver, metallicgrey) keep no hue at all; tinting them
  // would invent a color the player doesn't play.
  const s = hsl.s < 12 ? 0 : hsl.s
  const wash = Math.round(Math.min(s, 72))
  if (mode === "dark") {
    // Text lightness tracks the source's (inverted from light mode: a
    // brighter source color gets a brighter ink), so two players on the same
    // hue at different lightness still derive visibly different chips.
    const inkL = Math.round(72 + (hsl.l / 100) * 18)
    return {
      dot: color,
      tint: `hsl(${h}, ${wash}%, 20%)`,
      tintStrong: `hsl(${h}, ${wash}%, 26%)`,
      ink: `hsl(${h}, ${Math.round(Math.min(s, 55))}%, ${inkL}%)`,
      edge: `hsl(${h}, ${Math.round(Math.min(s, 45))}%, 42%)`,
    }
  }
  // Text lightness tracks the source's, so two players on the same hue at
  // different lightness (red vs maroon, silver vs black) don't derive an
  // identical chip and differ only by the swatch.
  const inkL = Math.round(22 + (hsl.l / 100) * 14)
  return {
    dot: color,
    tint: `hsl(${h}, ${wash}%, 96%)`,
    tintStrong: `hsl(${h}, ${wash}%, 91%)`,
    ink: `hsl(${h}, ${Math.round(Math.min(s, 55))}%, ${inkL}%)`,
    edge: `hsl(${h}, ${Math.round(Math.min(s, 45))}%, 80%)`,
  }
}
