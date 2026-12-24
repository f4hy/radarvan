import type {
  KillEventOutput,
  MatchDetails,
  PlayerSummary,
  WinProbOverTime,
} from "../api/types.gen"

export interface OddsPoint {
  minute: number
  /** The eventual winners' chance of winning, 0 to 1. */
  prob: number
}

/** The odds curve from the winners' side, or null when there isn't one (a
 * free-for-all, uneven teams, no decisive winner). */
export function winnerOdds(
  odds: WinProbOverTime | null | undefined,
  end: number,
): OddsPoint[] | null {
  if (!odds?.actual_winner || odds.points.length < 2) return null
  const winnerIsA = odds.actual_winner === "team_a"
  return odds.points.map((p) => ({
    minute: Math.min(p.at_minute, end),
    prob: winnerIsA ? p.prob_team_a : 1 - p.prob_team_a,
  }))
}

/** The curve's value at any minute, held flat past either end. */
export function oddsAt(points: OddsPoint[], minute: number): number {
  const next = points.findIndex((p) => p.minute >= minute)
  if (next === -1) return points[points.length - 1].prob
  if (next === 0) return points[0].prob
  const [a, b] = [points[next - 1], points[next]]
  return (
    a.prob + ((minute - a.minute) / (b.minute - a.minute)) * (b.prob - a.prob)
  )
}

/** Where the shared time axis ends: the last thing any track has to draw. */
export function endMinute(details: MatchDetails): number {
  // The curve's last sample is rounded up past the final whistle, so the one
  // before it is the last that is certainly inside the match.
  let end = details.winProbOverTime?.points.at(-2)?.at_minute ?? 0
  for (const events of [
    details.killEvents,
    details.mapEvents,
    details.timelineEvents,
  ]) {
    for (const e of events ?? []) end = Math.max(end, e.atMinute)
  }
  return end
}

export function axisTicks(end: number): number[] {
  const step = end > 30 ? 10 : end > 15 ? 5 : end > 5 ? 2 : 1
  const ticks: number[] = []
  for (let t = 0; t <= end; t += step) ticks.push(t)
  return ticks
}

/** A row for each marker so none overlap: the first row whose last marker is at
 * least `gap` away. `positions` must be ascending. */
export function stackLevels(positions: number[], gap: number): number[] {
  const lastInLevel: number[] = []
  return positions.map((position) => {
    const free = lastInLevel.findIndex((last) => position - last >= gap)
    const level = free === -1 ? lastInLevel.length : free
    lastInLevel[level] = position
    return level
  })
}

export interface FightingBucket {
  start: number
  byWinners: number
  /** Everyone's, when nobody is marked as having won. */
  byOthers: number
}

export const FIGHTING_BUCKETS = 60

/** Value destroyed in each equal slice of the match, split by who did it. */
export function fightingBuckets(
  kills: KillEventOutput[],
  players: PlayerSummary[],
  end: number,
): FightingBucket[] {
  const winners = new Set(players.filter((p) => p.Win).map((p) => p.Name))
  const width = end / FIGHTING_BUCKETS
  const buckets = Array.from({ length: FIGHTING_BUCKETS }, (_, i) => ({
    start: i * width,
    byWinners: 0,
    byOthers: 0,
  }))
  for (const kill of kills) {
    const at = Math.min(FIGHTING_BUCKETS - 1, Math.floor(kill.atMinute / width))
    const side = winners.has(kill.killerPlayer) ? "byWinners" : "byOthers"
    buckets[at][side] += kill.value ?? 0
  }
  return buckets
}

/** Index of the latest beat at or before `minute`, or -1. Beats without a time
 * (the line-up, the closing totals) are never current. */
export function currentBeat(
  beats: readonly { atMinute?: number | null }[],
  minute: number,
): number {
  return beats.findLastIndex(
    (beat) => beat.atMinute != null && beat.atMinute <= minute,
  )
}
