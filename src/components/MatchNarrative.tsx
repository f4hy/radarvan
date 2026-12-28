import Box from "@mui/material/Box"
import ButtonBase from "@mui/material/ButtonBase"
import Chip from "@mui/material/Chip"
import Paper from "@mui/material/Paper"
import Skeleton from "@mui/material/Skeleton"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import type {
  MatchNarrative as MatchNarrativeData,
  NarrativeBeat,
} from "../api/types.gen"
import { getMatchNarrativeApiNarrativeMatchIdGetOptions } from "../api/@tanstack/react-query.gen"
import { AiBlurb } from "./aiText"
import { usePlayerAccentColor } from "../lib/PlayerColorsContext"
import { formatClock } from "../lib/utils"

/**
 * The match retold as a timeline of sentences.
 *
 * The beats are deterministic — every one is a fact already in the parsed
 * replay, assembled server-side (`radarvan/match_narrative.py`), so they are
 * free to render anywhere and identical on every load. The only model text is
 * the optional `blurb`, which the server attaches from storage.
 */

// `kind` is a stable backend slug. An unknown one falls back to a plain bullet
// rather than breaking the row, so a new beat type server-side is safe to ship
// before the frontend knows about it.
export const BEAT_ICONS: { [key: string]: string } = {
  setup: "🎬",
  first_blood: "🩸",
  milestone: "🎖️",
  superweapon: "☢️",
  turning_point: "🔄",
  // A generals-panel power (gunship, EMP, anthrax) is not a superweapon —
  // separate icon so the two never read as the same event.
  power: "✴️",
  collapse: "🚜",
  damage: "💥",
  economy: "💰",
  tempo: "🚀",
  result: "🏁",
}

// Wall-clock start, in the viewer's own timezone. Shown next to the headline
// because a "game night" is a date key, not a single sitting — two disjoint
// sessions on one evening are only visible from the clock.
function startedLabel(started: Date | null | undefined): string | null {
  if (!started) return null
  return started.toLocaleTimeString("en-US", {
    hour: "numeric",
    minute: "2-digit",
  })
}

/** One line of the story; clickable when given somewhere to go. */
export function BeatRow(props: {
  beat: NarrativeBeat
  current?: boolean
  onSelect?: () => void
}) {
  const { beat, onSelect } = props
  // usePlayerAccentColor is a hook, so it can't be called conditionally — pass
  // the empty string for a beat about nobody and ignore the result.
  const accent = usePlayerAccentColor(beat.playerName ?? "")
  const row = (
    <Stack direction="row" spacing={1} sx={{ alignItems: "baseline" }}>
      <Typography
        variant="caption"
        sx={{
          minWidth: 42,
          textAlign: "right",
          fontVariantNumeric: "tabular-nums",
          color: "text.secondary",
          flexShrink: 0,
        }}
      >
        {beat.atMinute != null && formatClock(beat.atMinute)}
      </Typography>
      <Typography sx={{ fontSize: 14, flexShrink: 0 }}>
        {BEAT_ICONS[beat.kind] ?? "•"}
      </Typography>
      <Typography
        variant="body2"
        sx={{
          borderLeft: beat.playerName ? `3px solid ${accent}` : "none",
          pl: beat.playerName ? 1 : 0,
        }}
      >
        {beat.text}
      </Typography>
    </Stack>
  )
  if (!onSelect) return row
  return (
    <ButtonBase
      onClick={onSelect}
      aria-current={props.current ? "step" : undefined}
      sx={{
        display: "block",
        width: "100%",
        textAlign: "left",
        borderRadius: 1,
        bgcolor: props.current ? "action.selected" : undefined,
        "&:hover, &:focus-visible": { bgcolor: "action.hover" },
      }}
    >
      {row}
    </ButtonBase>
  )
}

function NarrativeBody(props: { narrative: MatchNarrativeData }) {
  const beats = props.narrative.beats ?? []
  if (beats.length === 0) {
    return (
      <Typography variant="body2" color="text.secondary">
        No parsed replay for this match yet.
      </Typography>
    )
  }
  return (
    <Stack spacing={0.75}>
      {beats.map((beat, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: beats are an ordered retelling — two of the same kind differ only by where they fall, and the list is rebuilt whole per match.
        <BeatRow key={`${beat.kind}-${index}`} beat={beat} />
      ))}
    </Stack>
  )
}

/** Fetches and renders one match's narrative, headline included. */
export default function MatchNarrative(props: { matchId: number }) {
  // Best-effort colour on a match view: if the narrative can't be built there
  // is nothing to say, so it renders nothing rather than an error panel over
  // the match details it sits above.
  const { data: narrative, isPending } = useQuery({
    ...getMatchNarrativeApiNarrativeMatchIdGetOptions({
      path: { match_id: props.matchId },
    }),
    retry: false,
  })

  if (isPending) {
    return (
      <Box>
        <Skeleton variant="rounded" height={120} animation="wave" />
      </Box>
    )
  }
  if (!narrative) return null

  return (
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: "baseline", flexWrap: "wrap", mb: 1 }}
      >
        {startedLabel(narrative.startedAt) && (
          <Typography variant="caption" color="text.secondary">
            {startedLabel(narrative.startedAt)}
          </Typography>
        )}
        <Typography variant="subtitle2">{narrative.headline}</Typography>
        {narrative.tournament && (
          <Chip
            label={narrative.tournament}
            size="small"
            color="primary"
            variant="outlined"
          />
        )}
      </Stack>
      {narrative.blurb && <AiBlurb text={narrative.blurb} mb={1.5} />}
      <NarrativeBody narrative={narrative} />
    </Paper>
  )
}
