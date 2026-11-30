import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown"
import KeyboardArrowUpIcon from "@mui/icons-material/KeyboardArrowUp"
import Chip from "@mui/material/Chip"
import Collapse from "@mui/material/Collapse"
import IconButton from "@mui/material/IconButton"
import Link from "@mui/material/Link"
import Table from "@mui/material/Table"
import TableBody from "@mui/material/TableBody"
import TableCell from "@mui/material/TableCell"
import TableContainer from "@mui/material/TableContainer"
import TableHead from "@mui/material/TableHead"
import TableRow from "@mui/material/TableRow"
import Tooltip from "@mui/material/Tooltip"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import { Link as RouterLink } from "react-router"
import { listNightMvpsApiAdminMvpGetOptions } from "../../api/@tanstack/react-query.gen"
import type {
  MvpCandidate,
  MvpThresholds,
  NightMvp as NightMvpResult,
} from "../../api/types.gen"
import Page from "../../components/Page"
import QueryState from "../../components/QueryState"
import { gameNightHref, matchHref } from "../../lib/links"

const NIGHTS = 60

const REASON_TEXT: Record<string, string> = {
  insufficient_data: "Some games have no stats",
  no_eligible_player: "No eligible player",
  tie: "Tied at the top",
  below_threshold: "Nobody stood out enough",
  unstable: "Lead depends on one game",
}

const REASON_HELP: Record<string, string> = {
  insufficient_data:
    "At least one counted game is missing stats, so shares and records can't be trusted for the night.",
  no_eligible_player:
    "Nobody played enough of the night's games or had enough earlier history.",
  tie: "Two eligible players have exactly the same score.",
  below_threshold:
    "The top eligible player's score is under the minimum, so nobody stood out enough.",
  unstable:
    "The top player loses the lead in too many reruns with one game dropped, so one game is carrying them.",
}

const pct = (v: number | null | undefined) =>
  v == null ? "–" : `${v.toFixed(1)}`
const isoDay = (d: Date) => d.toISOString().slice(0, 10)

// Column explanations, shown on hover so the tables stay narrow.
function help(t: MvpThresholds) {
  const damage = Math.round(t.damageWeight * 100)
  return {
    record:
      "Wins and losses in the night's counted 2v2–4v4 games. 1v1s and FFAs are left out, so this can differ from the recap.",
    share: `The player's part of their team's contribution, averaged over the night: ${damage}% of the enemy units and buildings their team destroyed (by build cost) plus ${100 - damage}% of the money their team collected. AIs aren't in the pool. Scaled so an average player in any format is 33.3.`,
    expected:
      "The share the model predicted before the game, from earlier nights only: the player's usual output adjusted for their general, map, format, game length, teammates and opponents. Uses no ratings.",
    score: `Share minus expected, averaged over the night's games and shrunk toward 0 for small samples (× games / (games + 3)). Positive means they did more than usual for that situation. MVP needs at least ${t.minScore}.`,
    aboveThreshold: `Whether the score reaches ${t.minScore}.`,
    dropOne: `Drop each game in turn and rerun: the share of reruns in which this player still has the top score. MVP needs ${Math.round(t.minDropOneAgreement * 100)}%, so one huge game can't carry the night alone.`,
    history: `Counted games and nights before this one. Eligibility needs ${t.minPriorGames} games over ${t.minPriorNights} nights, so the expectation has something to go on.`,
    eligibility: `Eligible players have at least ${t.minGames} games and half the night's games, plus enough history. Record doesn't matter.`,
    games:
      "Each counted game: W or L, then share / expected for that game. Click one to open the match.",
    scoredGames:
      "Games with stats for every human / games counted. If any counted game lacks stats, no MVP is given.",
    top: "The eligible player with the highest score, and their record.",
  }
}

function HeaderCell(props: { label: string; help: string; align?: "right" }) {
  return (
    <TableCell align={props.align}>
      <Tooltip title={props.help} arrow>
        <span style={{ textDecoration: "underline dotted", cursor: "help" }}>
          {props.label}
        </span>
      </Tooltip>
    </TableCell>
  )
}

function leader(night: NightMvpResult): MvpCandidate | undefined {
  return night.candidates.find((c) => c.eligible)
}

function CandidateTable(props: { night: NightMvpResult }) {
  const { thresholds } = props.night
  const h = help(thresholds)
  return (
    <Table size="small">
      <TableHead>
        <TableRow>
          <TableCell>Player</TableCell>
          <HeaderCell label="Team-game record" help={h.record} />
          <HeaderCell label="Share" help={h.share} align="right" />
          <HeaderCell label="Expected" help={h.expected} align="right" />
          <HeaderCell label="Score" help={h.score} align="right" />
          <HeaderCell
            label="Above threshold"
            help={h.aboveThreshold}
            align="right"
          />
          <HeaderCell label="Drop-one" help={h.dropOne} align="right" />
          <HeaderCell
            label="Earlier games / nights"
            help={h.history}
            align="right"
          />
          <HeaderCell label="Eligibility" help={h.eligibility} />
          <HeaderCell label="Games (share / expected)" help={h.games} />
        </TableRow>
      </TableHead>
      <TableBody>
        {props.night.candidates.map((c) => (
          <TableRow key={c.name}>
            <TableCell>{c.name}</TableCell>
            <TableCell>
              {c.wins}–{c.losses}
              {c.scoredGames < c.games && ` (${c.scoredGames} scored)`}
            </TableCell>
            <TableCell align="right">{pct(c.actualShare)}</TableCell>
            <TableCell align="right">{pct(c.expectedShare)}</TableCell>
            <TableCell align="right">{c.score.toFixed(2)}</TableCell>
            <TableCell align="right">
              {c.score >= thresholds.minScore ? "yes" : "no"}
            </TableCell>
            <TableCell align="right">
              {c.dropOneAgreement == null
                ? "–"
                : `${Math.round(c.dropOneAgreement * 100)}%`}
            </TableCell>
            <TableCell align="right">
              {c.priorGames} / {c.priorNights}
            </TableCell>
            <TableCell>{c.ineligibleReason ?? "eligible"}</TableCell>
            <TableCell>
              {c.perGame.map((g) => (
                <Link
                  key={g.matchId}
                  component={RouterLink}
                  to={matchHref(g.matchId)}
                  sx={{ mr: 1, whiteSpace: "nowrap" }}
                  color={g.won ? "success.main" : "error.main"}
                >
                  {g.won ? "W" : "L"} {pct(g.actualShare)}/
                  {pct(g.expectedShare)}
                </Link>
              ))}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}

function NightRow(props: { night: NightMvpResult }) {
  const { night } = props
  const [open, setOpen] = React.useState(false)
  const top = leader(night)
  const day = isoDay(night.night)
  return (
    <>
      <TableRow hover onClick={() => setOpen(!open)} sx={{ cursor: "pointer" }}>
        <TableCell padding="checkbox">
          <IconButton
            size="small"
            aria-label={open ? "Collapse night" : "Expand night"}
          >
            {open ? <KeyboardArrowUpIcon /> : <KeyboardArrowDownIcon />}
          </IconButton>
        </TableCell>
        <TableCell>
          <Link
            component={RouterLink}
            to={gameNightHref(day)}
            onClick={(e) => e.stopPropagation()}
          >
            {day}
          </Link>
        </TableCell>
        <TableCell>
          {night.mvp ? (
            <Chip color="primary" label={night.mvp} size="small" />
          ) : (
            <Tooltip title={REASON_HELP[night.noMvpReason ?? ""] ?? ""} arrow>
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ cursor: "help" }}
              >
                {REASON_TEXT[night.noMvpReason ?? ""] ?? "No MVP"}
              </Typography>
            </Tooltip>
          )}
        </TableCell>
        <TableCell>
          {top ? `${top.name} ${top.wins}–${top.losses}` : "–"}
        </TableCell>
        <TableCell align="right">{top ? top.score.toFixed(2) : "–"}</TableCell>
        <TableCell align="right">
          {top?.dropOneAgreement == null
            ? "–"
            : `${Math.round(top.dropOneAgreement * 100)}%`}
        </TableCell>
        <TableCell align="right">
          {night.scoredGames}/{night.countedGames}
        </TableCell>
      </TableRow>
      <TableRow>
        <TableCell sx={{ py: 0 }} colSpan={7}>
          <Collapse in={open} unmountOnExit>
            <TableContainer sx={{ my: 1 }}>
              <CandidateTable night={night} />
            </TableContainer>
          </Collapse>
        </TableCell>
      </TableRow>
    </>
  )
}

function Rules(props: { thresholds: MvpThresholds }) {
  const t = props.thresholds
  return (
    <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
      Admin-only experiment. Counts decided 2v2–4v4 games (at most one AI).
      Share is a player's contribution ({Math.round(t.damageWeight * 100)}%
      enemy destruction value, {Math.round((1 - t.damageWeight) * 100)}% income)
      as 3v3-equivalent percentage points of their team; expected comes from
      earlier nights only. MVP needs at least {t.minGames} games and half the
      night, {t.minPriorGames} earlier games over {t.minPriorNights} nights, a
      score of at least {t.minScore}, and to stay on top in at least{" "}
      {Math.round(t.minDropOneAgreement * 100)}% of one-game-dropped reruns.
    </Typography>
  )
}

export default function NightMvp() {
  const query = useQuery(
    listNightMvpsApiAdminMvpGetOptions({ query: { nights: NIGHTS } }),
  )
  return (
    <Page title="Night MVP">
      <QueryState query={query} what="MVP results">
        {(nights) => (
          <>
            {nights[0] && <Rules thresholds={nights[0].thresholds} />}
            {nights[0] && (
              <NightsTable nights={nights} thresholds={nights[0].thresholds} />
            )}
          </>
        )}
      </QueryState>
    </Page>
  )
}

function NightsTable(props: {
  nights: NightMvpResult[]
  thresholds: MvpThresholds
}) {
  const h = help(props.thresholds)
  return (
    <TableContainer>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell />
            <TableCell>Night</TableCell>
            <TableCell>MVP</TableCell>
            <HeaderCell label="Top eligible" help={h.top} />
            <HeaderCell label="Score" help={h.score} align="right" />
            <HeaderCell label="Drop-one" help={h.dropOne} align="right" />
            <HeaderCell
              label="Scored games"
              help={h.scoredGames}
              align="right"
            />
          </TableRow>
        </TableHead>
        <TableBody>
          {props.nights.map((n) => (
            <NightRow key={isoDay(n.night)} night={n} />
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
