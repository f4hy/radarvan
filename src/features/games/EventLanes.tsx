import BatteryAlertIcon from "@mui/icons-material/BatteryAlert"
import BoltIcon from "@mui/icons-material/Bolt"
import CancelIcon from "@mui/icons-material/Cancel"
import ConstructionIcon from "@mui/icons-material/Construction"
import CrisisAlertIcon from "@mui/icons-material/CrisisAlert"
import FlagIcon from "@mui/icons-material/Flag"
import GpsFixedIcon from "@mui/icons-material/GpsFixed"
import RadarIcon from "@mui/icons-material/Radar"
import ShieldIcon from "@mui/icons-material/Shield"
import StarIcon from "@mui/icons-material/Star"
import UpgradeIcon from "@mui/icons-material/Upgrade"
import WhatshotIcon from "@mui/icons-material/Whatshot"
import Box from "@mui/material/Box"
import Divider from "@mui/material/Divider"
import Stack from "@mui/material/Stack"
import Tooltip from "@mui/material/Tooltip"
import Typography from "@mui/material/Typography"
import type * as React from "react"
import type { PlayerSummary, TimelineEvent } from "../../api/types.gen"
import { PlayerDot } from "../../components/PlayerChip"
import { buildPlayerColorMap, formatClock, getColorHex } from "../../lib/utils"
import Track, { atPercent } from "./Track"

type TimelineEventType = TimelineEvent["eventType"]

// `satisfies Record` makes a type added to the backend's TimelineEventType a
// tsc error here until it has a label, lane and icon. Key order is the legend
// order and, through `row`, the per-player lane order.
const EVENT_TYPE_BY_KEY = {
  upgrade: { label: "Upgrade", row: "upgrades", icon: UpgradeIcon },
  rank_up: { label: "Rank Up", row: "rank ups", icon: StarIcon },
  generals_power: { label: "Generals Power", row: "powers", icon: BoltIcon },
  superweapon_built: {
    label: "Superweapon Built",
    row: "superweapon",
    icon: ConstructionIcon,
  },
  superweapon_activated: {
    label: "Superweapon Activated",
    row: "superweapon",
    icon: WhatshotIcon,
  },
  search_and_destroy: {
    label: "Search & Destroy",
    row: "battle plans",
    icon: GpsFixedIcon,
  },
  low_power: { label: "Low Power", row: "energy", icon: BatteryAlertIcon },
  first_radar: { label: "First Radar", row: "scouting", icon: RadarIcon },
  tech_capture: { label: "Tech Capture", row: "captures", icon: FlagIcon },
  hunted: { label: "Hunted", row: "hunted", icon: CrisisAlertIcon },
  unhunted: { label: "No Longer Hunted", row: "hunted", icon: ShieldIcon },
  player_eliminated: {
    label: "Eliminated",
    row: "eliminations",
    icon: CancelIcon,
  },
} as const satisfies Record<
  TimelineEventType,
  { label: string; row: string; icon: React.ElementType }
>

const EVENT_TYPES = (Object.keys(EVENT_TYPE_BY_KEY) as TimelineEventType[]).map(
  (type) => ({ type, ...EVENT_TYPE_BY_KEY[type] }),
)

const ROW_ORDER = [...new Set(EVENT_TYPES.map((m) => m.row))]

function EventIcon(props: {
  event: TimelineEvent
  end: number
  color: string
}) {
  const { event } = props
  const { label, icon: Icon } = EVENT_TYPE_BY_KEY[event.eventType]
  const cost = event.cost ? ` · $${event.cost}` : ""
  return (
    <Tooltip
      title={`${event.eventName} · ${label} · ${formatClock(event.atMinute)}${cost}`}
      arrow
    >
      <Box
        sx={{
          position: "absolute",
          left: atPercent(event.atMinute, props.end),
          top: "50%",
          transform: "translate(-50%, -50%)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          width: 22,
          height: 22,
          borderRadius: "50%",
          bgcolor: props.color,
          color: "white",
          boxShadow: 1,
        }}
      >
        <Icon sx={{ fontSize: 14 }} />
      </Box>
    </Tooltip>
  )
}

/** Every logged event, one lane per player and kind, on the match timeline's axis. */
export default function EventLanes(props: {
  events: TimelineEvent[]
  playerSummaries: PlayerSummary[]
  end: number
}) {
  // timeline_events.py owns the vocabulary; a type this bundle predates is
  // dropped rather than crashing on a missing icon.
  const events = props.events.filter((e) => e.eventType in EVENT_TYPE_BY_KEY)
  const colors = buildPlayerColorMap(props.playerSummaries, getColorHex)
  const byPlayer = [...Map.groupBy(events, (e) => e.playerName)].sort(
    ([a], [b]) => a.localeCompare(b),
  )
  return (
    <>
      <Stack divider={<Divider sx={{ my: 0.5 }} />} sx={{ mt: 1 }}>
        {byPlayer.map(([player, own]) => {
          const byRow = Map.groupBy(
            own,
            (e) => EVENT_TYPE_BY_KEY[e.eventType].row as string,
          )
          return (
            <Box key={player} sx={{ py: 0.5 }}>
              <Stack
                direction="row"
                spacing={0.75}
                sx={{ alignItems: "center", mb: 0.5 }}
              >
                <PlayerDot color={colors[player] ?? "#888"} size={10} />
                <Typography variant="subtitle2">{player}</Typography>
              </Stack>
              <Stack spacing={0.5}>
                {ROW_ORDER.filter((row) => byRow.has(row)).map((row) => (
                  <Track
                    key={row}
                    height={24}
                    shaded
                    label={
                      <Typography
                        variant="caption"
                        sx={{ color: "text.secondary" }}
                      >
                        {row}
                      </Typography>
                    }
                  >
                    {byRow.get(row)?.map((e, i) => (
                      <EventIcon
                        // biome-ignore lint/suspicious/noArrayIndexKey: events sit at fixed times and the list is rebuilt whole.
                        key={i}
                        event={e}
                        end={props.end}
                        color={colors[player] ?? "#888"}
                      />
                    ))}
                  </Track>
                ))}
              </Stack>
            </Box>
          )
        })}
      </Stack>
      <Stack
        direction="row"
        useFlexGap
        spacing={2}
        sx={{ alignItems: "center", mt: 1.5, flexWrap: "wrap" }}
      >
        {EVENT_TYPES.map(({ type, label, icon: Icon }) => (
          <Stack
            key={type}
            direction="row"
            spacing={0.5}
            sx={{ alignItems: "center" }}
          >
            <Icon sx={{ fontSize: 16, color: "text.secondary" }} />
            <Typography variant="caption">{label}</Typography>
          </Stack>
        ))}
      </Stack>
    </>
  )
}
