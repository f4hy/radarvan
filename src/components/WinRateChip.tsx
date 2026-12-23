import Box from "@mui/material/Box"
import Chip from "@mui/material/Chip"
import LinearProgress from "@mui/material/LinearProgress"
import Tooltip from "@mui/material/Tooltip"
import { EASE, growInSx, slideInSx } from "../lib/motion"
import { CHART_LOSS, CHART_WIN } from "../lib/theme"
import { formatPercent, winRateTone } from "../lib/utils"

// A win rate coloured by its 95% Wilson interval: green when clearly above 50%,
// red when clearly below, grey when the sample can't tell. Small samples are
// dimmed, and the interval shows on hover.
export default function WinRateChip(props: {
  wins: number
  losses: number
  size?: "small" | "medium"
  variant?: "outlined" | "filled"
  /** The rate that counts as average; see `winRateTone`. */
  baseline?: number
}) {
  const { wins, losses } = props
  const { rate, low, high, n, lowSample, tone } = winRateTone(
    wins,
    losses,
    props.baseline,
  )

  const color: "success" | "error" | "default" =
    tone === "positive" ? "success" : tone === "negative" ? "error" : "default"

  const title =
    n === 0
      ? "No games yet"
      : `${formatPercent(rate)} win rate over ${n} game${n === 1 ? "" : "s"}` +
        ` — 95% CI ${formatPercent(low)}–${formatPercent(high)}` +
        (lowSample ? " (small sample — treat as noise)" : "")

  return (
    <Tooltip title={title}>
      <Chip
        label={`${formatPercent(rate)} (${wins}W-${losses}L)`}
        size={props.size ?? "small"}
        color={color}
        variant={props.variant ?? "outlined"}
        sx={lowSample ? { opacity: 0.5 } : undefined}
      />
    </Tooltip>
  )
}

/**
 * The same verdict as a bar, faded by `confidence`, so 3-0 reads quieter than
 * 21-8.
 */
export function WinRateBar(props: { wins: number; losses: number }) {
  const { rate, confidence, hex } = winRateTone(props.wins, props.losses)
  return (
    <LinearProgress
      variant="determinate"
      value={rate * 100}
      sx={{
        height: 7,
        borderRadius: 4,
        opacity: 0.45 + 0.55 * confidence,
        bgcolor: "action.hover",
        "& .MuiLinearProgress-bar": { bgcolor: hex, ...slideInSx },
      }}
    />
  )
}

/**
 * Wins and losses as one bar whose *length* is the number of games, for when
 * sample size is the point. `max` is what a full-width bar means: take it from
 * the set being compared.
 */
export function WinLossVolumeBar(props: {
  wins: number
  losses: number
  max: number
}) {
  const total = props.wins + props.losses
  // Clamped: past 100% the loss segment overflows the track and the bar reads
  // as all wins.
  const length = props.max > 0 ? Math.min(100, (total / props.max) * 100) : 0
  const winShare = total > 0 ? (props.wins / total) * 100 : 0
  return (
    <Tooltip
      title={`${total} game${total === 1 ? "" : "s"}: ${props.wins}W-${props.losses}L`}
    >
      <Box
        sx={{
          flexGrow: 1,
          minWidth: 40,
          height: 12,
          borderRadius: 4,
          bgcolor: "action.hover",
          overflow: "hidden",
        }}
      >
        <Box
          sx={{
            display: "flex",
            width: `${length}%`,
            height: "100%",
            transition: `width 400ms ${EASE}`,
            ...growInSx,
          }}
        >
          <Box
            sx={{
              width: `${winShare}%`,
              bgcolor: CHART_WIN,
              transition: `width 400ms ${EASE}`,
            }}
          />
          <Box sx={{ flexGrow: 1, bgcolor: CHART_LOSS }} />
        </Box>
      </Box>
    </Tooltip>
  )
}
