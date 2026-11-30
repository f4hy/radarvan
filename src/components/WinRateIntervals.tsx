import Box from "@mui/material/Box"
import Tooltip from "@mui/material/Tooltip"
import Typography from "@mui/material/Typography"
import { alpha } from "@mui/material/styles"
import type * as React from "react"
import { EASE } from "../lib/motion"
import { formatPercent, winRateTone } from "../lib/utils"

export interface IntervalRow {
  key: string | number
  label: React.ReactNode
  /** Plain-text name for the tooltip. */
  name: string
  wins: number
  losses: number
}

// Steps for the axis ticks, smallest first; the first one giving <= 6 ticks wins.
const TICK_STEPS = [0.02, 0.05, 0.1, 0.2, 0.25]

/**
 * Win rates as a dot on a 95% Wilson interval, against the rate that counts
 * as average.
 *
 * A bar or radar from 0% draws 46% and 54% almost the same, and says nothing
 * about which of them a few more games could flip. Here the axis is zoomed to
 * the data and the whisker shows the uncertainty, so "really above average"
 * and "probably noise" look different. Colour follows `winRateTone`, the same
 * rule as `WinRateChip`.
 */
export default function WinRateIntervals(props: {
  rows: IntervalRow[]
  baseline?: number
  baselineLabel?: string
}) {
  const baseline = props.baseline ?? 0.5
  const verdicts = props.rows.map((r) => ({
    row: r,
    v: winRateTone(r.wins, r.losses, baseline),
  }))
  const lows = verdicts.map((x) => x.v.low)
  const highs = verdicts.map((x) => x.v.high)
  const span = Math.max(baseline, ...highs) - Math.min(baseline, ...lows)
  const step = TICK_STEPS.find((s) => span / s <= 6) ?? 0.25
  const lo = Math.max(0, Math.floor(Math.min(baseline, ...lows) / step) * step)
  const hi = Math.min(1, Math.ceil(Math.max(baseline, ...highs) / step) * step)
  const pos = (x: number) => `${((x - lo) / (hi - lo || 1)) * 100}%`
  const ticks: number[] = []
  for (let t = lo; t <= hi + 1e-9; t += step) ticks.push(t)

  // Each row is a subgrid of one outer grid, so the label column is as wide
  // as the widest label and every row's track (and baseline) lines up.
  const grid = {
    display: "grid",
    gridColumn: "1 / -1",
    gridTemplateColumns: "subgrid",
    alignItems: "center",
  } as const

  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "max-content 1fr 3rem",
        columnGap: 1.5,
      }}
    >
      {verdicts.map(({ row, v }) => (
        <Tooltip
          key={row.key}
          placement="left"
          title={`${row.name}: ${formatPercent(v.rate)} (${row.wins}W-${row.losses}L), 95% CI ${formatPercent(v.low)}–${formatPercent(v.high)}`}
        >
          <Box sx={{ ...grid, py: 0.5, opacity: v.lowSample ? 0.55 : 1 }}>
            <Box sx={{ minWidth: 0 }}>{row.label}</Box>
            <Box sx={{ position: "relative", height: 18 }}>
              <Box
                sx={{
                  position: "absolute",
                  left: pos(baseline),
                  top: -4,
                  bottom: -4,
                  borderLeft: "1px dashed",
                  borderColor: "text.disabled",
                }}
              />
              <Box
                sx={{
                  position: "absolute",
                  top: 6,
                  height: 6,
                  borderRadius: 3,
                  left: pos(v.low),
                  width: `calc(${pos(v.high)} - ${pos(v.low)})`,
                  bgcolor: alpha(v.hex, 0.35),
                  transition: `left 400ms ${EASE}, width 400ms ${EASE}`,
                }}
              />
              <Box
                sx={{
                  position: "absolute",
                  top: 3,
                  width: 12,
                  height: 12,
                  ml: "-6px",
                  borderRadius: "50%",
                  left: pos(v.rate),
                  bgcolor: v.hex,
                  border: 2,
                  borderColor: "background.paper",
                  transition: `left 400ms ${EASE}`,
                }}
              />
            </Box>
            <Typography
              variant="body2"
              sx={{
                textAlign: "right",
                fontVariantNumeric: "tabular-nums",
                fontWeight: v.tone === "inconclusive" ? 400 : 600,
                color: v.tone === "inconclusive" ? "text.secondary" : v.hex,
              }}
            >
              {formatPercent(v.rate)}
            </Typography>
          </Box>
        </Tooltip>
      ))}
      <Box sx={{ ...grid, mt: 0.5 }}>
        <Box />
        <Box sx={{ position: "relative", height: 16 }}>
          {ticks.map((t) => (
            <Typography
              key={t}
              variant="caption"
              sx={{
                position: "absolute",
                left: pos(t),
                transform: "translateX(-50%)",
                color: "text.secondary",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {formatPercent(t)}
            </Typography>
          ))}
        </Box>
        <Box />
      </Box>
      <Typography
        variant="caption"
        sx={{ gridColumn: "1 / -1", color: "text.secondary", mt: 1 }}
      >
        Dot = win rate, bar = 95% interval, dashed line ={" "}
        {props.baselineLabel ?? `${formatPercent(baseline)} (even)`}. Faded rows
        have too few games to read much into.
      </Typography>
    </Box>
  )
}
