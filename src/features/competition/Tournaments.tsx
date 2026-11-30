import Alert from "@mui/material/Alert"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import Table from "@mui/material/Table"
import TableBody from "@mui/material/TableBody"
import TableCell from "@mui/material/TableCell"
import TableContainer from "@mui/material/TableContainer"
import TableHead from "@mui/material/TableHead"
import TableRow from "@mui/material/TableRow"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import {
  getMatchByIdApiMatchMatchIdGetOptions,
  getTournamentReportApiTournamentReportTournamentNameGetOptions,
  getTournamentResultsApiTournamentResultsGetOptions,
} from "../../api/@tanstack/react-query.gen"
import type {
  MatchInfo,
  MatchupResult,
  TournamentResult,
  WinLoss,
} from "../../api/types.gen"
import Loading from "../../components/Loading"
import { MatchCard } from "../../components/MatchCard"
import Page from "../../components/Page"
import { PlayerChip } from "../../components/PlayerChip"
import { queryFallback } from "../../components/QueryState"
import { useIsAdmin } from "../../lib/AuthContext"
import { growInSx } from "../../lib/motion"
import {
  CHART_LOSS,
  recordColor,
  WIN_COLOR,
  WIN_COLOR_SOFT,
} from "../../lib/theme"

function teamAlias(players: string): string {
  switch (players) {
    case "OneThree111+Pancake":
      return "Pan31"
    case "CoreDawg+Neo":
      return "NeDog"
    case "EnragedFerret+Gorn":
      return "Gorret"
    case "Syn+WildCard":
      return "Syld"
    case "Modus+Tytan":
      return "MoTy"
    case "STM+Skip":
      return "SkiTM"
    default:
      return players
  }
}

// Team keys arrive as "Syn,WildCard".
function teamMembers(team: string): string[] {
  return team.split(",")
}

function teamName(team: string): string {
  return teamAlias(teamMembers(team).join("+"))
}

function prettyTournamentName(name: string): string {
  return name.replaceAll("_", " ")
}

function TeamLabel(props: { team: string; bold?: boolean }) {
  return (
    <Stack
      direction="row"
      spacing={0.75}
      useFlexGap
      sx={{ alignItems: "center", flexWrap: "wrap" }}
    >
      <Typography
        variant="body2"
        sx={{
          fontWeight: props.bold === false ? 500 : 700,
          minWidth: "3.5rem",
        }}
      >
        {teamName(props.team)}
      </Typography>
      {teamMembers(props.team).map((p) => (
        <PlayerChip key={p} name={p} size="small" />
      ))}
    </Stack>
  )
}

function ShowMatchesForMatchup(props: { matches: MatchInfo[] }) {
  if (props.matches.length === 0) {
    return (
      <Typography variant="body2" sx={{ color: "text.secondary" }}>
        No recorded matches to show.
      </Typography>
    )
  }
  return (
    <Stack>
      {props.matches.map((m) => (
        <MatchCard key={m.id} match={m} idx={0} />
      ))}
    </Stack>
  )
}

function LoadAndShowMatch(props: { matchId: number }) {
  // Same query options as Records, so a match opened on either page is
  // already in cache on the other.
  const query = useQuery(
    getMatchByIdApiMatchMatchIdGetOptions({
      path: { match_id: props.matchId },
    }),
  )
  const fallback = queryFallback(query, `match #${props.matchId}`)
  if (fallback) return fallback
  const match = query.data
  if (match == null) return null
  // A match with no duration hasn't finished parsing; keep waiting rather than
  // rendering a half-built card.
  if (match.duration_minutes == null) return <Loading />
  return <MatchCard match={match} idx={props.matchId} />
}

function DisplayMatchup(props: { matchup: MatchupResult }) {
  const gameDate = props.matchup.matches.find((m) => m.timestamp)?.timestamp
  const [a, b] = Object.entries(props.matchup.outcome)
  return (
    <Stack spacing={1.5}>
      {a && b && (
        <Paper variant="outlined" sx={{ p: 2 }}>
          <Stack
            direction={{ xs: "column", sm: "row" }}
            spacing={2}
            sx={{ alignItems: { sm: "center" } }}
          >
            <Box sx={{ flex: 1 }}>
              <TeamLabel team={a[0]} bold={a[1].wins >= b[1].wins} />
            </Box>
            <Typography
              variant="h5"
              sx={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}
            >
              {a[1].wins} – {b[1].wins}
            </Typography>
            <Box
              sx={{
                flex: 1,
                display: "flex",
                justifyContent: { sm: "flex-end" },
              }}
            >
              <TeamLabel team={b[0]} bold={b[1].wins >= a[1].wins} />
            </Box>
          </Stack>
          {gameDate && (
            <Typography
              variant="caption"
              sx={{ color: "text.secondary", display: "block", mt: 1 }}
            >
              Played {gameDate.toDateString()}
            </Typography>
          )}
        </Paper>
      )}
      {props.matchup.override && (
        <Alert severity="warning">{props.matchup.override}</Alert>
      )}
      <ShowMatchesForMatchup matches={props.matchup.matches} />
    </Stack>
  )
}

/** Wins, games still to play and losses, out of every game a team will play. */
function RecordBar(props: { wins: number; losses: number; total: number }) {
  const pct = (n: number) => `${(100 * n) / Math.max(1, props.total)}%`
  const remaining = Math.max(0, props.total - props.wins - props.losses)
  return (
    <Box
      sx={{
        display: "flex",
        height: 10,
        borderRadius: 5,
        overflow: "hidden",
        bgcolor: "action.hover",
      }}
    >
      <Box sx={{ width: pct(props.wins), bgcolor: WIN_COLOR, ...growInSx }} />
      <Box sx={{ width: pct(remaining), bgcolor: WIN_COLOR_SOFT }} />
      <Box sx={{ width: pct(props.losses), bgcolor: CHART_LOSS }} />
    </Box>
  )
}

function TeamRecordsTable(props: {
  records: { [key: string]: WinLoss }
  total: number
  complete: boolean
}) {
  const rows = Object.entries(props.records).sort(
    ([, x], [, y]) => y.wins - x.wins || x.losses - y.losses,
  )
  return (
    <TableContainer component={Paper} variant="outlined">
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell sx={{ width: 32 }}>#</TableCell>
            <TableCell>Team</TableCell>
            <TableCell align="right">W–L</TableCell>
            <TableCell align="right">Win %</TableCell>
            <TableCell sx={{ width: { sm: "35%" }, minWidth: 140 }}>
              {props.complete ? "Record" : "Record · still to play"}
            </TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map(([team, wl], i) => {
            const played = wl.wins + wl.losses
            const remaining = props.total - played
            return (
              <TableRow key={team} hover>
                <TableCell sx={{ color: "text.secondary" }}>{i + 1}</TableCell>
                <TableCell>
                  <TeamLabel team={team} />
                </TableCell>
                <TableCell
                  align="right"
                  sx={{ fontVariantNumeric: "tabular-nums" }}
                >
                  {wl.wins}–{wl.losses}
                </TableCell>
                <TableCell
                  align="right"
                  sx={{
                    fontVariantNumeric: "tabular-nums",
                    fontWeight: 600,
                    color:
                      played === 0
                        ? "text.secondary"
                        : recordColor(wl.wins, wl.losses),
                  }}
                >
                  {played ? `${((100 * wl.wins) / played).toFixed(0)}%` : "—"}
                </TableCell>
                <TableCell>
                  <RecordBar
                    wins={wl.wins}
                    losses={wl.losses}
                    total={props.total}
                  />
                  {remaining > 0 && (
                    <Typography
                      variant="caption"
                      sx={{ color: "text.secondary" }}
                    >
                      {remaining} left · can reach {wl.wins + remaining} wins
                    </Typography>
                  )}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function MatchupPicker(props: {
  matchups: MatchupResult[]
  selected: number
  onChange: (value: number) => void
}) {
  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))",
        gap: 1,
      }}
    >
      {props.matchups.map((m, i) => {
        const [a, b] = Object.entries(m.outcome)
        const played = Object.values(m.outcome).some(
          (wl) => wl.wins + wl.losses > 0,
        )
        const selected = i === props.selected
        return (
          <Button
            // biome-ignore lint/suspicious/noArrayIndexKey: the index is the selection value; the list never reorders.
            key={i}
            size="small"
            disableElevation
            disabled={!played}
            variant={selected ? "contained" : "outlined"}
            color={selected ? "primary" : "inherit"}
            onClick={() => props.onChange(i)}
            sx={{
              textTransform: "none",
              justifyContent: "space-between",
              borderColor: selected ? undefined : "divider",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {a && b ? (
              <>
                <span>{teamName(a[0])}</span>
                <strong>
                  {a[1].wins}–{b[1].wins}
                </strong>
                <span>{teamName(b[0])}</span>
              </>
            ) : (
              "—"
            )}
          </Button>
        )
      })}
    </Box>
  )
}

function DisplayMatchupsPlayed(props: { matchups: MatchupResult[] }) {
  const [selected, setSelected] = React.useState<number>(0)
  const matchup = props.matchups[selected]

  if (!matchup) {
    return (
      <Typography sx={{ color: "text.secondary" }}>
        No matchups played yet.
      </Typography>
    )
  }
  return (
    <Stack spacing={2}>
      <MatchupPicker
        matchups={props.matchups}
        selected={selected}
        onChange={setSelected}
      />
      <DisplayMatchup matchup={matchup} />
    </Stack>
  )
}

function DisplayTournamentStats(props: { result: TournamentResult }) {
  const [selectedMatch, setSelectedMatch] = React.useState<number | null>(null)
  const debug = useIsAdmin()
  const show = props.result.complete === true || debug
  const reportQuery = useQuery({
    ...getTournamentReportApiTournamentReportTournamentNameGetOptions({
      path: { tournament_name: props.result.tournament.name },
    }),
    // An in-progress tournament has no report to show, so don't ask for one.
    enabled: show,
  })
  const touramentStats = reportQuery.data ?? null

  if (!show) {
    return (
      <Alert severity="info">
        Tournament stats appear once the tournament is complete.
      </Alert>
    )
  }
  const reportFallback = queryFallback(reportQuery, "this tournament's report")
  if (reportFallback) return reportFallback
  if (touramentStats == null) return null
  function matchButton(mId: number | null | undefined) {
    if (mId === null || mId === undefined) {
      return null
    }
    return (
      <Button
        size="small"
        variant={selectedMatch === mId ? "contained" : "text"}
        disableElevation
        onClick={() => setSelectedMatch(mId)}
        sx={{ fontVariantNumeric: "tabular-nums" }}
      >
        #{mId}
      </Button>
    )
  }

  return (
    <Stack spacing={1.5}>
      {selectedMatch && <LoadAndShowMatch matchId={selectedMatch} />}
      <TableContainer component={Paper} variant="outlined">
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell sx={{ width: "30%" }}>Stat</TableCell>
              <TableCell>Value</TableCell>
              <TableCell>Player</TableCell>
              <TableCell>Match</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {touramentStats.stats.map((s) => {
              return (
                <TableRow
                  // Per-team stats repeat one statName ("Average match duration").
                  key={`${s.stat_name}-${s.player}`}
                  hover
                >
                  <TableCell>{s.stat_name}</TableCell>
                  <TableCell>{`${s.value}`}</TableCell>
                  <TableCell>{s.player}</TableCell>
                  <TableCell>{matchButton(s.match_id)}</TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </TableContainer>
    </Stack>
  )
}

function SectionTitle(props: { children: React.ReactNode }) {
  return (
    <Typography variant="subtitle1" sx={{ fontWeight: 700, mt: 3, mb: 1 }}>
      {props.children}
    </Typography>
  )
}

function DisplayTournamentResult(props: { result: TournamentResult }) {
  const { tournament, complete } = props.result
  return (
    <Box
      sx={{ "& + &": { mt: 5, pt: 3, borderTop: 1, borderColor: "divider" } }}
    >
      <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
        <Typography variant="h6" sx={{ textTransform: "capitalize" }}>
          {prettyTournamentName(tournament.name)}
        </Typography>
        <Chip
          size="small"
          label={complete ? "Complete" : "In progress"}
          color={complete ? "default" : "primary"}
          variant="outlined"
        />
      </Stack>
      <Typography variant="body2" sx={{ color: "text.secondary" }}>
        {tournament.start_date.toLocaleDateString()} –{" "}
        {tournament.end_date.toLocaleDateString()} ·{" "}
        {tournament.total_games_played_per_team} games per team
      </Typography>
      <SectionTitle>Standings</SectionTitle>
      <TeamRecordsTable
        records={props.result.records}
        total={tournament.total_games_played_per_team}
        complete={complete}
      />
      <SectionTitle>Matchups</SectionTitle>
      <DisplayMatchupsPlayed matchups={props.result.matchups} />
      <SectionTitle>Tournament stats</SectionTitle>
      <DisplayTournamentStats result={props.result} />
    </Box>
  )
}

export default function DisplayTournamentResults() {
  const query = useQuery(getTournamentResultsApiTournamentResultsGetOptions())

  const fallback = queryFallback(query, "tournaments")
  if (fallback) return fallback
  const touramentResults = query.data as TournamentResult[]
  return (
    <Page
      title="Tournaments"
      description="Every tournament we have run, with its standings and the games that decided them."
    >
      {touramentResults.map((r) => (
        <DisplayTournamentResult key={r.tournament.name} result={r} />
      ))}
    </Page>
  )
}
