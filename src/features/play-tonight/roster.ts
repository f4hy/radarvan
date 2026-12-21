import { PlayerEnum } from "../../api/types.gen"
import type { SplitRecord } from "../../api/types.gen"

export type Teams = PlayerEnum[][]

/** The most players one game holds. */
export const MAX_IN_GAME = 8

// Player names are alphanumeric, and URLSearchParams leaves "." and "_" alone,
// so a pasted link stays readable.
const NAME_SEPARATOR = "."
const TEAM_SEPARATOR = "_"

const KNOWN = new Set<string>(Object.values(PlayerEnum))

export function isKnownPlayer(name: string): name is PlayerEnum {
  return KNOWN.has(name)
}

export function parseRoster(param: string | null): PlayerEnum[] {
  return [...new Set((param ?? "").split(NAME_SEPARATOR))].filter(isKnownPlayer)
}

export function formatRoster(roster: readonly string[]): string | null {
  return roster.length > 0 ? roster.join(NAME_SEPARATOR) : null
}

/** Skip's team is always team 1, as in the draft's own numbering (draft.py). */
function skipFirst(teams: Teams): Teams {
  const at = teams.findIndex((team) => team.includes(PlayerEnum.SKIP))
  if (at <= 0) return teams
  return teams.map((team, i) =>
    i === 0 ? teams[at] : i === at ? teams[0] : team,
  )
}

/** Teams from the URL, or null unless they place everyone on the roster exactly once. */
export function parseTeams(
  param: string | null,
  roster: readonly PlayerEnum[],
): Teams | null {
  if (!param) return null
  const teams = param.split(TEAM_SEPARATOR).map(parseRoster)
  const placed = teams.flat()
  const complete =
    teams.length >= 2 &&
    teams.every((team) => team.length > 0) &&
    placed.length === roster.length &&
    roster.every((name) => placed.includes(name))
  return complete ? skipFirst(teams) : null
}

export function formatTeams(teams: Teams | null): string | null {
  return (
    teams?.map((team) => team.join(NAME_SEPARATOR)).join(TEAM_SEPARATOR) ?? null
  )
}

/** Move a player to the next team round; the last player on a team stays put. */
export function movePlayer(teams: Teams, name: PlayerEnum): Teams {
  const from = teams.findIndex((team) => team.includes(name))
  if (from === -1 || teams[from].length === 1) return teams
  const to = (from + 1) % teams.length
  return teams.map((team, i) =>
    i === from
      ? team.filter((n) => n !== name)
      : i === to
        ? [...team, name]
        : team,
  )
}

const sideKey = (side: readonly string[]) => [...side].sort().join()

export function sameTeams(a: Teams | null, b: Teams | null): boolean {
  if (!a || !b) return false
  const keys = (teams: Teams) => teams.map(sideKey).sort().join("|")
  return keys(a) === keys(b)
}

export interface Split {
  teams: [PlayerEnum[], PlayerEnum[]]
  /** Chance the first team wins; it is always the favourite. */
  odds: number
}

// Visitors only see splits whose favourite wins at most this often (or the
// closest split, if none qualifies): lopsided ones give away who is rated what.
const MAX_SHOWN_FAVORITE = 0.56

/** `/api/balance_teams/`'s answer as splits, closest first. */
export function shownSplits(
  scores: Record<string, number>,
  roster: readonly PlayerEnum[],
  showAll: boolean,
): Split[] {
  const splits = Object.entries(scores)
    .map(([side, odds]): Split => {
      const favored = side.split(",").filter(isKnownPlayer)
      return {
        teams: [favored, roster.filter((name) => !favored.includes(name))],
        odds,
      }
    })
    .sort((a, b) => a.odds - b.odds)
  if (showAll || splits.length === 0) return splits
  const limit = Math.max(MAX_SHOWN_FAVORITE, splits[0].odds)
  return splits.filter((split) => split.odds <= limit)
}

/** Past results of this split as [first team's wins, second team's wins]. */
export function pastResults(
  records: readonly SplitRecord[],
  teams: Teams,
): [number, number] | null {
  if (teams.length !== 2) return null
  const [first, second] = teams.map(sideKey)
  for (const r of records) {
    const [one, two] = [sideKey(r.team1), sideKey(r.team2)]
    if (one === first && two === second) return [r.team1_wins, r.team2_wins]
    if (one === second && two === first) return [r.team2_wins, r.team1_wins]
  }
  return null
}

/** Team sizes (2 to 4) that divide this many players into three or more teams. */
export function tournamentSizes(count: number): number[] {
  return [2, 3, 4].filter((size) => count % size === 0 && count / size >= 3)
}
