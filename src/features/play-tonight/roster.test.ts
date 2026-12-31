import { describe, expect, it } from "vitest"
import { PlayerEnum } from "../../api/types.gen"
import {
  formatRoster,
  formatTeams,
  movePlayer,
  parseRoster,
  parseTeams,
  pastResults,
  sameTeams,
  shownSplits,
  type Teams,
} from "./roster"

const { SKIP, NEO, SYN, GORN } = PlayerEnum
const FOUR = [SKIP, NEO, SYN, GORN]

describe("the roster in the URL", () => {
  it("round-trips without percent-encoding", () => {
    const param = formatRoster(FOUR) ?? ""
    expect(parseRoster(param)).toEqual(FOUR)
    expect(new URLSearchParams({ players: param }).toString()).toBe(
      "players=Skip.Neo.Syn.Gorn",
    )
  })

  it("can carry every player's name", () => {
    const everyone = Object.values(PlayerEnum)
    expect(parseRoster(formatRoster(everyone))).toEqual(everyone)
  })

  it("drops strangers and repeats", () => {
    expect(parseRoster("Skip.<script>.Skip.Neo")).toEqual([SKIP, NEO])
    expect(parseRoster(null)).toEqual([])
  })
})

describe("teams in the URL", () => {
  it("round-trip", () => {
    const teams: Teams = [
      [SKIP, NEO],
      [SYN, GORN],
    ]
    expect(parseTeams(formatTeams(teams), FOUR)).toEqual(teams)
  })

  it("put Skip's team first, as the draft numbers them", () => {
    expect(parseTeams("Neo.Syn_Skip.Gorn", FOUR)).toEqual([
      [SKIP, GORN],
      [NEO, SYN],
    ])
  })

  it.each([
    ["Skip.Neo_Syn", "someone is missing"],
    ["Skip.Neo_Syn.Gorn.Skip", "someone is on both sides"],
    ["Skip.Neo.Syn.Gorn", "there is only one team"],
    ["Skip_Neo_Syn.Gorn", "there are three teams"],
    ["Skip.Neo.Syn.Gorn_", "a team is empty"],
    ["Skip.Neo_Syn.Tytan", "a player left the roster"],
  ])("%s is ignored: %s", (param) => {
    expect(parseTeams(param, FOUR)).toBeNull()
  })
})

describe("moving a player", () => {
  it("sends them to the other team, and back", () => {
    const moved = movePlayer(
      [
        [SKIP, NEO],
        [SYN, GORN],
      ],
      NEO,
    )
    expect(moved).toEqual([[SKIP], [SYN, GORN, NEO]])
    expect(movePlayer(moved, NEO)).toEqual([
      [SKIP, NEO],
      [SYN, GORN],
    ])
  })

  it("never empties a team", () => {
    const teams: Teams = [[SKIP], [NEO, SYN]]
    expect(movePlayer(teams, SKIP)).toBe(teams)
  })
})

it("teams are the same whichever side comes first", () => {
  expect(
    sameTeams(
      [
        [SKIP, NEO],
        [SYN, GORN],
      ],
      [
        [GORN, SYN],
        [NEO, SKIP],
      ],
    ),
  ).toBe(true)
  expect(
    sameTeams(
      [
        [SKIP, NEO],
        [SYN, GORN],
      ],
      [
        [SKIP, SYN],
        [NEO, GORN],
      ],
    ),
  ).toBe(false)
})

describe("which splits are shown", () => {
  const SIX = [...FOUR, PlayerEnum.TYTAN, PlayerEnum.CORE_DAWG]
  const oddsShown = (...odds: number[]) => {
    const sides = SIX.slice(1).map((name) => `Skip,${name}`)
    const scores = Object.fromEntries(odds.map((o, i) => [sides[i], o]))
    return shownSplits(scores, SIX).map((s) => s.odds)
  }

  it("lists the closest first, with everyone else on the other team", () => {
    const shown = shownSplits({ "Skip,Neo": 0.55, "Skip,Gorn": 0.51 }, FOUR)
    expect(shown.map((s) => s.teams)).toEqual([
      [
        [SKIP, GORN],
        [NEO, SYN],
      ],
      [
        [SKIP, NEO],
        [SYN, GORN],
      ],
    ])
  })

  it("stops at four", () => {
    expect(oddsShown(0.55, 0.51, 0.54, 0.52, 0.53)).toEqual([
      0.51, 0.52, 0.53, 0.54,
    ])
  })

  it("drops those past 60–40", () => {
    expect(oddsShown(0.61, 0.6, 0.51, 0.55)).toEqual([0.51, 0.55, 0.6])
  })

  it("keeps the closest two however lopsided", () => {
    expect(oddsShown(0.9, 0.7, 0.8)).toEqual([0.7, 0.8])
  })
})

it("past results follow the order the teams are shown in", () => {
  const records = [
    {
      team1: ["Neo", "Skip"],
      team2: ["Gorn", "Syn"],
      team1_wins: 3,
      team2_wins: 1,
    },
  ]
  expect(
    pastResults(records, [
      [SYN, GORN],
      [SKIP, NEO],
    ]),
  ).toEqual([1, 3])
  expect(
    pastResults(records, [
      [SKIP, SYN],
      [NEO, GORN],
    ]),
  ).toBeNull()
})
