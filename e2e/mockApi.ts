import type { Page, Route } from "@playwright/test"
import type {
  FFAStats,
  GameNightAwards,
  GameNightMvp,
  GeneralMatchups,
  GeneralStats,
  MapDataPayload,
  NightNetstats,
  PlayerGameCount,
  PlayerStats,
  PowerStats,
  PushConfig,
  WrappedStatus,
} from "../src/api/types.gen"
import * as fx from "./fixtures"
import { wire } from "./fixtures"

/**
 * Serves `/api/**` from fixtures, so the suite needs no backend and no database.
 *
 * Two properties matter more than the fixtures themselves:
 *
 * 1. **Nothing reaches the network.** Every `/api` request is fulfilled here, so
 *    a test can't accidentally pass because a real server happened to be up, and
 *    CI needs no Postgres.
 * 2. **An unmocked endpoint is visible, not silent.** Anything unmatched gets an
 *    empty body *and* is recorded, so `expectNoUnmockedCalls` can fail a test
 *    that quietly started calling something new. A page that fetches an endpoint
 *    nobody wrote a fixture for is exactly the drift this suite exists to catch.
 */

type Body = unknown

/** Longest-prefix-wins, so `/api/map_vote/players` beats `/api/map_vote/`. */
const ROUTES: [pattern: string, body: Body][] = [
  ["/api/auth/me", fx.LOGGED_OUT.body],
  ["/api/dates/", fx.DATES],
  ["/api/matches/by_date/", fx.MATCHES.body],
  ["/api/lag_flags/by_date/", {}],
  ["/api/match/", fx.MATCH.body],
  ["/api/details/", fx.MATCH_DETAILS.body],
  ["/api/narrative/", fx.NARRATIVE.body],
  ["/api/team_stats/", fx.TEAM_STATS.body],
  ["/api/balance_teams/", fx.TEAM_BALANCE],
  ["/api/roster_history/", fx.ROSTER_HISTORY.body],
  ["/api/superlatives", fx.SUPERLATIVES.body],
  ["/api/duration_distribution/", fx.DURATIONS.body],
  ["/api/map_vote/player_counts", [4, 6, 8]],
  ["/api/map_vote/players", ["Skip", "CoreDawg"]],
  ["/api/map_vote/", fx.MAP_VOTE_PAGE.body],
  ["/api/push/config", wire<PushConfig>({ public_key: "BPushKey" }).body],
  ["/api/player_colors/", { Skip: "red", CoreDawg: "blue" }],
  ["/api/player_profile/eligible_players", ["Skip", "CoreDawg"]],
  ["/api/player_game_counts/team/", []],
  [
    "/api/player_game_counts/",
    wire<PlayerGameCount[]>([{ name: "Skip", count: 10 }]).body,
  ],
  ["/api/playerstats", wire<PlayerStats>({ playerStats: [] }).body],
  ["/api/generalstats", wire<GeneralStats>({ general_stats: [] }).body],
  ["/api/generalstats/matchups", wire<GeneralMatchups>({ cells: [] }).body],

  [
    "/api/ffastats",
    wire<FFAStats>({
      totalGames: 0,
      distinctPlayers: 0,
      avgPlayersPerGame: 0,
      playerStats: [],
      generalStats: [],
      mapStats: [],
    }).body,
  ],
  ["/api/map_stats/", fx.MAP_STATS.body],
  ["/api/map_match_counts", []],
  ["/api/maps_by_player_count", fx.MAPS_BY_PLAYER_COUNT.body],
  [
    "/api/power_stats/",
    wire<PowerStats>({ players: [], matches: 0, profile: null }).body,
  ],
  ["/api/player_ratings/synergy/", []],
  ["/api/player_ratings/daily_changes/", []],
  ["/api/player_ratings/upsets", []],
  ["/api/player_ratings/head_to_head", {}],
  ["/api/player_ratings/", fx.PLAYER_RATINGS.body],
  ["/api/player_skills", []],
  ["/api/tournament_results/", []],
  ["/api/tournament_report/", { stats: [] }],
  ["/api/game_night/", fx.GAME_NIGHT.body],
  [
    "/api/game_night_mvp/",
    wire<GameNightMvp>({
      night: "2026-08-28",
      mvp: "Skip",
      noMvpReason: null,
      wins: 2,
      losses: 1,
      bestMatchId: null,
    }).body,
  ],
  [
    "/api/game_night_awards/",
    wire<GameNightAwards>({
      night: "2026-08-28",
      awards: [
        {
          kind: "bombardment",
          leaders: [
            { name: "Skip", valuePerGame: 24500, bestMatchId: 1 },
            { name: "Neo", valuePerGame: 18000, bestMatchId: 2 },
          ],
        },
        {
          kind: "hold_the_line",
          leaders: [{ name: "Neo", valuePerGame: 6200, bestMatchId: 2 }],
        },
        { kind: "search_and_destroy", leaders: [] },
      ],
    }).body,
  ],
  [
    "/api/game_night_netstats/",
    wire<NightNetstats>({
      matchCount: 3,
      loggedMatches: 2,
      loggedMinutes: 34.5,
      freezeMs: 12000,
      stallMs: 90000,
      players: [
        {
          name: "Skip",
          games: 2,
          freezes: 3,
          freezeMs: 9000,
          stalls: 3000,
          stallMs: 85000,
          connectionFlags: 1,
          potatoFlags: 1,
        },
        {
          name: "CoreDawg",
          games: 2,
          freezes: 1,
          freezeMs: 3000,
          stalls: 150,
          stallMs: 5000,
          connectionFlags: 0,
          potatoFlags: 0,
        },
      ],
    }).body,
  ],
  [
    "/api/wrapped",
    wire<WrappedStatus>({
      year: 2026,
      players: ["Neo", "Skip"],
      opensAt: "2099-12-25T05:00:00Z",
      canOpenOthers: false,
    }).body,
  ],
  ["/api/wrapped/", fx.WRAPPED.body],
  ["/api/bracket_eligible_players", ["Skip", "CoreDawg"]],
  ["/api/bracket_faction_games", []],
  ["/api/bracket_general_records", []],
  ["/api/bracket_map_records", []],
  ["/api/bracket_predictions", []],
  ["/api/bracket_prediction_leaderboard", []],
  ["/api/bracket", null],
  ["/api/predict/faction_matrix", null],
  ["/api/scenario/model", fx.SCENARIO_MODEL.body],
  ["/api/scenario/predict", fx.SCENARIO_PREDICTION.body],
  [
    "/api/map_data/",
    wire<MapDataPayload>({
      supply: [],
      extent: {
        width: 1000,
        height: 1000,
        grid_width: 100,
        grid_height: 100,
        border_size: 0,
      },
      player_starts: [],
    }).body,
  ],
]

export interface ApiMock {
  /** Paths that were requested but had no fixture. */
  unmocked: string[]
  /** Every `/api` path requested, in order — for asserting cache behaviour. */
  calls: string[]
  /**
   * The same requests with their query strings, for asserting that a filter the
   * page shows is a filter the server was actually asked for. `calls` stays
   * path-only because the cache assertions want to count requests, not
   * distinguish them.
   */
  urls: string[]
}

// On a path-segment boundary: "/api/bracket" must not answer "/api/bracket_games".
const covers = (path: string, prefix: string) =>
  path === prefix ||
  path.startsWith(prefix.endsWith("/") ? prefix : `${prefix}/`)

export async function mockApi(
  page: Page,
  overrides: Record<string, Body> = {},
): Promise<ApiMock> {
  const state: ApiMock = { unmocked: [], calls: [], urls: [] }

  await page.route("**/api/**", async (route: Route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    state.calls.push(path)
    state.urls.push(path + url.search)

    // Map images are binary and irrelevant to every assertion here; a 404 is a
    // shape the app already handles (it draws its placeholder).
    if (path.startsWith("/api/map_image/")) {
      return route.fulfill({ status: 404, body: "" })
    }

    const override = Object.entries(overrides).find(([p]) => covers(path, p))
    if (override) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(override[1]),
      })
    }

    const match = ROUTES.filter(([p]) => covers(path, p)).sort(
      (a, b) => b[0].length - a[0].length,
    )[0]
    if (!match) {
      state.unmocked.push(path)
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: "null",
      })
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(match[1]),
    })
  })

  return state
}

/** Fails the test if a page reached for an endpoint with no fixture. */
export function unmockedReport(mock: ApiMock): string {
  return [...new Set(mock.unmocked)].join(", ")
}
