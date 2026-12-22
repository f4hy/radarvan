import ArrowDownwardIcon from "@mui/icons-material/ArrowDownward"
import DownloadIcon from "@mui/icons-material/Download"
import EmojiEventsIcon from "@mui/icons-material/EmojiEvents"
import ErrorIcon from "@mui/icons-material/Error"
import ExpandMoreIcon from "@mui/icons-material/ExpandMore"
import LinkIcon from "@mui/icons-material/Link"
import QuestionMarkIcon from "@mui/icons-material/QuestionMark"
import SignalWifiBadIcon from "@mui/icons-material/SignalWifiBad"
import SmartToyIcon from "@mui/icons-material/SmartToy"
import VisibilityIcon from "@mui/icons-material/Visibility"
import { Tooltip } from "@mui/material"
import { useQuery } from "@tanstack/react-query"
import Accordion from "@mui/material/Accordion"
import AccordionDetails from "@mui/material/AccordionDetails"
import AccordionSummary from "@mui/material/AccordionSummary"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Card from "@mui/material/Card"
import Chip from "@mui/material/Chip"
import Collapse from "@mui/material/Collapse"
import Divider from "@mui/material/Divider"
import IconButton from "@mui/material/IconButton"
import Link from "@mui/material/Link"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import * as React from "react"
import { Link as RouterLink } from "react-router"
import { getLagFlagsByDateApiLagFlagsByDateDateGetOptions } from "../api/@tanstack/react-query.gen"
import { getMatchReplayUrlApiReplayUrlMatchIdGet } from "../api/sdk.gen"
import type { MatchInfo, MatchLagFlags, Player } from "../api/types.gen"
import { useColorMode } from "../lib/ColorModeContext"
import { toGeneralName } from "../lib/general_utils"
import { mapStatsHref, matchHref } from "../lib/links"
import { mapDisplayName, mapFullName } from "../lib/mapName"
import type { SxProps, Theme } from "@mui/material/styles"
import { hoverShadowSx } from "../lib/motion"
import {
  formatPercent,
  getColorHex,
  isCompetitor,
  isObserver,
  playerPalette,
} from "../lib/utils"
import DisplayGeneral from "./Generals"
import { MatchRowLoading } from "./Loading"
import GameMap, { type PlayerPosition } from "./Map"
import { PlayerDot } from "./PlayerChip"

// ShowMatchDetails drags in recharts, and this is the landing page — most
// visits never expand a match, so it is split out and only fetched on demand.
const ShowMatchDetails = React.lazy(
  () => import("../features/games/ShowMatchDetails"),
)

function LazyMatchDetails(props: { id: number }) {
  return (
    <React.Suspense fallback={<MatchRowLoading />}>
      <ShowMatchDetails id={props.id} />
    </React.Suspense>
  )
}

export function normalizePlayerName(name: string): string {
  if (name === "TacticalAI" || name === "Tactical AI") return "T AI"
  const armyMatch = name.match(/^(.+?)\s?Army$/)
  if (armyMatch) return `${armyMatch[1]}A`
  return name
}

// One request per night, shared by every card from it. Only recent matches have
// netstats, and a failure just means no flags, so errors are not surfaced.
function useLagFlags(match: MatchInfo): MatchLagFlags | undefined {
  const { data } = useQuery({
    ...getLagFlagsByDateApiLagFlagsByDateDateGetOptions({
      path: { date: match.date },
    }),
    select: (byId) => byId[String(match.id)],
  })
  return data
}

const secs = (ms: number) => Math.round(ms / 1000)

function LagMarks(props: { flags?: MatchLagFlags; player: Player }) {
  const { potato, connection } = props.flags ?? {}
  return (
    <>
      {potato?.name === props.player.name && (
        <Tooltip
          title={`Constant stutter: the others waited on this PC ${potato.count.toLocaleString()} times, ${secs(potato.waitMs)}s in all (${formatPercent(potato.share)} of the stutter)`}
        >
          <Box
            component="span"
            role="img"
            aria-label="PC couldn't keep up"
            sx={{ fontSize: "1.1rem", lineHeight: 1, cursor: "default" }}
          >
            🥔
          </Box>
        </Tooltip>
      )}
      {connection?.name === props.player.name && (
        <Tooltip
          title={`Poor connection: froze the game ${connection.count}× for ${secs(connection.waitMs)}s (${formatPercent(connection.share)} of the freezes)`}
        >
          <SignalWifiBadIcon
            role="img"
            aria-label="Poor connection"
            fontSize="small"
            sx={{ color: "warning.main" }}
          />
        </Tooltip>
      )}
    </>
  )
}

function buildPlayerPositions(
  players: Player[],
): Record<number, PlayerPosition> {
  return Object.fromEntries(
    players
      // Observers carry a starting position too, and since these are keyed by
      // it a spectator can otherwise overwrite the real player standing there.
      .filter(
        (p): p is Player & { starting_position: number } =>
          isCompetitor(p) && p.starting_position != null,
      )
      .map((p) => [
        p.starting_position,
        {
          name: normalizePlayerName(p.name),
          color: p.color,
          general: toGeneralName(p.general),
        },
      ]),
  )
}

// Win/loss is carried by a single colored status band at the top of an
// otherwise-neutral card, so names stay readable and the page isn't wall-to-wall
// saturated panels. Solid enough for white band text.
const WON_BAND = "#2f8f57"
const LOST_BAND = "#c2544f"
const NEUTRAL_BAND = "#7a828f"

function StatusBand(props: {
  color: string
  icon: React.ReactNode
  label: string
  center?: boolean
}) {
  return (
    <Box
      sx={{
        bgcolor: props.color,
        color: "common.white",
        px: 1.5,
        py: 0.5,
        display: "flex",
        alignItems: "center",
        justifyContent: props.center ? "center" : "flex-start",
        gap: 0.75,
        "& .MuiSvgIcon-root": { fontSize: "1.1rem" },
      }}
    >
      {props.icon}
      <Typography variant="subtitle2" sx={{ fontWeight: 700 }} noWrap>
        {props.label}
      </Typography>
    </Box>
  )
}

function TeamCard(props: {
  players: Player[]
  won: boolean
  stacked: boolean
  flags?: MatchLagFlags
}) {
  const { mode } = useColorMode()
  const first = props.players[0]
  const team = first?.team
  let label = `${props.won ? "Won" : "Lost"} · Team ${team}`
  let icon = props.won ? <EmojiEventsIcon /> : <ErrorIcon />
  let bandColor = props.won ? WON_BAND : LOST_BAND
  // Observer-ness comes from `role`, not `team` - see utils.isObserver.
  const observers = first != null && isObserver(first)
  if (observers) {
    label = "Observers"
    icon = <VisibilityIcon />
    bandColor = NEUTRAL_BAND
  } else if (team === 0) {
    label = "Unknown Team"
    icon = <QuestionMarkIcon />
    bandColor = NEUTRAL_BAND
  }
  return (
    // Observers get a narrower column: they didn't play, so they shouldn't
    // take as much of the row as a team does. Teams grow to the map's height
    // and share it out between their rows rather than leaving a blank tail.
    <Card
      sx={{
        width: { xs: "100%", sm: "calc(50% - 4px)", md: "auto" },
        flex: {
          md: observers ? (props.stacked ? "none" : "0 1 180px") : 1,
        },
        minWidth: 0,
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
      }}
    >
      <StatusBand color={bandColor} icon={icon} label={label} />
      <Stack divider={<Divider />} sx={{ flexGrow: 1 }}>
        {props.players.map((p) => (
          <Box
            // Color is unique per player in a match; names aren't (twin CPUs).
            key={`${p.name}-${p.color}`}
            sx={{
              flexGrow: 1,
              display: "flex",
              alignItems: "center",
              gap: 1.5,
              px: 1.5,
              // The general's name badge rides above the avatar; this keeps it
              // clear of the divider over the row.
              pt: 1.5,
              pb: 1,
            }}
          >
            <DisplayGeneral general={p.general} />
            <PlayerDot color={getColorHex(p.color)} size={10} />
            <Typography
              variant="h6"
              noWrap
              sx={{
                fontWeight: 700,
                color: playerPalette(getColorHex(p.color), mode).ink,
              }}
            >
              {normalizePlayerName(p.name)}
            </Typography>
            <LagMarks flags={props.flags} player={p} />
          </Box>
        ))}
      </Stack>
    </Card>
  )
}

function FfaPlayerCard(props: { player: Player; flags?: MatchLagFlags }) {
  const { mode } = useColorMode()
  const { player } = props
  return (
    <Card
      sx={{
        minWidth: 0,
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
      }}
    >
      <StatusBand
        color={player.won ? WON_BAND : NEUTRAL_BAND}
        icon={player.won ? <EmojiEventsIcon /> : <ErrorIcon />}
        label={player.won ? "Winner" : "Lost"}
        center
      />
      <Stack
        spacing={1}
        sx={{
          flexGrow: 1,
          alignItems: "center",
          justifyContent: "center",
          pt: 2,
          pb: 1.5,
          px: 1,
        }}
      >
        <DisplayGeneral general={player.general} />
        <Stack direction="row" spacing={0.75} sx={{ alignItems: "center" }}>
          <PlayerDot color={getColorHex(player.color)} size={10} />
          <Typography
            variant="subtitle1"
            noWrap
            sx={{
              fontWeight: 700,
              color: playerPalette(getColorHex(player.color), mode).ink,
            }}
          >
            {normalizePlayerName(player.name)}
          </Typography>
          <LagMarks flags={props.flags} player={player} />
        </Stack>
      </Stack>
    </Card>
  )
}

// Shared frame for one match so consecutive matches in a day read as distinct
// panels: a white surface lifted off the grey page with a hairline border + soft
// shadow, padded so the inner team cards sit inside a clear boundary.
const MATCH_CARD_BASE = {
  width: "99%",
  maxWidth: 1600,
  borderRadius: 2,
  bgcolor: "background.paper",
  p: { xs: 1, sm: 1.5 },
  mb: 2.5,
  boxShadow: 1,
} as const
const MATCH_CARD_SX: SxProps<Theme> = [MATCH_CARD_BASE, hoverShadowSx]
const INCOMPLETE_CARD_SX: SxProps<Theme> = [
  MATCH_CARD_BASE,
  hoverShadowSx,
  { bgcolor: "action.disabledBackground", borderColor: "error.main" },
]

// Compact, scannable match header shared by the FFA and team cards: the key
// facts (format, map, length) read on one line; date/version/id are demoted to a
// muted caption, with a small secondary action (download) at the top-right. The
// winner is intentionally omitted — each team card carries a "Won/Lost" band.
function MatchHeader(props: {
  match: MatchInfo
  formatLabel: string
  action?: React.ReactNode
}) {
  const { match } = props
  const mapName = mapDisplayName(match.map)
  const date = match.timestamp.toLocaleString("en-US", {
    timeZoneName: "short",
  })
  return (
    <Stack
      direction="row"
      spacing={1}
      sx={{
        justifyContent: "space-between",
        alignItems: "flex-start",
        width: "100%",
      }}
    >
      <Stack
        direction="row"
        spacing={1}
        sx={{
          alignItems: "center",
          flexWrap: "wrap",
          minWidth: 0,
        }}
      >
        <Chip label={props.formatLabel} size="small" variant="outlined" />
        <Link
          component={RouterLink}
          to={mapStatsHref(mapFullName(match.map))}
          title={mapFullName(match.map)}
          variant="body2"
          color="inherit"
          underline="hover"
          sx={{ fontWeight: 600 }}
        >
          {mapName}
        </Link>
        {match.has_ai && (
          <Tooltip title="AI player present — ratings for this game are only minorly impacted">
            <SmartToyIcon fontSize="small" sx={{ color: "text.secondary" }} />
          </Tooltip>
        )}
        <Typography
          variant="caption"
          sx={{
            color: "text.secondary",
          }}
        >
          {match.duration_minutes.toFixed(1)} min · {date} · v
          {match.game_version} ·{" "}
          <Link component={RouterLink} to={matchHref(match.id)} color="inherit">
            ID {match.id}
          </Link>
        </Typography>
      </Stack>
      {props.action}
    </Stack>
  )
}

// Top-aligned so a team taller than the map doesn't stretch the frame.
function MapFrame(props: { children: React.ReactNode }) {
  return (
    <Box
      sx={{
        flexShrink: 0,
        alignSelf: "flex-start",
        width: { xs: "100%", md: "auto" },
        borderRadius: 1,
        overflow: "hidden",
      }}
    >
      {props.children}
    </Box>
  )
}

type CopyState = "idle" | "copied" | "failed"

const COPY_TOOLTIP: Record<CopyState, string> = {
  idle: "Copy link to this match",
  copied: "Link copied",
  failed: "Couldn't copy — use the ID link instead",
}

function CopyMatchLinkButton(props: { matchId: number }) {
  const [open, setOpen] = React.useState(false)
  const [state, setState] = React.useState<CopyState>("idle")
  // Controlled and self-closing, so the confirmation shows after a tap on a
  // phone too, where there is no hover to open or close it.
  React.useEffect(() => {
    if (state === "idle") return
    const t = setTimeout(() => {
      setOpen(false)
      setState("idle")
    }, 2000)
    return () => clearTimeout(t)
  }, [state])
  const copy = () => {
    const url = `${window.location.origin}${matchHref(props.matchId)}`
    // `navigator.clipboard` is undefined outside a secure context.
    Promise.resolve()
      .then(() => navigator.clipboard.writeText(url))
      .then(
        () => setState("copied"),
        () => setState("failed"),
      )
      .finally(() => setOpen(true))
  }
  return (
    <Tooltip
      title={COPY_TOOLTIP[state]}
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
    >
      <IconButton
        size="small"
        aria-label="Copy link to this match"
        onClick={copy}
      >
        <LinkIcon fontSize="small" />
      </IconButton>
    </Tooltip>
  )
}

// Small, secondary actions that live in the header rather than as full-width
// buttons below the match.
function MatchActions(props: { matchId: number }) {
  return (
    <Stack direction="row" sx={{ flexShrink: 0 }}>
      <CopyMatchLinkButton matchId={props.matchId} />
      <Tooltip title="Download replay">
        <IconButton
          size="small"
          aria-label="Download replay"
          onClick={() => downloadReplay(props.matchId)}
        >
          <DownloadIcon fontSize="small" />
        </IconButton>
      </Tooltip>
    </Stack>
  )
}

// An accordion-style expander for the heavy match details: full-width row with a
// rotating chevron. The caller renders the details inside a <Collapse> with
// unmountOnExit so they aren't fetched until the row is first opened.
function DetailsExpander(props: { open: boolean; onToggle: () => void }) {
  return (
    <Button
      fullWidth
      onClick={props.onToggle}
      endIcon={
        <ExpandMoreIcon
          sx={{
            transform: props.open ? "rotate(180deg)" : "none",
            transition: "transform 0.2s",
          }}
        />
      }
      sx={{
        mt: 1,
        py: 0.75,
        justifyContent: "space-between",
        color: "text.secondary",
        borderTop: 1,
        borderColor: "divider",
        borderRadius: 0,
        "&:hover": { bgcolor: "action.hover" },
      }}
    >
      {props.open ? "Hide match details" : "Show match details"}
    </Button>
  )
}

function FfaMatchDisplay(props: {
  match: MatchInfo
  defaultDetailsOpen: boolean
  flags?: MatchLagFlags
}) {
  const { match } = props
  const [details, setDetails] = React.useState(props.defaultDetailsOpen)
  const playerPositions = React.useMemo(
    () => buildPlayerPositions(match.players),
    [match.players],
  )
  return (
    <Paper variant="outlined" sx={MATCH_CARD_SX}>
      <MatchHeader
        match={match}
        formatLabel="FFA"
        action={<MatchActions matchId={match.id} />}
      />
      <Stack
        direction="row"
        sx={{
          flexWrap: { xs: "wrap", md: "nowrap" },
          alignItems: { xs: "flex-start", md: "stretch" },
          gap: 1,
          mt: 1,
        }}
      >
        {/* Two rows beside the map, so the cards share its height and a
            six-player game doesn't push the map onto a line of its own. */}
        <Box
          sx={{
            flex: 1,
            minWidth: 0,
            width: { xs: "100%", md: "auto" },
            display: "grid",
            gridTemplateColumns: {
              xs: "repeat(auto-fit, minmax(130px, 1fr))",
              md: `repeat(${Math.ceil(match.players.length / 2)}, minmax(0, 1fr))`,
            },
            gridAutoRows: { md: "1fr" },
            gap: 1,
          }}
        >
          {match.players.map((p) => (
            // Color is unique per player in a match; names aren't (twin CPUs).
            <FfaPlayerCard
              key={`${p.name}-${p.color}`}
              player={p}
              flags={props.flags}
            />
          ))}
        </Box>
        <MapFrame>
          <GameMap mapname={match.map} playerPositions={playerPositions} />
        </MapFrame>
      </Stack>
      <DetailsExpander open={details} onToggle={() => setDetails((v) => !v)} />
      <Collapse in={details} unmountOnExit>
        <LazyMatchDetails id={match.id} />
      </Collapse>
    </Paper>
  )
}

function downloadURI(uri: string, name: string) {
  const link = document.createElement("a")
  link.download = name
  link.href = uri
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
}

function downloadReplay(matchId: number) {
  getMatchReplayUrlApiReplayUrlMatchIdGet({ path: { match_id: matchId } })
    .then(({ data: result }) => {
      if (!result.url) return
      // The name is also signed into the presigned URL's Content-Disposition -
      // `download` alone is ignored on a cross-origin (S3) href.
      downloadURI(result.url, result.filename)
    })
    .catch(console.error)
}

export const MatchCard = React.memo(function MatchCard(props: {
  match: MatchInfo
  idx: number
  /** For a page showing just this match; lists keep details collapsed. */
  defaultDetailsOpen?: boolean
}) {
  const defaultDetailsOpen = props.defaultDetailsOpen ?? false
  const [details, setDetails] = React.useState(defaultDetailsOpen)
  const playerPositions = React.useMemo(
    () => buildPlayerPositions(props.match.players),
    [props.match.players],
  )
  const flags = useLagFlags(props.match)

  if (props.match.composition?.isFfa && !props.match.incomplete) {
    return (
      <FfaMatchDisplay
        match={props.match}
        defaultDetailsOpen={defaultDetailsOpen}
        flags={flags}
      />
    )
  }

  const header = (
    <MatchHeader
      match={props.match}
      formatLabel={props.match.composition?.category ?? "?"}
    />
  )

  // Group observers together regardless of the team they happen to carry:
  // historically they sit on team 0 and only re-parsed matches have -1, so
  // grouping on `team` alone splits them across cards (and labels the team-0
  // ones "Unknown Team").
  const teams = Object.groupBy(props.match.players, (p) =>
    isObserver(p) ? "observers" : p.team,
  )
  // Beside a 300px map, a row of one-name cards is mostly empty box; stacked,
  // small teams fill the map's height instead. Bigger teams would overrun it.
  const stackTeams =
    Math.max(
      0,
      ...Object.entries(teams)
        .filter(([group]) => group !== "observers")
        .map(([, team]) => team.length),
    ) <= 2

  const incomplete = (props.match.incomplete ?? "").length !== 0
  const paperSx = incomplete ? INCOMPLETE_CARD_SX : MATCH_CARD_SX
  const matchDisplay = (
    <Paper sx={paperSx} variant="outlined">
      <MatchHeader
        match={props.match}
        formatLabel={props.match.composition?.category ?? "?"}
        action={<MatchActions matchId={props.match.id} />}
      />
      {props.match?.notes?.length ? (
        <Typography
          sx={{
            color: "warning.main",
            fontWeight: "bold",
            mt: 0.5,
          }}
        >
          {props.match.notes}
        </Typography>
      ) : null}
      {incomplete ? (
        <Typography
          sx={{
            color: "error.main",
            fontWeight: "bold",
            mt: 0.5,
          }}
        >
          {props.match.incomplete}
        </Typography>
      ) : null}
      <Stack
        direction="row"
        sx={{
          justifyContent: "flex-start",
          flexWrap: { xs: "wrap", md: "nowrap" },
          alignItems: { xs: "flex-start", md: "stretch" },
          gap: 1,
          mt: 1,
        }}
      >
        <Box
          sx={{
            flex: 1,
            minWidth: 0,
            display: "flex",
            flexDirection: { xs: "row", md: stackTeams ? "column" : "row" },
            flexWrap: { xs: "wrap", md: "nowrap" },
            gap: 1,
          }}
        >
          {/* Keyed on the group, not team[0].team: historical observers sit on
              team 0 beside any unknown-team players, which would collide. */}
          {Object.entries(teams).map(([group, team]) => (
            <TeamCard
              key={group}
              players={team}
              won={team[0].team === props.match.winning_team}
              stacked={stackTeams}
              flags={flags}
            />
          ))}
        </Box>
        <MapFrame>
          <GameMap
            mapname={props.match.map}
            playerPositions={playerPositions}
          />
        </MapFrame>
      </Stack>
      <DetailsExpander open={details} onToggle={() => setDetails((v) => !v)} />
      <Collapse in={details} unmountOnExit>
        <LazyMatchDetails id={props.match.id} />
      </Collapse>
    </Paper>
  )

  if (props.match.incomplete) {
    return (
      <Accordion defaultExpanded={defaultDetailsOpen}>
        <AccordionSummary
          expandIcon={<ArrowDownwardIcon />}
          sx={{ bgcolor: "action.hover" }}
        >
          <Typography
            sx={{
              color: "error.main",
            }}
          >
            Mismatch:{" "}
          </Typography>
          {header}
        </AccordionSummary>
        <AccordionDetails>{matchDisplay}</AccordionDetails>
      </Accordion>
    )
  }
  return matchDisplay
})
