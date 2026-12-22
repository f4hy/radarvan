import BlockIcon from "@mui/icons-material/Block"
import CasinoIcon from "@mui/icons-material/Casino"
import EmojiEventsIcon from "@mui/icons-material/EmojiEvents"
import ThumbUpIcon from "@mui/icons-material/ThumbUp"
import Alert from "@mui/material/Alert"
import Autocomplete from "@mui/material/Autocomplete"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Link from "@mui/material/Link"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import { alpha } from "@mui/material/styles"
import TextField from "@mui/material/TextField"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import { Link as RouterLink } from "react-router"
import { getVotePageApiMapVotePlayerCountGetOptions } from "../../api/@tanstack/react-query.gen"
import type { MapVoteOption, PlayerEnum } from "../../api/types.gen"
import { MapThumbnail } from "../../components/Map"
import { mapKey, mapLabeler } from "../../lib/mapName"
import { prefersReducedMotion } from "../../lib/motion"
import { useErrorSnackbar } from "../../lib/useErrorSnackbar"
import {
  type ChooseMapCandidate,
  type ChooseMapResult,
  chooseMap,
  votingPlayersQuery,
} from "../maps/voting"
import Section from "./Section"

type Phase = "idle" | "reveal" | "spin" | "done"

// Both animations last a fixed time however many maps there are.
const REVEAL_TOTAL_MS = 1000
const REVEAL_TO_SPIN_MS = 600
const SPIN_DURATION_MS = 2000
const SPIN_LOOPS = 4 // full passes through the maps before landing
const EASE_POWER = 3 // the reveal speeds up, the spin slows down

/** Share of the reveal elapsed at item `i`; concave, so the gaps shrink. */
function revealProgress(i: number, count: number): number {
  return 1 - (1 - i / count) ** EASE_POWER
}

function CandidateRow(props: {
  candidate: ChooseMapCandidate
  label: string
  highlighted: boolean
  winner: boolean
}) {
  const { candidate, highlighted, winner } = props
  return (
    <Paper
      variant="outlined"
      sx={{
        px: 1,
        py: 0.5,
        display: "flex",
        alignItems: "center",
        gap: 0.75,
        opacity: candidate.eligible ? 1 : 0.5,
        borderColor: winner
          ? "warning.main"
          : highlighted
            ? "primary.main"
            : undefined,
        // A tint rather than warning.light, which dark-mode text can't be read on.
        bgcolor: winner
          ? (theme) => alpha(theme.palette.warning.main, 0.16)
          : highlighted
            ? "action.selected"
            : undefined,
      }}
    >
      {winner && <EmojiEventsIcon color="warning" fontSize="small" />}
      <Typography
        variant="body2"
        noWrap
        sx={{
          flexGrow: 1,
          fontWeight: winner || highlighted ? 700 : 400,
          textDecoration: candidate.eligible ? undefined : "line-through",
        }}
      >
        {props.label}
      </Typography>
      {candidate.recently_played && (
        <Chip
          size="small"
          color="warning"
          variant="outlined"
          label="recent −8"
        />
      )}
      <Chip
        size="small"
        color="success"
        variant="outlined"
        icon={<ThumbUpIcon />}
        label={candidate.votes}
      />
      {candidate.vetoes > 0 && (
        <Chip
          size="small"
          color="error"
          icon={<BlockIcon />}
          label={candidate.vetoes}
        />
      )}
    </Paper>
  )
}

/** The vote draw. The server picks; this only performs it. */
function MapDraw(props: {
  roster: PlayerEnum[]
  onDrawn: (map: string) => void
}) {
  const { roster, onDrawn } = props
  const [result, setResult] = React.useState<ChooseMapResult | null>(null)
  const [phase, setPhase] = React.useState<Phase>("idle")
  const [revealed, setRevealed] = React.useState(0)
  const [spinIndex, setSpinIndex] = React.useState(0)
  const [showVotes, setShowVotes] = React.useState(false)
  const { showError, errorSnackbar } = useErrorSnackbar()
  const { data: accounts } = useQuery(votingPlayersQuery())

  const candidates = React.useMemo(() => result?.candidates ?? [], [result])
  const eligible = React.useMemo(
    () => candidates.filter((c) => c.eligible),
    [candidates],
  )

  const finish = React.useCallback(
    (drawn: ChooseMapResult) => {
      setPhase("done")
      if (drawn.chosen_map) onDrawn(drawn.chosen_map)
    },
    [onDrawn],
  )

  React.useEffect(() => {
    if (phase !== "reveal" || !result) return
    const count = candidates.length
    const revealing = revealed < count
    const wait = revealing
      ? REVEAL_TOTAL_MS *
        (revealProgress(revealed + 1, count) - revealProgress(revealed, count))
      : REVEAL_TO_SPIN_MS
    const timer = setTimeout(() => {
      if (revealing) setRevealed((n) => n + 1)
      else if (eligible.length > 0) setPhase("spin")
      else finish(result)
    }, wait)
    return () => clearTimeout(timer)
  }, [phase, result, revealed, candidates, eligible, finish])

  React.useEffect(() => {
    if (phase !== "spin" || !result) return
    const target = Math.max(
      0,
      eligible.findIndex((c) => c.map_name === result.chosen_map),
    )
    // Lands on `target` when the easing reaches 1.
    const distance = eligible.length * SPIN_LOOPS + target
    const start = performance.now()
    let raf = 0
    const frame = (now: number) => {
      const t = Math.min(1, (now - start) / SPIN_DURATION_MS)
      const eased = 1 - (1 - t) ** EASE_POWER
      setSpinIndex(Math.floor(eased * distance) % eligible.length)
      if (t >= 1) finish(result)
      else raf = requestAnimationFrame(frame)
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [phase, result, eligible, finish])

  const draw = async () => {
    try {
      const drawn = await chooseMap(roster.length, roster)
      setResult(drawn)
      setRevealed(0)
      setSpinIndex(0)
      setShowVotes(false)
      if (prefersReducedMotion()) finish(drawn)
      else setPhase("reveal")
    } catch (e) {
      showError(e)
    }
  }

  const running = phase === "reveal" || phase === "spin"
  const mapLabel = mapLabeler(candidates.map((c) => c.map_name))
  const listed =
    phase === "reveal"
      ? candidates.slice(0, revealed)
      : phase === "spin" || showVotes
        ? candidates
        : []
  const voters = roster.filter((name) => accounts?.includes(name))
  const spotlight = phase === "spin" ? eligible[spinIndex]?.map_name : undefined

  return (
    <Stack spacing={1}>
      <Stack
        direction="row"
        useFlexGap
        spacing={1}
        sx={{ flexWrap: "wrap", alignItems: "center" }}
      >
        <Button
          variant="contained"
          startIcon={<CasinoIcon />}
          onClick={draw}
          disabled={running || voters.length === 0}
        >
          {phase === "idle" ? "Draw from votes" : "Draw again"}
        </Button>
        {phase === "done" && candidates.length > 0 && (
          <Button size="small" onClick={() => setShowVotes(!showVotes)}>
            {showVotes ? "Hide votes" : "Show votes"}
          </Button>
        )}
        {accounts && (
          <Typography variant="caption" sx={{ color: "text.secondary" }}>
            {voters.length === 0
              ? "Nobody here has an account to vote with. "
              : `Counts votes from ${voters.join(", ")}. `}
            <Link component={RouterLink} to="/map-voting">
              Vote on maps
            </Link>
          </Typography>
        )}
      </Stack>
      <Typography variant="caption" sx={{ color: "text.secondary" }}>
        More votes means better odds. Each veto cancels three votes, and a map
        played in the last day loses eight.
      </Typography>
      {phase === "done" && !result?.chosen_map && (
        <Alert severity="warning">
          No maps were eligible: vetoes and recent games cancelled every vote,
          or nobody here has voted for {roster.length}-player maps yet.
        </Alert>
      )}
      {listed.length > 0 && (
        <Box
          sx={{
            display: "grid",
            gap: 0.75,
            gridTemplateColumns: { xs: "1fr", sm: "1fr 1fr" },
          }}
        >
          {listed.map((c) => (
            <CandidateRow
              key={c.map_name}
              candidate={c}
              label={mapLabel(c.map_name)}
              highlighted={spotlight === c.map_name}
              winner={phase === "done" && result?.chosen_map === c.map_name}
            />
          ))}
        </Box>
      )}
      {errorSnackbar}
    </Stack>
  )
}

function playedLabel(option: MapVoteOption): string {
  if (option.game_count === 0) return "never played"
  const games = `${option.game_count} game${option.game_count === 1 ? "" : "s"}`
  const days = option.days_since_last_played
  if (days == null) return games
  return `${games}, last ${days === 0 ? "today" : `${days}d ago`}`
}

export default function MapSection(props: {
  roster: PlayerEnum[]
  map: string | null
  onChange: (map: string | null) => void
}) {
  const { roster, map, onChange } = props
  const { data } = useQuery(
    getVotePageApiMapVotePlayerCountGetOptions({
      path: { player_count: roster.length },
    }),
  )
  const options = data?.maps ?? []
  const mapLabel = mapLabeler(options.map((o) => o.map_name))
  const picked = options.find((o) => map && mapKey(o.map_name) === mapKey(map))
  return (
    <Section title="Map" hint={`Maps for ${roster.length} players.`}>
      {map && (
        <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
          <MapThumbnail mapname={map} size={72} />
          <Box>
            <Typography sx={{ fontWeight: 700 }}>{mapLabel(map)}</Typography>
            {picked && (
              <Typography variant="body2" sx={{ color: "text.secondary" }}>
                {playedLabel(picked)}
              </Typography>
            )}
          </Box>
        </Stack>
      )}
      <MapDraw
        // Votes and maps are per player count and per voter.
        key={[...roster].sort().join()}
        roster={roster}
        onDrawn={onChange}
      />
      <Autocomplete
        size="small"
        options={options}
        value={picked ?? null}
        onChange={(_e, option) => onChange(option?.map_name ?? null)}
        getOptionLabel={(o) => mapLabel(o.map_name)}
        getOptionKey={(o) => o.map_name}
        isOptionEqualToValue={(a, b) => a.map_name === b.map_name}
        renderOption={({ key, ...optionProps }, o) => (
          <Box
            component="li"
            key={key}
            {...optionProps}
            sx={{ display: "flex", gap: 1 }}
          >
            <span>{mapLabel(o.map_name)}</span>
            <Typography
              variant="caption"
              sx={{ color: "text.secondary", ml: "auto" }}
            >
              {playedLabel(o)}
            </Typography>
          </Box>
        )}
        renderInput={(params) => (
          <TextField {...params} label="Or pick a map" />
        )}
        sx={{ maxWidth: 420 }}
      />
    </Section>
  )
}
