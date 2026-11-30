import KeyboardArrowDownIcon from "@mui/icons-material/KeyboardArrowDown"
import KeyboardArrowUpIcon from "@mui/icons-material/KeyboardArrowUp"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Collapse from "@mui/material/Collapse"
import IconButton from "@mui/material/IconButton"
import LinearProgress from "@mui/material/LinearProgress"
import Link from "@mui/material/Link"
import Slider from "@mui/material/Slider"
import Table from "@mui/material/Table"
import TableBody from "@mui/material/TableBody"
import TableCell from "@mui/material/TableCell"
import TableContainer from "@mui/material/TableContainer"
import TableHead from "@mui/material/TableHead"
import TableRow from "@mui/material/TableRow"
import Tooltip from "@mui/material/Tooltip"
import Typography from "@mui/material/Typography"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import * as React from "react"
import { Link as RouterLink } from "react-router"
import { listNightMvpsApiAdminMvpGetOptions } from "../../api/@tanstack/react-query.gen"
import type {
  MvpCandidate,
  MvpSettings,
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
function help(t: MvpSettings) {
  const w = weightShares(t)
  return {
    record:
      "Wins and losses in the night's counted 2v2–4v4 games. 1v1s and FFAs are left out, so this can differ from the recap.",
    share: `The player's part of their team's contribution, averaged over the night: ${asPct(w.damage)} their part of the enemy units and buildings their team destroyed (by build cost), ${asPct(w.income)} their part of the money their team collected, and ${asPct(w.loss)} for losing less of the team's value than their teammates. AIs aren't in the pool. Scaled so an average player in any format is 33.3.`,
    expected:
      "The share the model predicted before the game, from earlier nights only: the player's usual output adjusted for their general, map, format, game length, teammates and opponents. Uses no ratings.",
    score: `Share minus expected, averaged over the night's games and shrunk toward 0 for small samples (sum of excesses / (games + ${t.shrinkGames})). Positive means they did more than usual for that situation. MVP needs at least ${t.minScore}.`,
    aboveThreshold: `Whether the score reaches ${t.minScore}.`,
    dropOne: `Drop each game in turn and rerun: the share of reruns in which this player still has the top score. MVP needs ${Math.round(t.minDropOneAgreement * 100)}%, so one huge game can't carry the night alone.`,
    history: `Counted games and nights before this one. Eligibility needs ${t.minPriorGames} games over ${t.minPriorNights} nights, so the expectation has something to go on.`,
    eligibility: `Eligible players have at least ${t.minGames} games and ${Math.round(t.minNightFraction * 100)}% of the night's games, plus enough history. Record doesn't matter.`,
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
  const h = help(props.night.settings)
  const minScore = props.night.settings.minScore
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
              {c.score >= minScore ? "yes" : "no"}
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

type SettingKey = keyof MvpSettings

// Ridge penalties span orders of magnitude, so their slider steps through these.
const PENALTIES = [0.25, 0.5, 1, 2, 5, 10, 20, 50, 100, 250]

interface SliderSpec {
  key: SettingKey
  label: string
  help: string
  min: number
  max: number
  step: number
  format?: (v: number, settings: MvpSettings) => string
  log?: boolean
}

const asPct = (v: number) => `${Math.round(v * 100)}%`

const WEIGHT_NOTE =
  "The three weights are relative: the server divides each by their sum, and the label shows the resulting share."

// Mirrors mvp._weights: the three weights normalized to sum to 1.
function weightShares(s: MvpSettings) {
  const total = s.damageWeight + s.incomeWeight + s.lossWeight
  if (total <= 0) return { damage: 1 / 3, income: 1 / 3, loss: 1 / 3 }
  return {
    damage: s.damageWeight / total,
    income: s.incomeWeight / total,
    loss: s.lossWeight / total,
  }
}

const SLIDERS: SliderSpec[] = [
  {
    key: "minScore",
    label: "Minimum score",
    help: "The top eligible player needs at least this score to be MVP. Higher means fewer, clearer MVPs.",
    min: 0,
    max: 10,
    step: 0.25,
  },
  {
    key: "minDropOneAgreement",
    label: "Drop-one agreement",
    help: "How often the leader must stay on top when each game is dropped in turn. Higher rejects nights carried by one game.",
    min: 0,
    max: 1,
    step: 0.05,
    format: asPct,
  },
  {
    key: "damageWeight",
    label: "Damage weight",
    help: `Relative weight of enemy units and buildings destroyed (by build cost). ${WEIGHT_NOTE}`,
    min: 0,
    max: 1,
    step: 0.01,
    format: (_, s) => asPct(weightShares(s).damage),
  },
  {
    key: "incomeWeight",
    label: "Income weight",
    help: `Relative weight of money collected. ${WEIGHT_NOTE}`,
    min: 0,
    max: 1,
    step: 0.01,
    format: (_, s) => asPct(weightShares(s).income),
  },
  {
    key: "lossWeight",
    label: "Loss weight",
    help: `Relative weight of losing less: credit for a smaller part of the team's units and buildings destroyed by the enemy. ${WEIGHT_NOTE}`,
    min: 0,
    max: 1,
    step: 0.01,
    format: (_, s) => asPct(weightShares(s).loss),
  },
  {
    key: "shrinkGames",
    label: "Shrinkage (pseudo-games)",
    help: "Zero-excess games blended into each night score, pulling short nights toward 0. 0 is a plain average.",
    min: 0,
    max: 10,
    step: 0.5,
  },
  {
    key: "minGames",
    label: "Minimum games",
    help: "Games a player must have played that night to be eligible.",
    min: 1,
    max: 10,
    step: 1,
  },
  {
    key: "minNightFraction",
    label: "Minimum share of the night",
    help: "Share of the night's counted games a player must also have played.",
    min: 0,
    max: 1,
    step: 0.05,
    format: asPct,
  },
  {
    key: "minPriorGames",
    label: "Earlier games needed",
    help: "Counted games before this night needed to be eligible, so the expectation has something to go on.",
    min: 0,
    max: 100,
    step: 5,
  },
  {
    key: "minPriorNights",
    label: "Earlier nights needed",
    help: "Nights played before this one needed to be eligible.",
    min: 0,
    max: 20,
    step: 1,
  },
  {
    key: "playerPenalty",
    label: "Model: player penalty",
    help: "Ridge penalty on each player's own term. Lower lets the expectation follow a player's history more closely. Changing it refits the model (a few seconds).",
    min: 0,
    max: PENALTIES.length - 1,
    step: 1,
    log: true,
  },
  {
    key: "contextPenalty",
    label: "Model: context penalty",
    help: "Ridge penalty on general, map, format, version and teammate/opponent terms. Lower lets context move the expectation more. Changing it refits the model (a few seconds).",
    min: 0,
    max: PENALTIES.length - 1,
    step: 1,
    log: true,
  },
]

function nearestPenalty(v: number): number {
  let best = 0
  PENALTIES.forEach((p, i) => {
    if (Math.abs(Math.log(p / v)) < Math.abs(Math.log(PENALTIES[best] / v)))
      best = i
  })
  return best
}

function SettingSlider(props: {
  spec: SliderSpec
  settings: MvpSettings
  changed: boolean
  onCommit: (v: number) => void
}) {
  const { spec } = props
  const toSlider = (v: number) => (spec.log ? nearestPenalty(v) : v)
  const fromSlider = (v: number) => (spec.log ? PENALTIES[v] : v)
  const [dragging, setDragging] = React.useState<number | null>(null)
  const shown = dragging ?? toSlider(props.settings[spec.key])
  const real = fromSlider(shown)
  return (
    <Box>
      <Tooltip title={spec.help} arrow placement="top-start">
        <Typography
          variant="body2"
          sx={{ cursor: "help", fontWeight: props.changed ? 600 : 400 }}
        >
          {spec.label}:{" "}
          {spec.format
            ? spec.format(real, { ...props.settings, [spec.key]: real })
            : real}
        </Typography>
      </Tooltip>
      <Slider
        size="small"
        min={spec.min}
        max={spec.max}
        step={spec.step}
        value={shown}
        aria-label={spec.label}
        onChange={(_, v) => setDragging(v as number)}
        onChangeCommitted={(_, v) => {
          setDragging(null)
          props.onCommit(fromSlider(v as number))
        }}
      />
    </Box>
  )
}

function SettingsPanel(props: {
  current: MvpSettings
  overrides: Partial<MvpSettings>
  onChange: (o: Partial<MvpSettings>) => void
}) {
  return (
    <Box sx={{ mb: 2 }}>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
          columnGap: 4,
        }}
      >
        {SLIDERS.map((spec) => (
          <SettingSlider
            key={spec.key}
            spec={spec}
            settings={props.current}
            changed={spec.key in props.overrides}
            onCommit={(v) =>
              props.onChange({ ...props.overrides, [spec.key]: v })
            }
          />
        ))}
      </Box>
      <Button
        size="small"
        disabled={Object.keys(props.overrides).length === 0}
        onClick={() => props.onChange({})}
      >
        Reset to live rule
      </Button>
    </Box>
  )
}

function Summary(props: { nights: NightMvpResult[] }) {
  const counts = new Map<string, number>()
  for (const n of props.nights) {
    const k = n.mvp ? "mvp" : (n.noMvpReason ?? "none")
    counts.set(k, (counts.get(k) ?? 0) + 1)
  }
  const winners = new Map<string, number>()
  for (const n of props.nights)
    if (n.mvp) winners.set(n.mvp, (winners.get(n.mvp) ?? 0) + 1)
  const parts = Object.entries(REASON_TEXT)
    .filter(([k]) => counts.get(k))
    .map(([k, text]) => `${text.toLowerCase()} ${counts.get(k)}`)
  const top = [...winners.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([name, k]) => `${name} ${k}`)
    .join(", ")
  return (
    <Typography variant="body2" sx={{ mb: 1 }}>
      <strong>
        MVP on {counts.get("mvp") ?? 0} of {props.nights.length} nights
      </strong>
      {parts.length > 0 && ` · ${parts.join(" · ")}`}
      {top && (
        <>
          <br />
          Winners: {top}
        </>
      )}
    </Typography>
  )
}

export default function NightMvp() {
  const [overrides, setOverrides] = React.useState<Partial<MvpSettings>>({})
  const query = useQuery({
    ...listNightMvpsApiAdminMvpGetOptions({
      query: { nights: NIGHTS, ...overrides },
    }),
    placeholderData: keepPreviousData,
  })
  return (
    <Page title="Night MVP">
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Admin-only experiment. Counts decided 2v2–4v4 games (at most one AI).
        Hover a setting or column header for what it means. Slider changes apply
        only to this page; the live rule is the defaults.
      </Typography>
      <QueryState query={query} what="MVP results">
        {(nights) =>
          nights[0] ? (
            <>
              <SettingsPanel
                current={nights[0].settings}
                overrides={overrides}
                onChange={setOverrides}
              />
              <Box sx={{ height: 4, mb: 1 }}>
                {query.isFetching && <LinearProgress />}
              </Box>
              <Summary nights={nights} />
              <NightsTable nights={nights} settings={nights[0].settings} />
            </>
          ) : (
            <Typography>No counted nights yet.</Typography>
          )
        }
      </QueryState>
    </Page>
  )
}

function NightsTable(props: {
  nights: NightMvpResult[]
  settings: MvpSettings
}) {
  const h = help(props.settings)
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
