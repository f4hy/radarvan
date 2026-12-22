import * as React from "react"
import Box from "@mui/material/Box"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import GameMap, { type EventDot } from "../../components/Map"
import type {
  KillEventOutput,
  MapEventOutput,
  PlayerSummary,
} from "../../api/types.gen"
import { buildPlayerColorMap, formatClock, getColorHex } from "../../lib/utils"

// Kills are momentary: a kill marker is shown for this many match-minutes after
// it happens, then fades out (structures, by contrast, persist).
const KILL_FADE_MIN = 1.2

// Kill marker size (px) scaled by value destroyed. sqrt keeps cheap units
// readable while letting expensive losses stand out, clamped to a sane range.
function killSize(value: number): number {
  return Math.min(22, Math.max(9, 9 + Math.sqrt(Math.max(0, value)) * 0.26))
}

/** The map at one moment: structures up so far, and the kills just before it. */
export default function PlaybackMap(props: {
  minute: number
  mapName: string
  mapEvents: MapEventOutput[]
  killEvents: KillEventOutput[]
  playerSummaries: PlayerSummary[]
}) {
  const colors = React.useMemo(
    () => buildPlayerColorMap(props.playerSummaries, getColorHex),
    [props.playerSummaries],
  )

  const current = props.minute
  const dots: EventDot[] = React.useMemo(() => {
    const out: EventDot[] = []
    // Persistent structures: everything built/captured up to "now".
    for (const e of props.mapEvents) {
      if (e.atMinute > current) continue
      out.push({
        x: e.x,
        y: e.y,
        color: colors[e.playerName] ?? "#888",
        shape: "square",
        size: 6,
        opacity: 0.6,
        // Built structures are subtle (no outline); captures keep a gold border.
        borderColor: e.kind === "capture" ? "#ffd700" : undefined,
        tooltip: `${e.playerName} ${
          e.kind === "capture" ? "captured" : "built"
        } ${e.name} @ ${formatClock(e.atMinute)}`,
      })
    }
    // Transient kill flashes within the fade window, dimming with age.
    for (const e of props.killEvents) {
      const age = current - e.atMinute
      if (age < 0 || age > KILL_FADE_MIN) continue
      out.push({
        x: e.x,
        y: e.y,
        color: colors[e.killerPlayer] ?? "#d33",
        shape: "x",
        size: killSize(e.value ?? 0),
        opacity: 0.9 * (1 - age / KILL_FADE_MIN),
        tooltip: `${e.killerPlayer} killed ${e.victimPlayer} (${e.killer} → ${e.victim}${
          e.value ? `, $${e.value}` : ""
        }) @ ${formatClock(e.atMinute)}`,
      })
    }
    return out
  }, [props.mapEvents, props.killEvents, colors, current])

  const structuresShown = props.mapEvents.filter(
    (e) => e.atMinute <= current,
  ).length
  const killsShown = props.killEvents.filter(
    (e) => e.atMinute <= current,
  ).length

  return (
    <Box>
      <GameMap mapname={props.mapName} eventDots={dots} />
      <Stack direction="row" spacing={2} sx={{ mt: 1, flexWrap: "wrap" }}>
        {props.playerSummaries.map((ps) => (
          <Stack
            key={ps.Name}
            direction="row"
            spacing={0.5}
            sx={{
              alignItems: "center",
            }}
          >
            <Box
              sx={{
                width: 12,
                height: 12,
                borderRadius: "2px",
                bgcolor: getColorHex(ps.Color),
                flexShrink: 0,
              }}
            />
            <Typography variant="caption">{ps.Name}</Typography>
          </Stack>
        ))}
      </Stack>
      <Typography
        variant="caption"
        sx={{
          color: "text.secondary",
        }}
      >
        ■ structures (persist) · ✕ kills (sized by value destroyed) · gold
        border = captured — {structuresShown} structures, {killsShown} kills so
        far
      </Typography>
    </Box>
  )
}
