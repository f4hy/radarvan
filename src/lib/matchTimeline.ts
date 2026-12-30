import type {
  KillEventOutput,
  MatchDetails,
  PlayerSummary,
  WinProbOverTime,
} from "../api/types.gen"

export interface CurvePoint {
  minute: number
  value: number
}

/** The winners' chance of winning (0 to 1) through the match, or null when there isn't one (a
 * free-for-all, uneven teams, no decisive winner). */
export function winnerOdds(
  odds: WinProbOverTime | null | undefined,
  end: number,
): CurvePoint[] | null {
  if (!odds?.actual_winner || odds.points.length < 2) return null
  const winnerIsA = odds.actual_winner === "team_a"
  return odds.points.map((p) => ({
    minute: Math.min(p.at_minute, end),
    value: winnerIsA ? p.prob_team_a : 1 - p.prob_team_a,
  }))
}

/** The curve's value at any minute, held flat past either end. */
export function valueAt(points: CurvePoint[], minute: number): number {
  const next = points.findIndex((p) => p.minute >= minute)
  if (next === -1) return points[points.length - 1].value
  if (next === 0) return points[0].value
  const [a, b] = [points[next - 1], points[next]]
  return (
    a.value +
    ((minute - a.minute) / (b.minute - a.minute)) * (b.value - a.value)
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

export interface SideTotals {
  winners: number
  /** Everyone's, when nobody is marked as having won. */
  others: number
}

export interface SideBucket extends SideTotals {
  start: number
}

export const BUCKETS = 60

/** Value destroyed in each equal slice of the match, split by who did it. */
export function fightingBuckets(
  kills: KillEventOutput[],
  players: PlayerSummary[],
  end: number,
): SideBucket[] {
  const winners = new Set(players.filter((p) => p.Win).map((p) => p.Name))
  const width = end / BUCKETS
  const buckets = Array.from({ length: BUCKETS }, (_, i) => ({
    start: i * width,
    winners: 0,
    others: 0,
  }))
  for (const kill of kills) {
    const at = Math.min(BUCKETS - 1, Math.floor(kill.atMinute / width))
    const side = winners.has(kill.killerPlayer) ? "winners" : "others"
    buckets[at][side] += kill.value ?? 0
  }
  return buckets
}

/** Value each side has destroyed by `minute`. */
export function destroyedBy(
  kills: KillEventOutput[],
  players: PlayerSummary[],
  minute: number,
): SideTotals {
  const winners = new Set(players.filter((p) => p.Win).map((p) => p.Name))
  const totals = { winners: 0, others: 0 }
  for (const kill of kills) {
    if (kill.atMinute > minute) continue
    const side = winners.has(kill.killerPlayer) ? "winners" : "others"
    totals[side] += kill.value ?? 0
  }
  return totals
}

/** How far ahead the winners are in total after each slice; negative is behind. */
export function runningLead(buckets: SideBucket[]): number[] {
  let lead = 0
  return buckets.map((b) => {
    lead += b.winners - b.others
    return lead
  })
}

export interface EarningsCurve {
  won: boolean
  points: CurvePoint[]
}

/** Each player's running total of money earned. */
// The server drops samples that lie on a straight line, so read between points
// with `valueAt`: a long gap is steady income, not missing data.
export function earningsCurves(details: MatchDetails): EarningsCurve[] {
  const samples = Object.entries(details.stats_data.money_earned ?? {})
    .map(([minute, totals]) => ({ minute: Number(minute), totals }))
    .sort((a, b) => a.minute - b.minute)
  return details.player_summary
    .map((player) => ({
      won: player.Win,
      points: samples
        .filter((s) => s.totals[player.Name] != null)
        .map((s) => ({ minute: s.minute, value: s.totals[player.Name] })),
    }))
    .filter((curve) => curve.points.length > 0)
}

/** Money each side has earned by `minute`. */
export function earnedBy(curves: EarningsCurve[], minute: number): SideTotals {
  const totals = { winners: 0, others: 0 }
  for (const { won, points } of curves) {
    totals[won ? "winners" : "others"] += valueAt(points, minute)
  }
  return totals
}

/** Money earned in each equal slice of the match, split by side. */
export function incomeBuckets(
  curves: EarningsCurve[],
  end: number,
): SideBucket[] {
  const width = end / BUCKETS
  return Array.from({ length: BUCKETS }, (_, i) => {
    const before = earnedBy(curves, i * width)
    const after = earnedBy(curves, (i + 1) * width)
    return {
      start: i * width,
      winners: after.winners - before.winners,
      others: after.others - before.others,
    }
  })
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
