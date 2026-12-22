import Box from "@mui/material/Box"
import type * as React from "react"

// Every track keeps this much room for its label, so all of them share one
// time axis and the playhead can cross them as a single line.
export const TRACK_LABEL_WIDTH = { xs: 72, sm: 150 }

/** Horizontal position of a minute, as a CSS percentage of the plot. */
export function atPercent(minute: number, end: number): string {
  return `${end > 0 ? (minute / end) * 100 : 0}%`
}

/** One row of the match timeline: a label, then a plot spanning the match. */
export default function Track(props: {
  label?: React.ReactNode
  height?: number
  shaded?: boolean
  children: React.ReactNode
}) {
  return (
    <Box sx={{ display: "flex", alignItems: "stretch" }}>
      <Box
        sx={{
          width: TRACK_LABEL_WIDTH,
          flexShrink: 0,
          pr: 1,
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
        }}
      >
        {props.label}
      </Box>
      <Box
        sx={{
          flex: 1,
          minWidth: 0,
          position: "relative",
          height: props.height,
          ...(props.shaded && { bgcolor: "action.hover", borderRadius: 0.5 }),
        }}
      >
        {props.children}
      </Box>
    </Box>
  )
}
