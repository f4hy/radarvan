import PauseIcon from "@mui/icons-material/Pause"
import PlayArrowIcon from "@mui/icons-material/PlayArrow"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import IconButton from "@mui/material/IconButton"
import Skeleton from "@mui/material/Skeleton"
import Slider from "@mui/material/Slider"
import Stack from "@mui/material/Stack"
import type { Theme } from "@mui/material/styles"
import ToggleButton from "@mui/material/ToggleButton"
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup"
import Tooltip from "@mui/material/Tooltip"
import Typography from "@mui/material/Typography"
import useMediaQuery from "@mui/material/useMediaQuery"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import { getMatchNarrativeApiNarrativeMatchIdGetOptions } from "../../api/@tanstack/react-query.gen"
import type { MatchDetails, NarrativeBeat } from "../../api/types.gen"
import { AiBlurb } from "../../components/aiText"
import { BEAT_ICONS, BeatRow } from "../../components/MatchNarrative"
import {
  axisTicks,
  type CurvePoint,
  currentBeat,
  destroyedBy,
  earnedBy,
  earningsCurves,
  endMinute,
  fightingBuckets,
  incomeBuckets,
  runningLead,
  type SideBucket,
  type SideTotals,
  stackLevels,
  valueAt,
  winnerOdds,
} from "../../lib/matchTimeline"
import { LOSS_COLOR, WIN_COLOR } from "../../lib/theme"
import { formatCash, formatClock, formatPercent } from "../../lib/utils"
import EventLanes from "./EventLanes"
import PlaybackMap from "./PlaybackMap"
import Track, { atPercent, TRACK_LABEL_WIDTH } from "./Track"

// Multiples of real game time.
const SPEEDS = [1, 8, 32, 64]
const DEFAULT_SPEED = 32
const TICK_MS = 100

const FLAG_SIZE = 22
const ODDS_HEIGHT = 130
const LEAD_HEIGHT = 48
// Room on the right so a marker at the final second isn't cut off.
const PLOT_INSET = 1.5
// Beside the story, the map shrinks to fit on screen with everything above it:
// about 600px of app bar, controls and tracks. Map images are square, so
// limiting the column's width limits the height. The floor is GameMap's own.
const MAP_COLUMN = "min(50%, max(300px, calc(100dvh - 600px)))"

// A lead fills its track only from this share of the larger side's total, so a
// near-even match looks near even.
const FULL_LEAD_SHARE = 0.25

type TimedBeat = NarrativeBeat & { atMinute: number }

function useClock(end: number) {
  const [minute, setMinute] = React.useState(0)
  const [playing, setPlaying] = React.useState(false)
  const [speed, setSpeed] = React.useState(DEFAULT_SPEED)
  const running = playing && minute < end

  React.useEffect(() => {
    if (!running) return
    const step = (speed * TICK_MS) / 60_000
    const id = window.setInterval(
      () => setMinute((m) => Math.min(m + step, end)),
      TICK_MS,
    )
    return () => window.clearInterval(id)
  }, [running, speed, end])

  const toggle = () => {
    if (!running && minute >= end) setMinute(0)
    setPlaying(!running)
  }
  return { minute, seek: setMinute, running, toggle, speed, setSpeed }
}

function TrackLabel(props: { children: React.ReactNode; color?: string }) {
  return (
    <Typography
      variant="caption"
      sx={{ color: props.color ?? "text.secondary", lineHeight: 1.25 }}
    >
      {props.children}
    </Typography>
  )
}

/** The story's beats, each on a stem down to the odds at that moment. */
function BeatFlags(props: {
  beats: TimedBeat[]
  odds: CurvePoint[] | null
  end: number
  onSeek: (minute: number) => void
}) {
  const { beats, odds, end } = props
  const wide = useMediaQuery((theme: Theme) => theme.breakpoints.up("md"))
  // How much of the plot one flag covers, in percent.
  const gap = wide ? 3 : 8
  const levels = stackLevels(
    beats.map((b) => (b.atMinute / end) * 100),
    gap,
  )
  const rows = Math.max(0, ...levels) + 1
  const flagsHeight = rows * FLAG_SIZE
  return (
    <Track height={flagsHeight}>
      {beats.map((beat, i) => {
        const top = levels[i] * FLAG_SIZE
        const drop = odds ? (1 - valueAt(odds, beat.atMinute)) * ODDS_HEIGHT : 0
        return (
          <Box
            // biome-ignore lint/suspicious/noArrayIndexKey: beats are an ordered retelling, rebuilt whole per match.
            key={i}
            sx={{
              position: "absolute",
              left: atPercent(beat.atMinute, end),
              top,
              transform: "translateX(-50%)",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              // The stem crosses the odds track, which must stay clickable.
              pointerEvents: "none",
            }}
          >
            <Tooltip
              title={`${formatClock(beat.atMinute)} · ${beat.text}`}
              arrow
            >
              <Box
                component="button"
                type="button"
                // The story below lists the same beats as full buttons, so
                // these are for the mouse only.
                tabIndex={-1}
                aria-hidden
                onClick={(e) => {
                  e.stopPropagation()
                  props.onSeek(beat.atMinute)
                }}
                sx={{
                  width: FLAG_SIZE,
                  height: FLAG_SIZE,
                  p: 0,
                  border: 0,
                  bgcolor: "transparent",
                  fontSize: 15,
                  lineHeight: `${FLAG_SIZE}px`,
                  cursor: "pointer",
                  pointerEvents: "auto",
                }}
              >
                {BEAT_ICONS[beat.kind] ?? "•"}
              </Box>
            </Tooltip>
            {odds && (
              <>
                <Box
                  sx={{
                    width: "1px",
                    height: flagsHeight - top - FLAG_SIZE + drop,
                    bgcolor: "text.secondary",
                    opacity: 0.35,
                  }}
                />
                <Box
                  sx={{
                    width: 7,
                    height: 7,
                    mt: "-3.5px",
                    borderRadius: "50%",
                    bgcolor: "text.primary",
                  }}
                />
              </>
            )}
          </Box>
        )
      })}
    </Track>
  )
}

function OddsTrack(props: {
  odds: CurvePoint[]
  end: number
  winners: string
  losers: string
}) {
  const { odds, end } = props
  const clip = React.useId()
  const xy = odds.map(
    (p) =>
      `${((p.minute / end) * 100).toFixed(2)},${((1 - p.value) * 100).toFixed(2)}`,
  )
  const x = (p: CurvePoint) => ((p.minute / end) * 100).toFixed(2)
  const area = `M${x(odds[0])},50 L${xy.join(" L")} L${x(odds[odds.length - 1])},50 Z`
  return (
    <Track
      height={ODDS_HEIGHT}
      shaded
      label={
        <Stack sx={{ height: "100%", justifyContent: "space-between" }}>
          <TrackLabel color="success.main">{props.winners}</TrackLabel>
          <TrackLabel>Win odds, 50%</TrackLabel>
          <TrackLabel color="error.main">{props.losers}</TrackLabel>
        </Stack>
      }
    >
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        width="100%"
        height="100%"
        style={{ display: "block" }}
        role="img"
        aria-label={`Win odds over the match for ${props.winners}`}
      >
        <clipPath id={`${clip}-ahead`}>
          <rect x={0} y={0} width={100} height={50} />
        </clipPath>
        <clipPath id={`${clip}-behind`}>
          <rect x={0} y={50} width={100} height={50} />
        </clipPath>
        <path
          d={area}
          fill={WIN_COLOR}
          fillOpacity={0.45}
          clipPath={`url(#${clip}-ahead)`}
        />
        <path
          d={area}
          fill={LOSS_COLOR}
          fillOpacity={0.45}
          clipPath={`url(#${clip}-behind)`}
        />
        <line
          x1={0}
          x2={100}
          y1={50}
          y2={50}
          stroke="currentColor"
          strokeOpacity={0.4}
          strokeDasharray="4 4"
          vectorEffect="non-scaling-stroke"
        />
        <path
          d={`M${xy.join(" L")}`}
          fill="none"
          stroke="currentColor"
          strokeWidth={2}
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </Track>
  )
}

/** An amount through the match: the winners' upward, everyone else's down. */
function SidesTrack(props: {
  title: string
  buckets: SideBucket[]
  tall: boolean
  split: boolean
}) {
  const { buckets, split } = props
  const peak = Math.max(...buckets.flatMap((b) => [b.winners, b.others]))
  const middle = split ? 50 : 100
  const width = 100 / buckets.length
  const bar = (value: number) => (value / peak) * (split ? 48 : 96)
  return (
    <Track
      height={props.tall ? 110 : 64}
      label={
        <>
          <TrackLabel>{props.title}</TrackLabel>
          {split && (
            <TrackLabel>
              <Box component="span" sx={{ color: "success.main" }}>
                ▲ winners
              </Box>{" "}
              <Box component="span" sx={{ color: "error.main" }}>
                ▼ losers
              </Box>
            </TrackLabel>
          )}
        </>
      }
    >
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        width="100%"
        height="100%"
        style={{ display: "block" }}
        role="img"
        aria-label={`${props.title} over the match`}
      >
        {buckets.map((b, i) => (
          <React.Fragment key={b.start}>
            {split && (
              <rect
                x={i * width}
                width={width * 0.8}
                y={middle - bar(b.winners)}
                height={bar(b.winners)}
                fill={WIN_COLOR}
              />
            )}
            <rect
              x={i * width}
              width={width * 0.8}
              y={split ? middle : middle - bar(b.others)}
              height={bar(b.others)}
              fill={split ? LOSS_COLOR : "currentColor"}
              fillOpacity={split ? 1 : 0.5}
            />
          </React.Fragment>
        ))}
      </svg>
    </Track>
  )
}

/** Who is ahead in total so far: the winners above the middle, the losers below. */
function LeadTrack(props: { title: string; buckets: SideBucket[] }) {
  const { buckets } = props
  const clip = React.useId()
  const lead = runningLead(buckets)
  const total = (side: "winners" | "others") =>
    buckets.reduce((sum, b) => sum + b[side], 0)
  const scale = Math.max(
    FULL_LEAD_SHARE * Math.max(total("winners"), total("others")),
    ...lead.map(Math.abs),
  )
  const line = [0, ...lead]
    .map((v, i) => `${(i / lead.length) * 100},${50 - (v / scale) * 48}`)
    .join(" L")
  const area = `M${line} L100,50 Z`
  return (
    <Track height={LEAD_HEIGHT} label={<TrackLabel>Cumulative</TrackLabel>}>
      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        width="100%"
        height="100%"
        style={{ display: "block" }}
        role="img"
        aria-label={`Cumulative lead in ${props.title} over the match`}
      >
        <clipPath id={clip}>
          <rect x={0} y={0} width={100} height={50} />
        </clipPath>
        <path d={area} fill={LOSS_COLOR} />
        <path d={area} fill={WIN_COLOR} clipPath={`url(#${clip})`} />
        <line
          x1={0}
          x2={100}
          y1={50}
          y2={50}
          stroke="currentColor"
          strokeOpacity={0.4}
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </Track>
  )
}

/** Each side's total so far, winners first. */
function SideTotalsText(props: {
  title: string
  totals: SideTotals
  split: boolean
}) {
  const { totals, split } = props
  return (
    <Typography variant="body2" sx={{ fontVariantNumeric: "tabular-nums" }}>
      {props.title}:{" "}
      {split && (
        <>
          <Box component="strong" sx={{ color: "success.main" }}>
            {formatCash(totals.winners)}
          </Box>
          {" vs "}
        </>
      )}
      <Box component="strong" sx={{ color: split ? "error.main" : undefined }}>
        {formatCash(totals.others)}
      </Box>
    </Typography>
  )
}

function Axis(props: { end: number }) {
  return (
    <Track height={18}>
      {axisTicks(props.end).map((t) => (
        <Typography
          key={t}
          variant="caption"
          sx={{
            position: "absolute",
            left: atPercent(t, props.end),
            transform: t === 0 ? undefined : "translateX(-50%)",
            color: "text.secondary",
          }}
        >
          {t}m
        </Typography>
      ))}
    </Track>
  )
}

/** Win odds, fighting, income, the story and the map of one match, on a single clock. */
export default function MatchTimeline(props: { details: MatchDetails }) {
  const { details } = props
  const end = endMinute(details)
  const clock = useClock(end)
  const { minute, seek } = clock
  const [showEvents, setShowEvents] = React.useState(false)
  const plotRef = React.useRef<HTMLDivElement>(null)
  // Best-effort: without a story the tracks and map still stand.
  const { data: narrative, isPending: storyPending } = useQuery({
    ...getMatchNarrativeApiNarrativeMatchIdGetOptions({
      path: { match_id: details.matchId },
    }),
    retry: false,
  })

  const beats = narrative?.beats ?? []
  const timedBeats = beats.filter((b): b is TimedBeat => b.atMinute != null)
  const activeBeat = currentBeat(beats, minute)
  const story = storyPending ? (
    <Skeleton variant="rounded" height={240} animation="wave" />
  ) : (
    narrative && (
      <Stack spacing={0.5}>
        {narrative.blurb && <AiBlurb text={narrative.blurb} mb={1} />}
        {beats.map((beat, i) => {
          const at = beat.atMinute
          return (
            <BeatRow
              // biome-ignore lint/suspicious/noArrayIndexKey: beats are an ordered retelling, rebuilt whole per match.
              key={i}
              beat={beat}
              current={i === activeBeat}
              onSelect={at == null || end <= 0 ? undefined : () => seek(at)}
            />
          )
        })}
      </Stack>
    )
  )
  // Nothing timed was parsed, so there is no clock to run.
  if (end <= 0) return <Box sx={{ p: { xs: 1.5, sm: 2 } }}>{story}</Box>

  const odds = winnerOdds(details.winProbOverTime, end)
  const teamA = details.winProbOverTime?.team_a_players.join(", ") ?? ""
  const teamB = details.winProbOverTime?.team_b_players.join(", ") ?? ""
  const aWon = details.winProbOverTime?.actual_winner === "team_a"
  const winners = aWon ? teamA : teamB
  const losers = aWon ? teamB : teamA
  const kills = details.killEvents ?? []
  const buckets = fightingBuckets(kills, details.player_summary, end)
  const hasFighting = buckets.some((b) => b.winners + b.others > 0)
  const split = details.player_summary.some((p) => p.Win)
  const earnings = earningsCurves(details)
  const income = incomeBuckets(earnings, end)
  const hasIncome = income.some((b) => b.winners + b.others > 0)
  const earned = earnedBy(earnings, minute)

  const seekTo = (clientX: number) => {
    const plot = plotRef.current?.getBoundingClientRect()
    if (!plot || clientX < plot.left - 4) return
    const share = (clientX - plot.left) / plot.width
    seek(Math.min(1, Math.max(0, share)) * end)
  }

  return (
    <Box sx={{ p: { xs: 1.5, sm: 2 } }}>
      <Stack
        direction="row"
        useFlexGap
        spacing={1}
        sx={{ alignItems: "center", flexWrap: "wrap", mb: 1 }}
      >
        <IconButton
          aria-label={clock.running ? "Pause" : "Play"}
          color="primary"
          onClick={clock.toggle}
        >
          {clock.running ? <PauseIcon /> : <PlayArrowIcon />}
        </IconButton>
        <Typography
          sx={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}
        >
          {formatClock(minute)} / {formatClock(end)}
        </Typography>
        <ToggleButtonGroup
          size="small"
          exclusive
          aria-label="Playback speed"
          value={clock.speed}
          onChange={(_e, v) => {
            if (v !== null) clock.setSpeed(v)
          }}
        >
          {SPEEDS.map((s) => (
            <ToggleButton key={s} value={s} sx={{ py: 0.25 }}>
              {s}×
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
        {odds ? (
          <Typography
            variant="body2"
            sx={{ fontVariantNumeric: "tabular-nums" }}
          >
            {winners}: <strong>{formatPercent(valueAt(odds, minute))}</strong>{" "}
            to win
          </Typography>
        ) : (
          <Typography variant="caption" sx={{ color: "text.secondary" }}>
            No win odds: the model only scores some games between two even
            teams.
          </Typography>
        )}
        {hasFighting && (
          <SideTotalsText
            title="Destroyed"
            totals={destroyedBy(kills, details.player_summary, minute)}
            split={split}
          />
        )}
        {hasIncome && (
          <SideTotalsText title="Earned" totals={earned} split={split} />
        )}
        <Button
          size="small"
          sx={{ ml: { sm: "auto" } }}
          aria-expanded={showEvents}
          onClick={() => setShowEvents(!showEvents)}
        >
          {showEvents ? "Hide events" : "Show all events"}
        </Button>
      </Stack>

      <Box
        sx={{
          position: "relative",
          pr: PLOT_INSET,
          cursor: "pointer",
          userSelect: "none",
          // A sideways drag scrubs; an up-down swipe still scrolls the page.
          touchAction: "pan-y",
        }}
        // Not pointer-down: a swipe that scrolls past would move the clock.
        onClick={(e) => seekTo(e.clientX)}
        onPointerMove={(e) => {
          if (e.buttons === 1) seekTo(e.clientX)
        }}
      >
        <BeatFlags beats={timedBeats} odds={odds} end={end} onSeek={seek} />
        {odds && (
          <OddsTrack odds={odds} end={end} winners={winners} losers={losers} />
        )}
        {hasFighting && (
          <Box sx={{ mt: 0.5 }}>
            <SidesTrack
              title="Value destroyed"
              buckets={buckets}
              tall={!odds}
              split={split}
            />
            {split && <LeadTrack title="value destroyed" buckets={buckets} />}
          </Box>
        )}
        {hasIncome && (
          <Box sx={{ mt: 0.5 }}>
            <SidesTrack
              title="Income"
              buckets={income}
              tall={false}
              split={split}
            />
            {split && <LeadTrack title="income" buckets={income} />}
          </Box>
        )}
        <Track>
          <Slider
            size="small"
            aria-label="Match time"
            min={0}
            max={end}
            // Arrow keys move five seconds, with Shift a minute.
            step={1 / 12}
            shiftStep={1}
            value={minute}
            getAriaValueText={formatClock}
            onChange={(_e, v) => seek(v as number)}
            sx={{ display: "block", py: 1 }}
          />
        </Track>
        <Axis end={end} />
        {showEvents && (
          <EventLanes
            events={details.timelineEvents ?? []}
            playerSummaries={details.player_summary}
            end={end}
          />
        )}
        <Box
          ref={plotRef}
          sx={{
            position: "absolute",
            top: 0,
            bottom: 0,
            left: TRACK_LABEL_WIDTH,
            right: (theme) => theme.spacing(PLOT_INSET),
            pointerEvents: "none",
          }}
        >
          <Box
            sx={{
              position: "absolute",
              top: 0,
              bottom: 0,
              left: atPercent(minute, end),
              width: 2,
              ml: "-1px",
              bgcolor: "primary.main",
            }}
          />
        </Box>
      </Box>

      <Box
        sx={{
          display: "grid",
          gap: 2,
          mt: 2,
          alignItems: "start",
          gridTemplateColumns: {
            xs: "minmax(0, 1fr)",
            md: `minmax(0, ${MAP_COLUMN}) minmax(0, 1fr)`,
          },
        }}
      >
        <PlaybackMap
          minute={minute}
          mapName={details.mapName ?? ""}
          mapEvents={details.mapEvents ?? []}
          killEvents={kills}
          playerSummaries={details.player_summary}
        />
        {story}
      </Box>
    </Box>
  )
}
