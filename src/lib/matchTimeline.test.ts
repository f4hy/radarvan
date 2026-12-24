import { describe, expect, it } from "vitest"
import type {
  KillEventOutput,
  MatchDetails,
  PlayerSummary,
} from "../api/types.gen"
import {
  axisTicks,
  currentBeat,
  endMinute,
  fightingBuckets,
  oddsAt,
  stackLevels,
  winnerOdds,
} from "./matchTimeline"

const curve = (actual_winner: string | null) => ({
  match_id: 1,
  team_a_players: ["Skip"],
  team_b_players: ["Neo"],
  actual_winner,
  points: [
    { at_minute: 1, prob_team_a: 0.75 },
    { at_minute: 3, prob_team_a: 0.25 },
  ],
})

describe("the odds curve", () => {
  it("is always the winners' side", () => {
    expect(winnerOdds(curve("team_a"), 9)?.map((p) => p.prob)).toEqual([
      0.75, 0.25,
    ])
    expect(winnerOdds(curve("team_b"), 9)?.map((p) => p.prob)).toEqual([
      0.25, 0.75,
    ])
  })

  it("is absent without a winner or a curve", () => {
    expect(winnerOdds(curve(null), 9)).toBeNull()
    expect(winnerOdds(null, 9)).toBeNull()
  })

  it("doesn't run past the end of the match", () => {
    const details = {
      winProbOverTime: curve("team_a"),
      killEvents: [{ atMinute: 2.7 }],
    } as unknown as MatchDetails
    const end = endMinute(details)
    expect(end).toBe(2.7)
    expect(winnerOdds(curve("team_a"), end)?.at(-1)?.minute).toBe(2.7)
  })

  it("reads between points and holds flat past the ends", () => {
    const points = winnerOdds(curve("team_a"), 9) ?? []
    expect([0, 1, 2, 3, 9].map((m) => oddsAt(points, m))).toEqual([
      0.75, 0.75, 0.5, 0.25, 0.25,
    ])
  })
})

it("markers that would overlap go to another row, and rows are reused", () => {
  expect(stackLevels([0, 1, 2, 10, 11], 5)).toEqual([0, 1, 2, 0, 1])
})

describe("fighting", () => {
  const kill = (atMinute: number, killerPlayer: string, value: number) =>
    ({ atMinute, killerPlayer, value }) as KillEventOutput
  const players = [
    { Name: "Skip", Win: true },
    { Name: "Neo", Win: false },
  ] as PlayerSummary[]

  it("splits value by side and keeps the final second", () => {
    const buckets = fightingBuckets(
      [kill(0, "Skip", 100), kill(0.5, "Neo", 40), kill(60, "Skip", 7)],
      players,
      60,
    )
    expect(buckets[0]).toEqual({ start: 0, byWinners: 100, byOthers: 40 })
    expect(buckets.at(-1)?.byWinners).toBe(7)
  })
})

it("the current beat is the last one reached, never an untimed one", () => {
  const beats = [{ atMinute: null }, { atMinute: 2 }, { atMinute: 5 }, {}]
  expect([0, 2, 4.9, 60].map((m) => currentBeat(beats, m))).toEqual([
    -1, 1, 1, 2,
  ])
})

it("ticks stay readable for a rush and a marathon", () => {
  expect(axisTicks(4)).toEqual([0, 1, 2, 3, 4])
  expect(axisTicks(69.8)).toEqual([0, 10, 20, 30, 40, 50, 60])
})
