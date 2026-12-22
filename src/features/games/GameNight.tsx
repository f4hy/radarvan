import ArrowBackIosNewIcon from "@mui/icons-material/ArrowBackIosNew"
import ArrowForwardIosIcon from "@mui/icons-material/ArrowForwardIos"
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome"
import CalendarMonthIcon from "@mui/icons-material/CalendarMonth"
import ExpandMoreIcon from "@mui/icons-material/ExpandMore"
import SignalWifiBadIcon from "@mui/icons-material/SignalWifiBad"
import Accordion from "@mui/material/Accordion"
import AccordionDetails from "@mui/material/AccordionDetails"
import AccordionSummary from "@mui/material/AccordionSummary"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Collapse from "@mui/material/Collapse"
import Divider from "@mui/material/Divider"
import IconButton from "@mui/material/IconButton"
import MenuItem from "@mui/material/MenuItem"
import Paper from "@mui/material/Paper"
import Select from "@mui/material/Select"
import Stack from "@mui/material/Stack"
import { alpha, useTheme } from "@mui/material/styles"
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
  getDatesApiDatesGetOptions,
  getGameNightAwardsApiGameNightAwardsNightGetOptions,
  getGameNightMvpApiGameNightMvpNightGetOptions,
  getGameNightNetstatsApiGameNightNetstatsNightGetOptions,
  getGameNightRecapApiGameNightNightGetOptions,
  getMatchesByDateApiMatchesByDateDateGetOptions,
} from "../../api/@tanstack/react-query.gen"
import type {
  GameNightAwards,
  GameNightHighlight,
  GameNightMvp,
  GameNightRecap,
  Matches,
  NightNetstats,
} from "../../api/types.gen"
import { AiBlurb, renderAiText } from "../../components/aiText"
import { NightAwards } from "../../components/GameNightAwards"
import { MvpBanner } from "../../components/GameNightMvp"
import Loading from "../../components/Loading"
import MatchActivityCalendar from "../../components/MatchActivityCalendar"
import { MatchCard } from "../../components/MatchCard"
import MatchNarrative from "../../components/MatchNarrative"
import MomentumSparkline from "../../components/MomentumSparkline"
import Page from "../../components/Page"
import PlayerChip from "../../components/PlayerChip"
import { queryFallback } from "../../components/QueryState"
import { hoverShadowSx, REDUCED_MOTION, staggerSx } from "../../lib/motion"
import { BRAND_COLOR, LOSS_COLOR, WIN_COLOR } from "../../lib/theme"
import { useUrlId, useUrlParam } from "../../lib/useUrlState"
import { formatPercent, localDate, winRateTone } from "../../lib/utils"

// Emoji per highlight kind. `kind` is a stable backend slug; an unrecognised
// one still renders (with the fallback), so adding a highlight server-side
// never needs a matching frontend change to be safe.
const HIGHLIGHT_ICONS: { [key: string]: string } = {
  best_record: "🔥",
  worst_record: "❄️",
  upset: "🐍",
  longest_game: "⏳",
  shortest_game: "⚡",
  first_blood: "🩸",
  apm: "🚀",
  superweapon: "☢️",
  power: "✴️",
  hunted: "🚜",
  momentum: "🎢",
  match_of_the_night: "🍿",
}

// The API lists newest first; a night is told, and numbered, from its first game.
const inPlayOrder = (night: Matches) => night.matches.toReversed()

const DATE_KEY = /^\d{4}-\d{2}-\d{2}$/
const NO_DATES: Record<string, number> = {}

function longDate(key: string): string {
  return localDate(key).toLocaleDateString("en-US", {
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
  })
}

function clockSpan(recap: GameNightRecap): string | null {
  if (!recap.startedAt || !recap.endedAt) return null
  const start = new Date(recap.startedAt)
  const end = new Date(recap.endedAt)
  const hours = (end.getTime() - start.getTime()) / 3_600_000
  const time = (d: Date) =>
    d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })
  return `${time(start)} – ${time(end)} (${hours.toFixed(1)}h)`
}

// The one card that is a paragraph rather than a stat: it gets a full-width
// row of its own, first, instead of a tile that stretches its neighbours.
const FEATURED_KIND = "match_of_the_night"

function HighlightFrame(props: {
  highlight: GameNightHighlight
  onFocusMatch: (matchId: number) => void
  featured?: boolean
  fullRowOnPhone?: boolean
  index: number
  children: React.ReactNode
}) {
  const { highlight } = props
  const clickable = highlight.matchId != null
  return (
    <Paper
      variant="outlined"
      onClick={
        clickable
          ? () => props.onFocusMatch(highlight.matchId as number)
          : undefined
      }
      title={clickable ? "Show this game below" : undefined}
      // An array, so each entry's reduced-motion block survives the others'.
      sx={[
        {
          p: props.featured ? 2 : 1.5,
          // Two across on a phone, where one per row was a screen and a half.
          flex: props.featured
            ? "1 1 100%"
            : {
                xs: props.fullRowOnPhone ? "1 1 100%" : "1 1 calc(50% - 12px)",
                sm: "1 1 220px",
              },
          minWidth: props.featured ? 0 : { xs: 0, sm: 200 },
          cursor: clickable ? "pointer" : "default",
        },
        staggerSx(props.index),
        clickable && hoverShadowSx,
        clickable && {
          "&:hover": {
            borderColor: BRAND_COLOR,
            transform: "translateY(-2px)",
          },
          [REDUCED_MOTION]: { "&:hover": { transform: "none" } },
        },
      ]}
    >
      {props.children}
    </Paper>
  )
}

function HighlightCard(props: {
  highlight: GameNightHighlight
  onFocusMatch: (matchId: number) => void
  index: number
}) {
  const { highlight } = props
  const points = highlight.points ?? []
  const hasCurve = points.length > 1
  return (
    <HighlightFrame {...props} fullRowOnPhone={hasCurve}>
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: "auto 1fr auto",
          // On a phone the detail runs under the icon, for the width.
          gridTemplateAreas: {
            xs: '"icon title curve" "detail detail detail"',
            sm: '"icon title curve" "icon detail curve"',
          },
          alignItems: { xs: "center", sm: "start" },
        }}
      >
        <Typography
          sx={{ gridArea: "icon", mr: 1, fontSize: 20, lineHeight: 1.2 }}
        >
          {HIGHLIGHT_ICONS[highlight.kind] ?? "•"}
        </Typography>
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ gridArea: "title" }}
        >
          {highlight.title}
        </Typography>
        <Typography
          variant="body2"
          sx={{ gridArea: "detail", fontWeight: 500 }}
        >
          {highlight.detail}
        </Typography>
        {hasCurve && (
          <Box
            sx={{
              gridArea: "curve",
              alignSelf: "center",
              display: "flex",
              ml: 1,
            }}
          >
            <MomentumSparkline points={points} />
          </Box>
        )}
      </Box>
    </HighlightFrame>
  )
}

function FeaturedHighlight(props: {
  highlight: GameNightHighlight
  onFocusMatch: (matchId: number) => void
  index: number
}) {
  const { highlight } = props
  return (
    <HighlightFrame {...props} featured>
      <Stack direction="row" spacing={1} sx={{ alignItems: "center", mb: 0.5 }}>
        <Typography sx={{ fontSize: 20, lineHeight: 1.2 }}>
          {HIGHLIGHT_ICONS[highlight.kind] ?? "•"}
        </Typography>
        <Typography variant="subtitle2" sx={{ flexGrow: 1 }}>
          {highlight.title}
        </Typography>
        {highlight.points && highlight.points.length > 1 && (
          <MomentumSparkline
            points={highlight.points}
            width={160}
            height={36}
          />
        )}
      </Stack>
      <Typography variant="body2" sx={{ fontWeight: 500 }}>
        {highlight.detail}
      </Typography>
      {highlight.blurb && <AiBlurb text={highlight.blurb} mt={1} />}
    </HighlightFrame>
  )
}

function Standings(props: { recap: GameNightRecap }) {
  const theme = useTheme()
  const players = props.recap.players ?? []
  if (players.length === 0) return null
  return (
    <TableContainer component={Paper} variant="outlined">
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Player</TableCell>
            <TableCell align="right">W</TableCell>
            <TableCell align="right">L</TableCell>
            <TableCell align="right">Win %</TableCell>
            <TableCell align="right">Streak</TableCell>
            <TableCell sx={{ display: { xs: "none", md: "table-cell" } }}>
              Generals dealt
            </TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {players.map((line) => {
            // Same verdict as everywhere else, including its color: `margin`
            // (distance from even) drives the tint strength so a 5-2 night
            // reads louder than a 4-3 one, and `confidence` keeps a 1-0 night
            // from shouting.
            const verdict = winRateTone(line.wins, line.losses)
            return (
              <TableRow key={line.player} hover>
                <TableCell>
                  <PlayerChip name={line.player} size="small" />
                </TableCell>
                <TableCell align="right" sx={{ color: WIN_COLOR }}>
                  {line.wins}
                </TableCell>
                <TableCell align="right" sx={{ color: LOSS_COLOR }}>
                  {line.losses}
                </TableCell>
                <TableCell
                  align="right"
                  sx={{
                    bgcolor: alpha(
                      verdict.hex,
                      verdict.margin * 0.35 * (0.4 + 0.6 * verdict.confidence),
                    ),
                    fontWeight: 500,
                  }}
                >
                  {formatPercent(verdict.rate)}
                </TableCell>
                <TableCell align="right">
                  {(line.bestStreak ?? 0) > 1 ? `${line.bestStreak}W` : "—"}
                </TableCell>
                <TableCell
                  sx={{
                    display: { xs: "none", md: "table-cell" },
                    color: theme.palette.text.secondary,
                    fontSize: 12,
                  }}
                >
                  {(line.generals ?? []).join(", ")}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function AiSummary(props: { recap: GameNightRecap }) {
  // Deliberately absent rather than empty for most nights: the recap is written
  // once by the nightly job and never backfilled, so every night before the
  // feature shipped simply has none. Render nothing at all in that case — an
  // empty "AI recap" box on every archived night would read as broken.
  if (!props.recap.aiSummary) return null
  return (
    <Paper
      variant="outlined"
      sx={{
        p: 2,
        borderColor: BRAND_COLOR,
        borderLeftWidth: 4,
      }}
    >
      <Stack direction="row" spacing={1} sx={{ alignItems: "center", mb: 1 }}>
        <AutoAwesomeIcon fontSize="small" sx={{ color: BRAND_COLOR }} />
        <Typography variant="subtitle2">The night, written up</Typography>
      </Stack>
      {renderAiText(props.recap.aiSummary)}
    </Paper>
  )
}

function GameByGame(props: {
  date: string
  // Set when a highlight card is clicked: opens this section and scrolls the
  // named game into view, so a card like "Longest game" leads somewhere.
  focusedMatchId: number | null
}) {
  const [expanded, setExpanded] = React.useState(false)
  // Which games have their full match card open, below the narrative. A Set
  // rather than one active id: opening one game to compare generals shouldn't
  // close another you already had open.
  const [openCards, setOpenCards] = React.useState<Set<number>>(new Set())
  // Set by clicking a "Game N" chip, as opposed to props.focusedMatchId which
  // comes from a highlight card up in the parent. Either one outlines the row.
  const [jumpedMatchId, setJumpedMatchId] = React.useState<number | null>(null)
  const rowRefs = React.useRef<{ [key: number]: HTMLDivElement | null }>({})
  const highlightedMatchId = props.focusedMatchId ?? jumpedMatchId

  // This component isn't remounted when the night changes (no key), so its
  // per-game state would otherwise leak across nights — a card opened on
  // Tuesday still marked "open" for whatever match happens to reuse that slot
  // on Wednesday. Only fires on an actual change, not the initial mount, so a
  // `?date=&match=` link naming a specific game isn't wiped the instant it lands.
  const previousDateRef = React.useRef(props.date)
  React.useEffect(() => {
    if (previousDateRef.current !== props.date) {
      previousDateRef.current = props.date
      setOpenCards(new Set())
      setJumpedMatchId(null)
    }
  }, [props.date])

  // Fetched only once the row is open — `enabled` is what expresses the
  // laziness the old `if (matches !== null) return` guard did by hand, and it
  // also means a night reopened later renders from cache instead of refetching.
  const query = useQuery({
    ...getMatchesByDateApiMatchesByDateDateGetOptions({
      // The generated client serializes Date params via toISOString() (UTC),
      // so the param must be UTC midnight of the backend's date key — which
      // is what new Date("YYYY-MM-DD") produces.
      path: { date: new Date(props.date) },
      query: { exclude_dev: true },
    }),
    select: inPlayOrder,
    enabled: expanded,
  })
  const matches = query.data ?? null

  React.useEffect(() => {
    const id = props.focusedMatchId
    if (id === null) return
    setExpanded(true)
    // A highlight names one specific game, so open its match card rather than
    // just scrolling to the narrative — that's the whole reason to jump here.
    setOpenCards((prev) => new Set(prev).add(id))
  }, [props.focusedMatchId])

  // Separate from the effect above: the row only exists once the fetch has
  // resolved and the accordion has rendered its children.
  React.useEffect(() => {
    if (props.focusedMatchId === null || matches === null) return
    rowRefs.current[props.focusedMatchId]?.scrollIntoView({
      behavior: "smooth",
      block: "center",
    })
  }, [props.focusedMatchId, matches])

  // Unlike the highlight-driven jump above, the section is already expanded
  // and matches already loaded whenever this can be clicked, so it can scroll
  // immediately rather than waiting on an effect.
  function jumpToMatch(id: number) {
    setJumpedMatchId(id)
    setOpenCards((prev) => new Set(prev).add(id))
    rowRefs.current[id]?.scrollIntoView({ behavior: "smooth", block: "center" })
  }

  return (
    <Accordion
      expanded={expanded}
      slotProps={{ transition: { unmountOnExit: true } }}
      onChange={(_e, isExpanded) => {
        setExpanded(isExpanded)
      }}
    >
      <AccordionSummary expandIcon={<ExpandMoreIcon />}>
        <Typography sx={{ fontWeight: 600 }}>Game by game</Typography>
      </AccordionSummary>
      <AccordionDetails>
        {queryFallback(query, "this night's games") ??
          (matches !== null && (
            <Stack spacing={1.5}>
              {matches.length > 1 && (
                <Stack
                  direction="row"
                  spacing={1}
                  useFlexGap
                  sx={{ flexWrap: "wrap" }}
                >
                  {matches.map((match, i) => (
                    <Chip
                      key={match.id}
                      label={`Game ${i + 1}`}
                      size="small"
                      clickable
                      onClick={() => jumpToMatch(match.id)}
                      color={
                        match.id === highlightedMatchId ? "primary" : "default"
                      }
                      variant={
                        match.id === highlightedMatchId ? "filled" : "outlined"
                      }
                    />
                  ))}
                </Stack>
              )}
              {matches.map((match, index) => {
                const cardOpen = openCards.has(match.id)
                return (
                  <Box
                    key={match.id}
                    ref={(el: HTMLDivElement | null) => {
                      rowRefs.current[match.id] = el
                    }}
                    sx={{
                      ...staggerSx(index),
                      ...(match.id === highlightedMatchId
                        ? {
                            outline: `2px solid ${BRAND_COLOR}`,
                            borderRadius: 1,
                          }
                        : {}),
                    }}
                  >
                    <MatchNarrative matchId={match.id} />
                    <Button
                      fullWidth
                      size="small"
                      onClick={() =>
                        setOpenCards((prev) => {
                          const next = new Set(prev)
                          if (next.has(match.id)) {
                            next.delete(match.id)
                          } else {
                            next.add(match.id)
                          }
                          return next
                        })
                      }
                      endIcon={
                        <ExpandMoreIcon
                          sx={{
                            transform: cardOpen ? "rotate(180deg)" : "none",
                            transition: "transform 0.2s",
                          }}
                        />
                      }
                      sx={{ mt: 0.5, color: "text.secondary" }}
                    >
                      {cardOpen ? "Hide match card" : "Show match card"}
                    </Button>
                    <Collapse in={cardOpen} unmountOnExit>
                      <MatchCard match={match} idx={0} />
                    </Collapse>
                  </Box>
                )
              })}
            </Stack>
          ))}
      </AccordionDetails>
    </Accordion>
  )
}

function waitTime(ms: number): string {
  const s = Math.round(ms / 1000)
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`
}

function FlagCount(props: { count: number; children: React.ReactNode }) {
  if (props.count === 0) return null
  return (
    <Box component="span" sx={{ display: "inline-flex", alignItems: "center" }}>
      {props.children}
      {props.count > 1 && (
        <Typography component="span" variant="caption" sx={{ ml: 0.25 }}>
          ×{props.count}
        </Typography>
      )}
    </Box>
  )
}

const WIDE_ONLY = { display: { xs: "none", sm: "table-cell" } }

function NetstatsTable(props: { netstats: NightNetstats }) {
  return (
    <TableContainer component={Paper} variant="outlined">
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Player</TableCell>
            <TableCell align="right" sx={WIDE_ONLY}>
              Games
            </TableCell>
            <TableCell align="right" sx={WIDE_ONLY}>
              Freezes
            </TableCell>
            <TableCell align="right">Frozen</TableCell>
            <TableCell align="right">Stutter</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {props.netstats.players.map((p) => (
            <TableRow key={p.name} hover>
              <TableCell>
                <Stack
                  direction="row"
                  spacing={1}
                  sx={{ alignItems: "center" }}
                >
                  <PlayerChip name={p.name} size="small" />
                  <FlagCount count={p.connectionFlags}>
                    <SignalWifiBadIcon
                      role="img"
                      aria-label="Poor connection"
                      fontSize="small"
                      sx={{ color: "warning.main" }}
                    />
                  </FlagCount>
                  <FlagCount count={p.potatoFlags}>
                    <Box
                      component="span"
                      role="img"
                      aria-label="PC couldn't keep up"
                    >
                      🥔
                    </Box>
                  </FlagCount>
                </Stack>
              </TableCell>
              <TableCell align="right" sx={WIDE_ONLY}>
                {p.games}
              </TableCell>
              <TableCell align="right" sx={WIDE_ONLY}>
                {p.freezes}
              </TableCell>
              <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                {waitTime(p.freezeMs)}
              </TableCell>
              <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                {waitTime(p.stallMs)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

// Collapsed by default: a diagnostics panel, not a highlight. Only recent
// games have client logs, so nights without any render nothing at all.
function NightLag(props: { date: string }) {
  const query = useQuery(
    getGameNightNetstatsApiGameNightNetstatsNightGetOptions({
      path: { night: new Date(props.date) },
    }),
  )
  const netstats = query.data
  if (!netstats || netstats.loggedMatches === 0) return null
  const coverage =
    netstats.loggedMatches === netstats.matchCount
      ? `all ${netstats.matchCount} games`
      : `${netstats.loggedMatches} of ${netstats.matchCount} games`
  return (
    <Accordion slotProps={{ transition: { unmountOnExit: true } }}>
      <AccordionSummary expandIcon={<ExpandMoreIcon />}>
        <Stack
          direction="row"
          spacing={1}
          useFlexGap
          sx={{ alignItems: "baseline", flexWrap: "wrap" }}
        >
          <Typography sx={{ fontWeight: 600 }}>Lag &amp; stutter</Typography>
          <Typography variant="body2" color="text.secondary">
            {waitTime(netstats.freezeMs + netstats.stallMs)} waiting over{" "}
            {Math.round(netstats.loggedMinutes)} min played
          </Typography>
        </Stack>
      </AccordionSummary>
      <AccordionDetails>
        <Stack spacing={1}>
          <Typography variant="caption" color="text.secondary">
            From the players' client logs, covering {coverage}. Times are how
            long everyone else waited on that player. A freeze is a stop of half
            a second or more, usually a connection. Stutter is constant short
            waits on a PC that can't keep up. An icon marks each game where one
            player clearly caused most of it.
          </Typography>
          <NetstatsTable netstats={netstats} />
        </Stack>
      </AccordionDetails>
    </Accordion>
  )
}

export default function GameNight() {
  // In the URL, like `date` below — so "Match of the night" is a link that
  // lands directly on that game, expanded, not just "the right evening".
  const [focusedMatchId, setFocusedMatchId] = useUrlId("match")
  // The night lives in the URL — dropping a link to one evening in chat is
  // this page's whole point, so it can't be component state. `replace` because
  // the initial redirect to "latest night" isn't a step to go Back to.
  const [dateParam, setSelected] = useUrlParam("date", { replace: true })
  // A malformed `?date=` reads as absent, so the page lands on the latest night
  // instead of handing `new Date("garbage")` to the client's toISOString().
  const selected =
    dateParam !== null && DATE_KEY.test(dateParam) ? dateParam : null
  const [calendarOpen, setCalendarOpen] = React.useState(false)

  // Already newest-first from the API. Same payload the night list comes from —
  // the counts feed the calendar too.
  // The recap never includes dev builds, even for admins, so neither do the nights.
  const datesQuery = useQuery(
    getDatesApiDatesGetOptions({ query: { exclude_dev: true } }),
  )
  const dateCounts = datesQuery.data ?? NO_DATES

  const nights = React.useMemo(() => Object.keys(dateCounts), [dateCounts])

  // Land on the most recent night when the URL didn't name one, and write it
  // into the URL so the page shares as *that* night rather than "whatever was
  // latest when you opened it". Idempotent: once `selected` is set the guard
  // stops it, so this can depend honestly on everything it reads.
  React.useEffect(() => {
    if (selected === null && nights.length > 0) setSelected(nights[0])
  }, [selected, nights, setSelected])

  const recapQuery = useQuery({
    ...getGameNightRecapApiGameNightNightGetOptions({
      path: { night: new Date(selected as string) },
    }),
    enabled: selected !== null,
  })

  const recap = recapQuery.data ?? null

  // A failed or slow MVP answer just leaves it out; the recap stands alone.
  const mvpQuery = useQuery({
    ...getGameNightMvpApiGameNightMvpNightGetOptions({
      path: { night: new Date(selected as string) },
    }),
    enabled: selected !== null,
  })
  const mvp: GameNightMvp | null = mvpQuery.data ?? null

  const awardsQuery = useQuery({
    ...getGameNightAwardsApiGameNightAwardsNightGetOptions({
      path: { night: new Date(selected as string) },
    }),
    enabled: selected !== null,
  })
  const awards: GameNightAwards | null = awardsQuery.data ?? null

  // A different night means the previously focused match is not on this page
  // — but only once the night actually changes, not on the initial mount,
  // since a `?date=&match=` link naming a specific game must survive landing.
  const previousNightRef = React.useRef(selected)
  React.useEffect(() => {
    if (previousNightRef.current !== selected) {
      previousNightRef.current = selected
      setFocusedMatchId(null)
    }
  }, [selected, setFocusedMatchId])

  const index = selected ? nights.indexOf(selected) : -1
  // nights is newest-first, so the *later* night is at a lower index.
  const goNewer = index > 0 ? () => setSelected(nights[index - 1]) : undefined
  const goOlder =
    index >= 0 && index < nights.length - 1
      ? () => setSelected(nights[index + 1])
      : undefined

  const picker = (
    <Stack
      direction="row"
      spacing={1}
      useFlexGap
      sx={{
        alignItems: "center",
        flexWrap: "wrap",
        width: { xs: "100%", sm: "auto" },
      }}
    >
      {/* Arrows and menu never split across lines; only "All nights" wraps. */}
      <Stack
        direction="row"
        spacing={1}
        sx={{
          alignItems: "center",
          minWidth: 0,
          flex: { xs: "1 1 100%", sm: "0 0 auto" },
        }}
      >
        <IconButton
          size="small"
          aria-label="Older night"
          disabled={!goOlder}
          onClick={goOlder}
        >
          <ArrowBackIosNewIcon fontSize="inherit" />
        </IconButton>
        <Select
          size="small"
          value={selected ?? ""}
          onChange={(e) => setSelected(e.target.value)}
          sx={{ minWidth: { xs: 0, sm: 220 }, flex: { xs: 1, sm: "0 0 auto" } }}
        >
          {nights.map((night) => (
            <MenuItem key={night} value={night}>
              {longDate(night)}
            </MenuItem>
          ))}
        </Select>
        <IconButton
          size="small"
          aria-label="Newer night"
          disabled={!goNewer}
          onClick={goNewer}
        >
          <ArrowForwardIosIcon fontSize="inherit" />
        </IconButton>
      </Stack>
      <Button
        size="small"
        startIcon={<CalendarMonthIcon />}
        onClick={() => setCalendarOpen((open) => !open)}
      >
        {calendarOpen ? "Hide calendar" : "All nights"}
      </Button>
    </Stack>
  )

  // The heatmap is the richer form of the picker above — scanning years of play
  // for a busy evening beats scrolling a dropdown of every night we've had.
  const calendar = (
    <Collapse in={calendarOpen} unmountOnExit>
      <Paper variant="outlined" sx={{ p: 2, mb: 1 }}>
        <MatchActivityCalendar
          dateCounts={dateCounts}
          selected={selected}
          onSelect={(date) => {
            setSelected(date)
            setCalendarOpen(false)
          }}
        />
      </Paper>
    </Collapse>
  )

  const span = recap === null ? null : clockSpan(recap)
  return (
    <Page
      surface={false}
      title="Game Night"
      tabTitle={selected ? `Game Night ${selected}` : undefined}
      description="How one evening went. The standings, the highlights, and every game retold."
      actions={picker}
    >
      <Stack spacing={2}>
        {calendar}
        {datesQuery.isError ? (
          queryFallback(datesQuery, "the list of game nights")
        ) : datesQuery.isSuccess && nights.length === 0 ? (
          <Typography color="text.secondary">No games played yet.</Typography>
        ) : recapQuery.isError ? (
          queryFallback(recapQuery, "this night's recap")
        ) : recap === null ? (
          <Loading />
        ) : recap.matchCount === 0 ? (
          <Typography color="text.secondary">
            Nothing was played that night.
          </Typography>
        ) : (
          <>
            <Stack
              direction="row"
              spacing={1}
              useFlexGap
              sx={{ flexWrap: "wrap", alignItems: "center" }}
            >
              <Chip
                label={`${recap.matchCount} ${
                  recap.matchCount === 1 ? "game" : "games"
                }`}
                color="primary"
                size="small"
              />
              {Object.entries(recap.formats ?? {}).map(([format, count]) => (
                <Chip
                  key={format}
                  label={`${count}× ${format}`}
                  size="small"
                  variant="outlined"
                />
              ))}
              {span && (
                <Typography variant="body2" color="text.secondary">
                  {span}
                </Typography>
              )}
              {recap.medianMinutes != null && (
                <Typography variant="body2" color="text.secondary">
                  median {recap.medianMinutes.toFixed(1)} min
                </Typography>
              )}
            </Stack>

            {mvp && <MvpBanner mvp={mvp} onFocusMatch={setFocusedMatchId} />}

            <AiSummary recap={recap} />

            {(recap.highlights ?? []).length > 0 && (
              <Stack
                direction="row"
                spacing={1.5}
                useFlexGap
                sx={{ flexWrap: "wrap" }}
              >
                {[...(recap.highlights ?? [])]
                  .sort(
                    (a, b) =>
                      Number(b.kind === FEATURED_KIND) -
                      Number(a.kind === FEATURED_KIND),
                  )
                  .map((highlight, index) => {
                    const Card =
                      highlight.kind === FEATURED_KIND
                        ? FeaturedHighlight
                        : HighlightCard
                    return (
                      <Card
                        key={`${highlight.kind}-${highlight.title}`}
                        highlight={highlight}
                        index={index}
                        onFocusMatch={setFocusedMatchId}
                      />
                    )
                  })}
              </Stack>
            )}

            {awards && (
              <>
                <Divider />
                <NightAwards awards={awards} onFocusMatch={setFocusedMatchId} />
              </>
            )}

            <Divider />
            <Typography variant="h6">Standings</Typography>
            {recap.countedMatches < recap.matchCount && (
              <Typography variant="caption" color="text.secondary">
                Records cover the {recap.countedMatches} decided competitive{" "}
                {recap.countedMatches === 1 ? "game" : "games"}; the other{" "}
                {recap.matchCount - recap.countedMatches}{" "}
                {recap.matchCount - recap.countedMatches === 1 ? "was" : "were"}{" "}
                unfinished, a comp-stomp, or a free-for-all.
              </Typography>
            )}
            <Standings recap={recap} />

            <Typography variant="h6">Maps played</Typography>
            <Stack
              direction="row"
              spacing={1}
              useFlexGap
              sx={{ flexWrap: "wrap" }}
            >
              {Object.entries(recap.maps ?? {}).map(([name, count]) => (
                <Chip
                  key={name}
                  label={count > 1 ? `${name} ×${count}` : name}
                  size="small"
                  variant="outlined"
                />
              ))}
            </Stack>

            <NightLag date={recap.date.toISOString().slice(0, 10)} />

            <GameByGame
              date={recap.date.toISOString().slice(0, 10)}
              focusedMatchId={focusedMatchId}
            />
          </>
        )}
      </Stack>
    </Page>
  )
}
