import BatteryAlertIcon from "@mui/icons-material/BatteryAlert"
import BoltIcon from "@mui/icons-material/Bolt"
import CancelIcon from "@mui/icons-material/Cancel"
import ConstructionIcon from "@mui/icons-material/Construction"
import CrisisAlertIcon from "@mui/icons-material/CrisisAlert"
import ExpandMoreIcon from "@mui/icons-material/ExpandMore"
import FlagIcon from "@mui/icons-material/Flag"
import GpsFixedIcon from "@mui/icons-material/GpsFixed"
import MovieIcon from "@mui/icons-material/Movie"
import RadarIcon from "@mui/icons-material/Radar"
import ShieldIcon from "@mui/icons-material/Shield"
import StarIcon from "@mui/icons-material/Star"
import UpgradeIcon from "@mui/icons-material/Upgrade"
import WhatshotIcon from "@mui/icons-material/Whatshot"
import { Alert, Tooltip as MuiTooltip, Stack } from "@mui/material"
import Accordion from "@mui/material/Accordion"
import AccordionDetails from "@mui/material/AccordionDetails"
import AccordionSummary from "@mui/material/AccordionSummary"
import Box from "@mui/material/Box"
import Divider from "@mui/material/Divider"
import Paper from "@mui/material/Paper"
import { alpha } from "@mui/material/styles"
import Tab from "@mui/material/Tab"
import Table from "@mui/material/Table"
import TableBody from "@mui/material/TableBody"
import TableCell from "@mui/material/TableCell"
import TableContainer from "@mui/material/TableContainer"
import TableHead from "@mui/material/TableHead"
import TableRow from "@mui/material/TableRow"
import TableSortLabel from "@mui/material/TableSortLabel"
import Tabs from "@mui/material/Tabs"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  LabelList,
  Legend,
  type LegendPayload,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  type TickItem,
  Tooltip,
  type TooltipPayloadEntry,
  XAxis,
  YAxis,
} from "recharts"
import { getMatchDetailsApiDetailsMatchIdGetOptions } from "../../api/@tanstack/react-query.gen"
import type {
  APM,
  BuildOrder,
  BuildOrderEntry,
  FirstBlood,
  KillEventOutput,
  MatchDetails,
  PlayerSummary,
  TimelineEvent,
} from "../../api/types.gen"
import GameMap, { useMapSupplyTotal } from "../../components/Map"
import MatchNarrative from "../../components/MatchNarrative"
import MomentumSparkline, {
  winnerProbSeries,
} from "../../components/MomentumSparkline"
import { queryFallback } from "../../components/QueryState"
import { BRAND_COLOR } from "../../lib/theme"
import {
  buildPlayerColorMap,
  formatCash,
  formatCompact,
  getColorHex,
} from "../../lib/utils"
import AIPredictions from "./AIPredictions"
import ReplayPlayback from "./ReplayPlayback"
import ShowPlayerSummaries from "./Summary"

// recharts' "value" sync needs an exact label match, but the timelines sample
// on different grids (APM is 10s windows), so snap to the nearest point.
function syncToNearestMinute(
  ticks: ReadonlyArray<TickItem>,
  data: { activeLabel?: string | number },
): number {
  const target = Number(data.activeLabel)
  if (!Number.isFinite(target) || ticks.length === 0) return -1
  let best = 0
  for (let i = 1; i < ticks.length; i++) {
    if (
      Math.abs(ticks[i].value - target) < Math.abs(ticks[best].value - target)
    ) {
      best = i
    }
  }
  return best
}

const TIMELINE_CHART_PROPS = {
  margin: { top: 5, right: 10, left: 0, bottom: 5 },
  syncId: "match-timeline",
  syncMethod: syncToNearestMinute,
}
// Fixed width (not "auto") so stacked, synced charts keep their time axes aligned.
const TIMELINE_Y_AXIS_PROPS = { width: 60, tickFormatter: formatCompact }

const formatMinute = (t: unknown) => `${Number(t).toFixed(1)}m`

const byValueDesc = (item: TooltipPayloadEntry) => -(Number(item.value) || 0)

type TimelineRow = { atMinute: number } & Record<string, number>

// stats_data lines are simplified per player, so a row only holds the players
// with a point there. Interpolating the gaps (the same straight line the chart
// draws) keeps every player in the tooltip.
function fillSparseRows(rows: TimelineRow[], players: string[]): TimelineRow[] {
  const filled = rows.map((row) => ({ ...row }))
  for (const p of players) {
    let prev = -1
    filled.forEach((row, i) => {
      if (rows[i][p] === undefined) return
      if (prev >= 0 && i - prev > 1) {
        const a = rows[prev]
        const span = row.atMinute - a.atMinute
        for (let j = prev + 1; j < i; j++) {
          const f = (rows[j].atMinute - a.atMinute) / span
          filled[j][p] = Math.round(a[p] + f * (row[p] - a[p]))
        }
      }
      prev = i
    })
  }
  return filled
}

// Hovering a legend entry dims every other series.
function useLegendHighlight() {
  const [active, setActive] = React.useState<string | null>(null)
  return {
    legendProps: {
      onMouseEnter: (entry: LegendPayload) =>
        setActive(String(entry.dataKey ?? entry.value)),
      onMouseLeave: () => setActive(null),
    },
    opacityFor: (key: string) => (active == null || active === key ? 1 : 0.15),
  }
}

function MoneyChart(props: {
  money: { [key: string]: { [key: string]: number } }
  title: string
  playerSummaries: PlayerSummary[]
  horizontalLines?: number[]
}) {
  // Memoized so a legend hover re-renders only the line opacities.
  const { legendProps, opacityFor } = useLegendHighlight()
  const colors = React.useMemo(
    () => buildPlayerColorMap(props.playerSummaries, getColorHex),
    [props.playerSummaries],
  )
  const series = React.useMemo(() => {
    if (!props.money || Object.keys(props.money).length === 0) return null
    // atMinute must be numeric (the XAxis is type="number") and the rows must
    // be sorted by time — object key order isn't guaranteed (e.g. after a
    // Postgres jsonb round-trip), and unsorted points draw zig-zag lines.
    const data = Object.entries(props.money)
      .map(([atMinute, values]) => ({
        ...values,
        atMinute: Number(atMinute),
      }))
      .sort((a, b) => a.atMinute - b.atMinute)
    const players = [
      ...new Set(data.flatMap((row) => Object.keys(row))),
    ].filter((k) => k !== "atMinute")
    return {
      players,
      data: fillSparseRows(data, players),
      max: Object.values(props.money).reduce(
        (acc, cur) => Math.max(acc, ...Object.values(cur)),
        0,
      ),
      maxTime: data[data.length - 1].atMinute,
    }
  }, [props.money])
  const lines = props.horizontalLines ?? []
  if (series) {
    const { players, data, max, maxTime } = series
    return (
      <>
        <Typography variant="h5">{props.title}</Typography>
        <ResponsiveContainer width="100%" height={300}>
          <LineChart
            title={props.title}
            height={300}
            data={data}
            {...TIMELINE_CHART_PROPS}
          >
            <XAxis
              type="number"
              dataKey="atMinute"
              domain={[0, maxTime]}
              tickFormatter={formatMinute}
              name="minutes"
            />
            <YAxis domain={[0, max]} {...TIMELINE_Y_AXIS_PROPS} />
            <Tooltip labelFormatter={formatMinute} itemSorter={byValueDesc} />
            <Legend {...legendProps} />
            {players.map((n) => (
              <Line
                key={n}
                dataKey={n}
                strokeWidth={2.5}
                stroke={colors[n]}
                strokeOpacity={opacityFor(n)}
                dot={false}
              />
            ))}
            {lines.map((value, i) => (
              <ReferenceLine
                key={value}
                y={value}
                label={{ value: `${i + 2}⭐`, position: "insideLeft" }}
                stroke={BRAND_COLOR}
                strokeDasharray="3 3"
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </>
    )
  } else {
    return <div>{props.title} data unavailable for this replay</div>
  }
}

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

function EventChart(props: {
  timelineEvents: TimelineEvent[]
  playerSummaries: PlayerSummary[]
}) {
  // The backend (timeline_events.py) owns the event_type vocabulary; drop any
  // type this bundle doesn't know yet so a newer backend (or stale bundle)
  // can't crash the chart on EVENT_TYPE_BY_KEY[unknown].
  const events = React.useMemo(
    () => props.timelineEvents.filter((e) => e.eventType in EVENT_TYPE_BY_KEY),
    [props.timelineEvents],
  )
  const colors = buildPlayerColorMap(props.playerSummaries, getColorHex)
  const max = Math.max(0, ...events.map((e) => e.atMinute))
  const grouped = React.useMemo(() => {
    const players = Array.from(new Set(events.map((e) => e.playerName))).sort(
      (a, b) => a.localeCompare(b),
    )
    const byPlayerThenRow = new Map<string, Map<string, TimelineEvent[]>>()
    for (const e of events) {
      const row = EVENT_TYPE_BY_KEY[e.eventType].row
      const rows =
        byPlayerThenRow.get(e.playerName) ?? new Map<string, TimelineEvent[]>()
      const bucket = rows.get(row) ?? []
      bucket.push(e)
      rows.set(row, bucket)
      byPlayerThenRow.set(e.playerName, rows)
    }
    return players.map((player) => {
      const rowMap = byPlayerThenRow.get(player) ?? new Map()
      const lanes = ROW_ORDER.filter(
        (r) => (rowMap.get(r) ?? []).length > 0,
      ).map((r) => ({
        row: r,
        events: (rowMap.get(r) as TimelineEvent[]) ?? [],
      }))
      return { player, lanes }
    })
  }, [events])
  if (events.length === 0) {
    return null
  }
  const tickInterval = max > 30 ? 10 : max > 15 ? 5 : max > 5 ? 2 : 1
  const ticks: number[] = []
  for (let t = 0; t <= max; t += tickInterval) ticks.push(t)
  const LABEL_WIDTH = { xs: 72, sm: 200 }
  const pct = (m: number) => (max > 0 ? (m / max) * 100 : 0)
  return (
    <Paper variant="outlined" sx={{ p: 2, mt: 2 }}>
      <Typography variant="h5" sx={{ mb: 1 }}>
        Event Timeline
      </Typography>
      <Box sx={{ display: "flex", alignItems: "flex-end", mb: 0.5 }}>
        <Box sx={{ width: LABEL_WIDTH, flexShrink: 0 }} />
        <Box
          sx={{
            flex: 1,
            position: "relative",
            height: 20,
            borderBottom: 1,
            borderColor: "divider",
          }}
        >
          {ticks.map((t) => (
            <Box
              key={t}
              sx={{
                position: "absolute",
                left: `${pct(t)}%`,
                transform: "translateX(-50%)",
                bottom: 0,
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  color: "text.secondary",
                }}
              >
                {t}m
              </Typography>
            </Box>
          ))}
        </Box>
      </Box>
      <Stack divider={<Divider sx={{ my: 0.5 }} />}>
        {grouped.map(({ player, lanes }) => {
          const playerColor = colors[player] ?? "#888"
          return (
            <Box key={player} sx={{ py: 0.5 }}>
              <Stack
                direction="row"
                spacing={0.75}
                sx={{
                  alignItems: "center",
                  mb: 0.5,
                }}
              >
                <Box
                  sx={{
                    width: 10,
                    height: 10,
                    borderRadius: "50%",
                    bgcolor: playerColor,
                  }}
                />
                <Typography variant="subtitle2">{player}</Typography>
              </Stack>
              <Stack spacing={0.5}>
                {lanes.map(({ row, events: laneEvents }) => (
                  <Box
                    key={row}
                    sx={{
                      display: "flex",
                      alignItems: "center",
                      minHeight: 24,
                    }}
                  >
                    <Box sx={{ width: LABEL_WIDTH, flexShrink: 0, pr: 1 }}>
                      <Typography
                        variant="caption"
                        sx={{
                          color: "text.secondary",
                        }}
                      >
                        {row}
                      </Typography>
                    </Box>
                    <Box
                      sx={{
                        flex: 1,
                        position: "relative",
                        height: 24,
                        borderRadius: 0.5,
                        bgcolor: "action.hover",
                      }}
                    >
                      {laneEvents.map((e, i) => {
                        const meta = EVENT_TYPE_BY_KEY[e.eventType]
                        const Icon = meta.icon
                        const title = `${e.eventName} · ${meta.label} · ${e.atMinute.toFixed(2)}m${e.cost ? ` · $${e.cost}` : ""}`
                        return (
                          // biome-ignore lint/suspicious/noArrayIndexKey: events are positioned along a fixed timeline and the list is rebuilt whole.
                          <MuiTooltip key={i} title={title} arrow>
                            <Box
                              sx={{
                                position: "absolute",
                                left: `${pct(e.atMinute)}%`,
                                top: "50%",
                                transform: "translate(-50%, -50%)",
                                cursor: "pointer",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                width: 22,
                                height: 22,
                                borderRadius: "50%",
                                bgcolor: playerColor,
                                color: "white",
                                boxShadow: 1,
                                "&:hover": {
                                  transform: "translate(-50%, -50%) scale(1.2)",
                                },
                                transition: "transform 0.1s",
                              }}
                            >
                              <Icon sx={{ fontSize: 14 }} />
                            </Box>
                          </MuiTooltip>
                        )
                      })}
                    </Box>
                  </Box>
                ))}
              </Stack>
            </Box>
          )
        })}
      </Stack>
      <Stack
        direction="row"
        spacing={2}
        sx={{
          alignItems: "center",
          mt: 1.5,
          flexWrap: "wrap",
        }}
      >
        {EVENT_TYPES.map(({ type, label, icon: Icon }) => {
          return (
            <Stack
              key={type}
              direction="row"
              spacing={0.5}
              sx={{
                alignItems: "center",
              }}
            >
              <Box
                sx={{
                  width: 18,
                  height: 18,
                  borderRadius: "50%",
                  bgcolor: "grey.600",
                  color: "white",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <Icon sx={{ fontSize: 12 }} />
              </Box>
              <Typography variant="caption">{label}</Typography>
            </Stack>
          )
        })}
      </Stack>
    </Paper>
  )
}

function ApmChart(props: {
  apmOverTime: { [key: string]: { [key: string]: number } }
  apms: APM[]
  playerSummaries: PlayerSummary[]
}) {
  const { legendProps, opacityFor } = useLegendHighlight()
  const colors = React.useMemo(
    () => buildPlayerColorMap(props.playerSummaries, getColorHex),
    [props.playerSummaries],
  )
  const series = React.useMemo(() => {
    if (Object.keys(props.apmOverTime).length === 0) return null
    const players = Object.keys(Object.values(props.apmOverTime)[0])
    const data: { atMinute: number; [player: string]: number }[] =
      Object.entries(props.apmOverTime)
        .map(([atMinute, values]) => ({
          ...values,
          atMinute: Number(atMinute),
        }))
        .sort((a, b) => a.atMinute - b.atMinute)
    const averageByPlayer = new Map(
      props.apms.map((a) => [a.playerName, a.apm]),
    )
    const seriesMax = data.reduce(
      (acc, row) => Math.max(acc, ...players.map((p) => row[p] ?? 0)),
      0,
    )
    // Include the average lines in the domain, but ignore pathological outliers
    // so a single bad average can't collapse the whole chart (a degenerate
    // active window used to yield averages in the hundreds of millions). Averages
    // can legitimately exceed the per-minute series max, so allow generous slack.
    const saneAverages = Array.from(averageByPlayer.values()).filter(
      (v) => Number.isFinite(v) && v <= seriesMax * 5,
    )
    return {
      players,
      data,
      averageByPlayer,
      max: Math.max(seriesMax, ...saneAverages, 0),
      maxTime: data[data.length - 1].atMinute,
    }
  }, [props.apmOverTime, props.apms])
  if (!series) {
    return <div>APM data not available for this replay</div>
  }
  const { players, data, averageByPlayer, max, maxTime } = series
  return (
    <>
      <Typography variant="h5">
        APM Over Time (10s windows, dotted = match average)
      </Typography>
      <ResponsiveContainer width="100%" height={300}>
        <LineChart data={data} {...TIMELINE_CHART_PROPS}>
          <XAxis
            type="number"
            dataKey="atMinute"
            domain={[0, maxTime]}
            tickFormatter={(t) => `${t.toFixed(0)}m`}
            name="minutes"
          />
          <YAxis domain={[0, max]} {...TIMELINE_Y_AXIS_PROPS} />
          <Tooltip
            labelFormatter={formatMinute}
            formatter={(value) =>
              typeof value === "number" ? value.toFixed(0) : value
            }
            itemSorter={byValueDesc}
          />
          <Legend {...legendProps} />
          {players.map((n) => (
            <Line
              key={n}
              dataKey={n}
              strokeWidth={2}
              stroke={colors[n]}
              strokeOpacity={opacityFor(n)}
              dot={false}
            />
          ))}
          {players.map((n) => {
            const avg = averageByPlayer.get(n)
            if (avg === undefined) return null
            return (
              <ReferenceLine
                key={`avg-${n}`}
                y={avg}
                stroke={colors[n]}
                strokeOpacity={opacityFor(n)}
                strokeDasharray="4 4"
                strokeWidth={1.5}
                ifOverflow="hidden"
                label={{
                  value: `${n} avg ${avg.toFixed(1)}`,
                  position: "right",
                  fill: colors[n],
                  fontSize: 11,
                }}
              />
            )
          })}
        </LineChart>
      </ResponsiveContainer>
    </>
  )
}

function DisplayFirstBlood(props: {
  first_blood?: FirstBlood
  building_first_blood?: FirstBlood
}) {
  if (props.first_blood === undefined) {
    return null
  }
  const msgs = [
    `${props.first_blood.attacker} drew first blood on ${props.first_blood.victim} at ${props.first_blood.atMinute.toFixed(2)} minutes`,
  ]
  if (props.building_first_blood) {
    msgs.push(
      `${props.building_first_blood.attacker} drew first building blood on ${props.building_first_blood.victim} at ${props.building_first_blood.atMinute.toFixed(2)} minutes`,
    )
  }
  return (
    <Stack
      direction={{ xs: "column", md: "row" }}
      spacing={0}
      sx={{
        justifyContent: "space-between",
        alignItems: "stretch",
      }}
    >
      {msgs.map((m) => (
        <Alert key={m} severity="warning" sx={{ width: "100%" }}>
          {m}
        </Alert>
      ))}
    </Stack>
  )
}

interface StyledTableRow {
  player: string
  team: number
  won: boolean
  color: string
  general: string
  xp: number | null
  unitsBuilt: number | null
  buildingsBuilt: number | null
  unitsLost: number | null
  buildingsLost: number | null
  unitsKilled: number | null
  buildingsKilled: number | null
  tech_buildings_captured: number | null
  faction_buildings_captured: number | null
  moneySpent: number | null
  moneyCollected: number | null
  valueDestroyed: number
  valueLost: number
  efficiency: number | null
}

function renderCash(value: number | null | undefined): string {
  if (value == null) {
    return "?"
  }
  return `$${value.toLocaleString("en-US")}`
}

function renderRatio(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "?"
  }
  return value.toFixed(2)
}

const columns: Array<{
  key: keyof StyledTableRow
  label: string
  group: string
  align?: "left" | "right" | "center"
  render?: (value: StyledTableRow[keyof StyledTableRow]) => React.ReactNode
}> = [
  { key: "player", label: "Player", group: "Player" },
  { key: "team", label: "Team", group: "Player" },
  {
    key: "won",
    label: "Won",
    group: "Player",
    render: (value) => (value ? "✅" : "❌"),
  },
  {
    key: "general",
    label: "Side",
    group: "Player",
    render: (v) => {
      const s = String(v ?? "")
      return s.split(" ").length > 1 ? s.split(" ")[1] : s
    },
  },
  { key: "xp", label: "XP", group: "XP" },
  // The group header already says Built/Lost/Killed, so the icon is enough.
  { key: "unitsBuilt", label: "🛻", group: "Built" },
  { key: "buildingsBuilt", label: "🏢", group: "Built" },
  { key: "unitsLost", label: "🛻", group: "Lost" },
  { key: "buildingsLost", label: "🏢", group: "Lost" },
  { key: "unitsKilled", label: "🛻", group: "Killed" },
  { key: "buildingsKilled", label: "🏢", group: "Killed" },
  { key: "tech_buildings_captured", label: "⭐", group: "Captured" },
  { key: "faction_buildings_captured", label: "🏢", group: "Captured" },
  {
    key: "moneySpent",
    label: "Spent",
    group: "Economy",
    align: "right",
    render: (v) => renderCash(v as number | null),
  },
  {
    key: "moneyCollected",
    label: "Collected",
    group: "Economy",
    align: "right",
    render: (v) => renderCash(v as number | null),
  },
  {
    key: "valueDestroyed",
    label: "Destroyed",
    group: "Economy",
    align: "right",
    render: (v) => renderCash(v as number),
  },
  {
    key: "valueLost",
    label: "Lost",
    group: "Economy",
    align: "right",
    render: (v) => renderCash(v as number),
  },
  {
    key: "efficiency",
    label: "Eff.",
    group: "Economy",
    align: "right",
    render: (v) => renderRatio(v as number | null),
  },
]

// Contiguous column groups, in order, for the grouped header row.
const columnGroups: { group: string; span: number }[] = columns.reduce(
  (acc, col) => {
    const last = acc[acc.length - 1]
    if (last && last.group === col.group) last.span += 1
    else acc.push({ group: col.group, span: 1 })
    return acc
  },
  [] as { group: string; span: number }[],
)

type RowValue = StyledTableRow[keyof StyledTableRow]

// Missing stats ("?") sort last in either direction.
function compareRows(
  key: keyof StyledTableRow,
  dir: "asc" | "desc",
): (a: StyledTableRow, b: StyledTableRow) => number {
  const cmp = (x: RowValue, y: RowValue) =>
    typeof x === "string" && typeof y === "string"
      ? x < y
        ? -1
        : x > y
          ? 1
          : 0
      : Number(x) - Number(y)
  return (a, b) => {
    const x = a[key]
    const y = b[key]
    if (x == null || y == null) return (x == null ? 1 : 0) - (y == null ? 1 : 0)
    return dir === "asc" ? cmp(x, y) : cmp(y, x)
  }
}

function GameDetailsTable(props: { matchDetails: MatchDetails }) {
  const [sortBy, setSortBy] =
    React.useState<keyof StyledTableRow>("moneyCollected")
  const [sortDir, setSortDir] = React.useState<"asc" | "desc">("desc")
  const handleSort = (key: keyof StyledTableRow) => {
    if (key === sortBy) {
      setSortDir((d) => (d === "desc" ? "asc" : "desc"))
    } else {
      setSortBy(key)
      setSortDir("desc")
    }
  }

  const data: StyledTableRow[] = React.useMemo(() => {
    const { player_summary: summaries, stats_data: statsData } =
      props.matchDetails
    function extractFromStatsData(key: string, name: string) {
      const d = statsData[key]
      if (d === undefined) {
        return null
      }
      // Pick the value at the latest minute. Object key order isn't guaranteed
      // (e.g. after a Postgres jsonb round-trip), so select by max numeric key
      // rather than trusting the last entry.
      const entries = Object.entries(d)
      if (entries.length === 0) {
        return null
      }
      const last = entries.reduce((a, b) =>
        Number(b[0]) > Number(a[0]) ? b : a,
      )[1]
      if (last === undefined) {
        return null
      }
      return last[name]
    }
    const sumValue = (d: Record<string, { TotalSpent: number }>) =>
      Object.values(d).reduce((acc, o) => acc + o.TotalSpent, 0)
    return summaries.map((s) => {
      const valueDestroyed =
        sumValue(s.UnitsDestroyed ?? {}) + sumValue(s.BuildingsDestroyed ?? {})
      const valueLost =
        sumValue(s.UnitsLost ?? {}) + sumValue(s.BuildingsLost ?? {})
      const moneyCollected = extractFromStatsData("money_earned", s.Name)
      const efficiency =
        moneyCollected && moneyCollected > 0
          ? valueDestroyed / moneyCollected
          : null
      return {
        player: s.Name,
        team: s.Team,
        color: s.Color,
        won: s.Win,
        general: s.Side,
        moneySpent: extractFromStatsData("money_spent", s.Name),
        moneyCollected,
        xp: extractFromStatsData("xp", s.Name),
        unitsBuilt: extractFromStatsData("units_built", s.Name),
        buildingsBuilt: extractFromStatsData("buildings_built", s.Name),
        unitsLost: extractFromStatsData("units_lost", s.Name),
        buildingsLost: extractFromStatsData("buildings_lost", s.Name),
        unitsKilled: extractFromStatsData("units_killed", s.Name),
        buildingsKilled: extractFromStatsData("buildings_killed", s.Name),
        tech_buildings_captured: extractFromStatsData(
          "tech_buildings_captured",
          s.Name,
        ),
        faction_buildings_captured: extractFromStatsData(
          "faction_buildings_captured",
          s.Name,
        ),
        valueDestroyed,
        valueLost,
        efficiency,
      }
    })
  }, [props.matchDetails])

  const sortedData = React.useMemo(
    () => data.toSorted(compareRows(sortBy, sortDir)),
    [data, sortBy, sortDir],
  )

  return (
    <TableContainer component={Paper}>
      <Table
        stickyHeader
        size="small"
        sx={{
          "& .MuiTableCell-root": {
            px: 0.75,
            whiteSpace: "nowrap",
            fontSize: "0.75rem",
          },
        }}
      >
        <TableHead>
          <TableRow>
            {columnGroups.map((g, i) => (
              <TableCell
                key={g.group}
                colSpan={g.span}
                align="center"
                sx={{
                  fontWeight: 700,
                  color: "text.secondary",
                  textTransform: "uppercase",
                  fontSize: "0.62rem !important",
                  letterSpacing: "0.04em",
                  borderLeft: i === 0 ? undefined : "2px solid",
                  borderLeftColor: "divider",
                  bgcolor: "action.hover",
                }}
              >
                {g.group}
              </TableCell>
            ))}
          </TableRow>
          <TableRow>
            {columns.map((column, i) => {
              const groupStart =
                i === 0 || columns[i - 1].group !== column.group
              return (
                <TableCell
                  key={column.key}
                  align={column.align}
                  sx={{
                    borderLeft: groupStart && i !== 0 ? "2px solid" : undefined,
                    borderLeftColor: "divider",
                  }}
                >
                  {/* Otherwise every column reserves room for an arrow it isn't
                      showing, which alone was enough to overflow the table. */}
                  <TableSortLabel
                    hideSortIcon
                    active={column.key === sortBy}
                    direction={column.key === sortBy ? sortDir : "desc"}
                    onClick={() => handleSort(column.key)}
                  >
                    {column.label}
                  </TableSortLabel>
                </TableCell>
              )
            })}
          </TableRow>
        </TableHead>
        <TableBody>
          {sortedData.map((row) => (
            <TableRow
              // Color is unique per player in a match; names aren't (twin CPUs).
              key={`${row.player}-${row.color}`}
              sx={{ backgroundColor: alpha(getColorHex(row.color), 0.3) }}
            >
              {columns.map((column, i) => {
                const groupStart =
                  i === 0 || columns[i - 1].group !== column.group
                return (
                  <TableCell
                    key={column.key}
                    align={column.align}
                    sx={{
                      borderLeft:
                        groupStart && i !== 0 ? "2px solid" : undefined,
                      borderLeftColor: "divider",
                    }}
                  >
                    {column.render
                      ? column.render(row[column.key])
                      : row[column.key]}
                  </TableCell>
                )
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function MoneyCharts(props: { details: MatchDetails }) {
  return (
    <>
      <MoneyChart
        title="Money"
        money={props.details.stats_data.money}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="$ Earned"
        money={props.details.stats_data.money_earned}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="$ spent"
        money={props.details.stats_data.money_spent}
        playerSummaries={props.details.player_summary}
      />
    </>
  )
}

function XpCharts(props: { details: MatchDetails }) {
  return (
    <MoneyChart
      title="XP"
      money={props.details.stats_data.xp}
      playerSummaries={props.details.player_summary}
      horizontalLines={[800, 1500, 2500, 5000]}
    />
  )
}

function UnitCharts(props: { details: MatchDetails }) {
  return (
    <>
      <MoneyChart
        title="Units Killed"
        money={props.details.stats_data.units_killed}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="Units Built"
        money={props.details.stats_data.units_built}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="Units Lost"
        money={props.details.stats_data.units_lost}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="Buildings Killed"
        money={props.details.stats_data.buildings_killed}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="Buildings Built"
        money={props.details.stats_data.buildings_built}
        playerSummaries={props.details.player_summary}
      />
      <MoneyChart
        title="Buildings Lost"
        money={props.details.stats_data.buildings_lost}
        playerSummaries={props.details.player_summary}
      />
    </>
  )
}

function DetailedGraphs(props: { details: MatchDetails }) {
  const details = props.details
  return (
    <Paper>
      <ApmChart
        apmOverTime={details.apmOverTime ?? {}}
        apms={details.apms}
        playerSummaries={details.player_summary}
      />
      <Divider />
      <MoneyCharts details={details} />
      <XpCharts details={details} />
      <UnitCharts details={details} />
    </Paper>
  )
}

function KillMap(props: {
  killEvents: KillEventOutput[]
  playerSummaries: PlayerSummary[]
  mapName: string
}) {
  const colors = React.useMemo(
    () => buildPlayerColorMap(props.playerSummaries, getColorHex),
    [props.playerSummaries],
  )
  const eventDots = React.useMemo(
    () =>
      props.killEvents.map((e) => ({
        x: e.x,
        y: e.y,
        color: colors[e.killerPlayer] ?? "#888",
        tooltip: `${e.killerPlayer} killed ${e.victimPlayer} (${e.killer} → ${e.victim}) @ ${e.atMinute.toFixed(2)}m`,
      })),
    [props.killEvents, colors],
  )
  if (props.killEvents.length === 0) {
    return <Typography>No kill event data for this replay</Typography>
  }
  return (
    <Box sx={{ maxWidth: { xs: "100%", md: "60%" } }}>
      <GameMap mapname={props.mapName} eventDots={eventDots} />
      <Stack direction="row" spacing={2} sx={{ mt: 1, flexWrap: "wrap" }}>
        {props.playerSummaries.map((ps) => (
          <Stack
            // Color is unique per player in a match; names aren't (twin CPUs).
            key={`${ps.Name}-${ps.Color}`}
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
                borderRadius: "50%",
                bgcolor: getColorHex(ps.Color),
                flexShrink: 0,
              }}
            />
            <Typography variant="caption">{ps.Name}</Typography>
          </Stack>
        ))}
      </Stack>
    </Box>
  )
}

const ACADEMY_ROWS: {
  key: keyof NonNullable<PlayerSummary["Academy"]>

  label: string
}[] = [
  { key: "supplyCentersBuilt", label: "Supply Centers Built" },
  { key: "secondaryIncomeUnitsBuilt", label: "Secondary Income Units" },
  { key: "gatherersBuilt", label: "Gatherers Built" },
  { key: "peonsBuilt", label: "Peons Built" },
  { key: "salvageCollected", label: "Salvage Collected" },
  { key: "structuresCaptured", label: "Structures Captured" },
  { key: "structuresGarrisoned", label: "Structures Garrisoned" },
  { key: "clearedGarrisonedBuildings", label: "Buildings Cleared" },
  { key: "minesCleared", label: "Mines Cleared" },
  { key: "vehiclesDisguised", label: "Vehicles Disguised" },
  { key: "upgradesPurchased", label: "Upgrades Purchased" },
  { key: "heroesBuilt", label: "Heroes Built" },
  { key: "firestormsCreated", label: "Firestorms Created" },
  { key: "specialPowersUsed", label: "Special Powers Used" },
  { key: "generalsPointsSpent", label: "Generals Points Spent" },
  { key: "controlGroupsUsed", label: "Control Groups Used" },
  {
    key: "doubleClickAttackMoveOrdersGiven",
    label: "Double-Click Attack-Moves",
  },
  { key: "guardAbilityUsedCount", label: "Guard Ability Uses" },
]

function AcademyTable(props: { playerSummaries: PlayerSummary[] }) {
  const players = props.playerSummaries
  const anyData = players.some((p) => p.Academy != null)
  if (!anyData) {
    return <Typography>No academy stats available for this replay.</Typography>
  }
  return (
    <TableContainer component={Paper}>
      <Table size="small">
        <TableHead>
          <TableRow>
            <TableCell>Stat</TableCell>
            {players.map((p) => (
              // Color is unique per player in a match; names aren't (twin CPUs).
              <TableCell key={`${p.Name}-${p.Color}`} align="right">
                <Stack
                  direction="row"
                  spacing={0.5}
                  sx={{
                    alignItems: "center",
                    justifyContent: "flex-end",
                  }}
                >
                  <Box
                    sx={{
                      width: 10,
                      height: 10,
                      borderRadius: "50%",
                      bgcolor: getColorHex(p.Color),
                      flexShrink: 0,
                    }}
                  />
                  <span>{p.Name}</span>
                </Stack>
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {ACADEMY_ROWS.map((row) => (
            <TableRow key={row.key}>
              <TableCell>{row.label}</TableCell>
              {players.map((p) => (
                <TableCell key={`${p.Name}-${p.Color}`} align="right">
                  {p.Academy ? p.Academy[row.key].toLocaleString() : "—"}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function fmtMinSec(min: number): string {
  const totalSec = Math.max(0, Math.round(min * 60))
  const m = Math.floor(totalSec / 60)
  const s = totalSec % 60
  return `${m}:${s.toString().padStart(2, "0")}`
}

function BuildOrderColumn(props: {
  title: string
  entries: BuildOrderEntry[]
}) {
  return (
    <Box sx={{ minWidth: 180 }}>
      <Typography variant="subtitle2">{props.title}</Typography>
      {props.entries.length === 0 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }}>
          —
        </Typography>
      ) : (
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: "auto 1fr",
            columnGap: 1.5,
            rowGap: 0.25,
            fontFamily: "monospace",
            fontSize: "0.875rem",
            alignItems: "baseline",
          }}
        >
          {props.entries.map((e, i) => {
            const count = e.count ?? 1
            const isRun = count > 1 && e.endMinute != null
            // Collapsed run → show the span (start–end); single build → one time.
            const when = isRun
              ? `${fmtMinSec(e.atMinute)}–${fmtMinSec(e.endMinute as number)}`
              : fmtMinSec(e.atMinute)
            // Economy/non-combat builds (workers, dozers, supply) are dimmed.
            const dim = e.isEconomy ? 0.5 : 1
            return (
              // biome-ignore lint/suspicious/noArrayIndexKey: same ordered event list as above, rendered as rows.
              <React.Fragment key={i}>
                <Box
                  sx={{
                    color: "text.secondary",
                    textAlign: "right",
                    opacity: dim,
                  }}
                >
                  {when}
                </Box>
                <Box sx={{ opacity: dim }}>
                  {e.name}
                  {count > 1 && (
                    <Box
                      component="span"
                      sx={{ color: "text.secondary", ml: 0.5 }}
                    >
                      &times;{count}
                    </Box>
                  )}
                </Box>
              </React.Fragment>
            )
          })}
        </Box>
      )}
    </Box>
  )
}

function BuildOrderTab(props: {
  buildOrders: { [name: string]: BuildOrder }
  playerSummaries: PlayerSummary[]
}) {
  const players = props.playerSummaries.filter(
    (p) => props.buildOrders[p.Name] !== undefined,
  )
  if (players.length === 0) {
    return (
      <Typography>No build order data available for this replay.</Typography>
    )
  }
  return (
    <Stack
      direction="row"
      spacing={3}
      sx={{ flexWrap: "wrap", alignItems: "flex-start" }}
    >
      {players.map((p) => {
        const order = props.buildOrders[p.Name]
        return (
          // Color is unique per player in a match; names aren't (twin CPUs).
          <Paper key={`${p.Name}-${p.Color}`} sx={{ p: 2, mb: 2 }}>
            <Stack
              direction="row"
              spacing={1}
              sx={{
                alignItems: "center",
                mb: 1,
              }}
            >
              <Box
                sx={{
                  width: 12,
                  height: 12,
                  borderRadius: "50%",
                  bgcolor: getColorHex(p.Color),
                  flexShrink: 0,
                }}
              />
              <Typography variant="h6">{p.Name}</Typography>
              <Typography variant="caption" sx={{ color: "text.secondary" }}>
                ({p.Side})
              </Typography>
            </Stack>
            <Stack
              direction="row"
              spacing={3}
              useFlexGap
              sx={{ flexWrap: "wrap", rowGap: 2 }}
            >
              <BuildOrderColumn title="Buildings" entries={order.buildings} />
              <BuildOrderColumn title="Units" entries={order.units} />
              <BuildOrderColumn title="Upgrades" entries={order.upgrades} />
            </Stack>
          </Paper>
        )
      })}
    </Stack>
  )
}

// details.incomeBySource is only populated when cncstats supplied the
// breakdown for this replay (newer replay versions only), and it is sparse:
// an all-zero source and a player who never earned from a source are omitted
// (absent means zero), and each player has rows only at their own simplified
// points (see MatchDetails.income_by_source in radarvan/api_types/details.py).
type IncomeBySource = NonNullable<MatchDetails["incomeBySource"]>

// Fixed label/color per known source so a source keeps its identity across
// every player's chart regardless of which sources are active. Sources the
// backend sends that aren't listed here (theft, other, anything cncstats
// adds later) fold into a single gray "Other" band. This is also the stacking
// order, which stats_extraction._INCOME_STACK_ORDER must match: the server
// bounds the error of these stacked edges.
const KNOWN_INCOME_SOURCES: { key: string; label: string; color: string }[] = [
  { key: "supply", label: "Supply", color: "#2a78d6" },
  { key: "oil_derrick", label: "Oil Derrick", color: "#1baf7a" },
  { key: "black_market", label: "Black Market", color: "#eda100" },
  { key: "hacker", label: "Hacker", color: "#008300" },
  { key: "crate", label: "Crate", color: "#4a3aa7" },
  { key: "salvage", label: "Salvage", color: "#e34948" },
  { key: "bounty", label: "Bounty", color: "#e87ba4" },
  { key: "supply_drop", label: "Supply Drop", color: "#eb6834" },
]
const KNOWN_INCOME_KEYS = new Set(KNOWN_INCOME_SOURCES.map((s) => s.key))
const INCOME_OTHER_COLOR = "#898781"
const INCOME_OTHER_LABEL = "Other"

function incomeSourceColor(key: string): string {
  return (
    KNOWN_INCOME_SOURCES.find((s) => s.key === key)?.color ?? INCOME_OTHER_COLOR
  )
}

// Minutes with a row for `playerName` (every player when omitted). A player's
// rows carry all of their sources, so their own minutes are the points to draw;
// another player's minutes would turn this player's slopes into steps.
function incomeMinutes(income: IncomeBySource, playerName?: string): number[] {
  const all = new Set<number>()
  for (const series of Object.values(income)) {
    for (const [m, byPlayer] of Object.entries(series)) {
      if (playerName == null || playerName in byPlayer) all.add(Number(m))
    }
  }
  return [...all].sort((a, b) => a - b)
}

function playerHasIncomeFrom(
  series: IncomeBySource[string] | undefined,
  playerName: string,
): boolean {
  return Object.values(series ?? {}).some(
    (byPlayer) => (byPlayer[playerName] ?? 0) !== 0,
  )
}

// Gates both the "Income by Source" and "Econ" tabs (only present when
// cncstats supplied the breakdown for this replay).
function hasIncomeBySourceData(details: MatchDetails): boolean {
  return Object.keys(details.incomeBySource ?? {}).length > 0
}

function PlayerIncomeChart(props: {
  playerName: string
  income: IncomeBySource
  yMax: number
}) {
  const { playerName, income, yMax } = props
  const { sources, otherKeys, data, maxTime } = React.useMemo(() => {
    const minutes = incomeMinutes(income, playerName)
    // Sources this player never earned from are dropped from their chart (no
    // flat zero bands); the source->color mapping stays fixed match-wide.
    const sources = KNOWN_INCOME_SOURCES.filter((s) =>
      playerHasIncomeFrom(income[s.key], playerName),
    )
    const otherKeys = Object.keys(income).filter(
      (k) =>
        !KNOWN_INCOME_KEYS.has(k) && playerHasIncomeFrom(income[k], playerName),
    )
    // Every source is present on each of the player's rows; carrying forward
    // only covers a source missing from one (absent means unchanged).
    const last: Record<string, number> = {}
    const data = minutes.map((m) => {
      const row: Record<string, number> = { atMinute: m }
      for (const s of sources) {
        const v = income[s.key]?.[m]?.[playerName]
        if (v !== undefined) last[s.key] = v
        row[s.label] = last[s.key] ?? 0
      }
      let otherSum = 0
      for (const k of otherKeys) {
        const v = income[k]?.[m]?.[playerName]
        if (v !== undefined) last[k] = v
        otherSum += last[k] ?? 0
      }
      if (otherKeys.length > 0) {
        row[INCOME_OTHER_LABEL] = otherSum
      }
      return row
    })
    const maxTime = minutes.length > 0 ? minutes[minutes.length - 1] : 0
    return { sources, otherKeys, data, maxTime }
  }, [playerName, income])
  if (sources.length === 0 && otherKeys.length === 0) {
    return null
  }
  return (
    <>
      <Typography variant="h6">{playerName}</Typography>
      <ResponsiveContainer width="100%" height={260}>
        <AreaChart data={data} {...TIMELINE_CHART_PROPS}>
          <XAxis
            type="number"
            dataKey="atMinute"
            domain={[0, maxTime]}
            tickFormatter={formatMinute}
            name="minutes"
          />
          <YAxis domain={[0, yMax]} {...TIMELINE_Y_AXIS_PROPS} />
          <Tooltip labelFormatter={formatMinute} />
          <Legend />
          {sources.map((s) => (
            <Area
              key={s.key}
              type="linear"
              dataKey={s.label}
              stackId="income"
              stroke={s.color}
              fill={s.color}
            />
          ))}
          {otherKeys.length > 0 && (
            <Area
              type="linear"
              dataKey={INCOME_OTHER_LABEL}
              stackId="income"
              stroke={INCOME_OTHER_COLOR}
              fill={INCOME_OTHER_COLOR}
            />
          )}
          <ReferenceLine
            y={yMax}
            label={{ value: "highest $ collected", position: "insideTopRight" }}
            stroke={BRAND_COLOR}
            strokeDasharray="3 3"
          />
        </AreaChart>
      </ResponsiveContainer>
    </>
  )
}

function IncomeBySourceTab(props: { details: MatchDetails }) {
  const income = props.details.incomeBySource ?? {}
  const mapSupplyTotal = useMapSupplyTotal(props.details.mapName ?? "")
  if (!hasIncomeBySourceData(props.details)) {
    return <Typography>No income-by-source data for this replay</Typography>
  }
  // Common y-axis ceiling: the highest "$ Collected" of any player - the
  // final cumulative money_earned the API already ships per player (same
  // figure as the GameDetailsTable column) - so every chart is on the same
  // scale and directly comparable.
  const yMax = Math.max(
    0,
    ...Object.values(props.details.player_money_collected ?? {}),
  )
  return (
    <>
      {!!mapSupplyTotal && (
        <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>
          Total map supply: {formatCash(mapSupplyTotal)}
        </Typography>
      )}
      {props.details.player_summary.map((ps) => (
        <PlayerIncomeChart
          // Color is unique per player in a match; names aren't (twin CPUs).
          key={`${ps.Name}-${ps.Color}`}
          playerName={ps.Name}
          income={income}
          yMax={yMax}
        />
      ))}
    </>
  )
}

// Three broad economy categories from the same income_by_source breakdown,
// using only the final (last snapshot) cumulative value per player - a
// simple totals comparison rather than the time-series detail of the
// "Income by Source" tab. Supplies/Oil colors are looked up from
// KNOWN_INCOME_SOURCES (not re-declared) so the two tabs can't drift apart.
const SUPPLY_INCOME_KEYS = ["supply", "crate"]
const OIL_INCOME_KEY = "oil_derrick"
const SECONDARY_ECONOMY_LABEL = "Secondary Economy"
const SECONDARY_ECONOMY_COLOR = "#eda100" // yellow - a composite bucket, not a single known source

function econCategories(
  secondaryKeys: string[],
): { label: string; keys: string[]; color: string }[] {
  return [
    {
      label: "Supplies",
      keys: SUPPLY_INCOME_KEYS,
      color: incomeSourceColor("supply"),
    },
    {
      label: "Oil Derricks",
      keys: [OIL_INCOME_KEY],
      color: incomeSourceColor("oil_derrick"),
    },
    {
      label: SECONDARY_ECONOMY_LABEL,
      keys: secondaryKeys,
      color: SECONDARY_ECONOMY_COLOR,
    },
  ]
}

// Final cumulative value for one player, summed across `keys`, carrying each
// key's last-known value forward over the minute grid - correct even for a
// player whose series ends early (left/disconnected before the last snapshot).
function finalValueForPlayer(
  income: IncomeBySource,
  keys: string[],
  playerName: string,
  minutes: number[],
): number {
  const last: Record<string, number> = {}
  for (const m of minutes) {
    for (const k of keys) {
      const v = income[k]?.[m]?.[playerName]
      if (v !== undefined) last[k] = v
    }
  }
  return keys.reduce((sum, k) => sum + (last[k] ?? 0), 0)
}

const UNCOLLECTED_COLOR = "#9e9e9e"

// Bar height is the actual $ value collected; each bar is additionally
// labeled with that player's share either of the map's total available
// supply cash (`totalOverride`, when known - see mapparse's `supply` data)
// or, absent that, of what these players collected between them this match.
function PercentOfTotalChart(props: {
  title: string
  rows: { name: string; [key: string]: string | number }[]
  field: string
  colors: Record<string, string>
  totalOverride?: number
  // When set (and totalOverride leaves a positive remainder), adds a synthetic
  // bar for total - sum(collected) - e.g. supply cash still unclaimed on the map.
  remainderLabel?: string
}) {
  const rowSum = props.rows.reduce((sum, r) => sum + Number(r[props.field]), 0)
  const total = props.totalOverride ?? rowSum
  const data = props.rows
    .map((r) => {
      const value = Number(r[props.field])
      return {
        name: r.name,
        value,
        percentLabel:
          total > 0 ? `${((100 * value) / total).toFixed(1)}%` : "-",
      }
    })
    .sort((a, b) => b.value - a.value)
  const remainder = props.totalOverride !== undefined ? total - rowSum : 0
  if (props.remainderLabel && remainder > 0) {
    data.push({
      name: props.remainderLabel,
      value: remainder,
      percentLabel: `${((100 * remainder) / total).toFixed(1)}%`,
    })
  }
  return (
    <>
      <Typography variant="h6">{props.title}</Typography>
      <ResponsiveContainer width="100%" height={260}>
        <BarChart
          data={data}
          layout="horizontal"
          margin={{ top: 20, right: 10, left: 15, bottom: 5 }}
        >
          <Bar dataKey="value">
            <LabelList dataKey="percentLabel" position="top" />
            {data.map((d) => (
              <Cell
                key={d.name}
                fill={props.colors[d.name] ?? UNCOLLECTED_COLOR}
              />
            ))}
          </Bar>
          <XAxis dataKey="name" />
          <YAxis
            label={{
              value: "$ collected",
              position: "insideLeft",
              offset: -5,
              angle: -90,
            }}
          />
          <Tooltip
            formatter={(v, _name, item) => [
              `${v} (${item.payload.percentLabel} of ${
                props.totalOverride !== undefined
                  ? "map's total supply"
                  : "collected this match"
              })`,
              "$ collected",
            ]}
            cursor={false}
          />
        </BarChart>
      </ResponsiveContainer>
    </>
  )
}

function EconTab(props: { details: MatchDetails }) {
  const income = props.details.incomeBySource ?? {}
  const minutes = React.useMemo(() => incomeMinutes(income), [income])
  const mapSupplyTotal = useMapSupplyTotal(props.details.mapName ?? "")
  const secondaryKeys = React.useMemo(
    () =>
      Object.keys(income).filter(
        (k) => !SUPPLY_INCOME_KEYS.includes(k) && k !== OIL_INCOME_KEY,
      ),
    [income],
  )
  const categories = React.useMemo(
    () => econCategories(secondaryKeys),
    [secondaryKeys],
  )
  const colors = buildPlayerColorMap(props.details.player_summary, getColorHex)
  const data = React.useMemo(
    () =>
      props.details.player_summary.map((ps) => {
        const row: { name: string; [key: string]: string | number } = {
          name: ps.Name,
        }
        for (const c of categories) {
          row[c.label] = finalValueForPlayer(income, c.keys, ps.Name, minutes)
        }
        return row
      }),
    [props.details.player_summary, income, minutes, categories],
  )
  if (!hasIncomeBySourceData(props.details)) {
    return <Typography>No econ data for this replay</Typography>
  }
  return (
    <>
      {!!mapSupplyTotal && (
        <Typography variant="body2" sx={{ color: "text.secondary", mb: 1 }}>
          Total map supply: {formatCash(mapSupplyTotal)}
        </Typography>
      )}
      <ResponsiveContainer width="100%" height={400}>
        <BarChart
          data={data}
          layout="horizontal"
          margin={{ top: 5, right: 10, left: 15, bottom: 5 }}
        >
          {categories.map((c) => (
            <Bar
              key={c.label}
              dataKey={c.label}
              stackId="econ"
              fill={c.color}
            />
          ))}
          <XAxis dataKey="name" />
          <YAxis
            label={{
              value: "$ collected",
              position: "insideLeft",
              offset: -5,
              angle: -90,
            }}
          />
          <Tooltip />
          <Legend />
        </BarChart>
      </ResponsiveContainer>
      <Divider />
      {categories.map((c) => {
        const totalOverride =
          c.label === "Supplies" && mapSupplyTotal ? mapSupplyTotal : undefined
        return (
          <PercentOfTotalChart
            key={c.label}
            title={`${c.label} - % of ${totalOverride ? "map's total supply" : "collected this match"}`}
            rows={data}
            field={c.label}
            colors={colors}
            totalOverride={totalOverride}
            remainderLabel={totalOverride ? "Uncollected" : undefined}
          />
        )
      })}
    </>
  )
}

type Displays =
  | "Player Unit and spending breakdown"
  | "Event Chart"
  | "Detailed Graphs"
  | "Income by Source"
  | "Econ"
  | "Kill Map"
  | "Replay"
  | "AI"
  | "Academy"
  | "Build Order"

// The tab strip's labels. The `Displays` string stays the switch key below;
// only the rendered label is shortened, because a tab has to fit in a row of
// ten and "Player Unit and spending breakdown" is a sentence.
const DISPLAY_LABELS: Partial<Record<Displays, React.ReactNode>> = {
  "Player Unit and spending breakdown": "Units & Spending",
  AI: "🤖 AI",
  Replay: (
    <Stack
      direction="row"
      spacing={0.5}
      sx={{
        alignItems: "center",
      }}
    >
      <MovieIcon fontSize="small" />
      <span>Replay</span>
    </Stack>
  ),
}

/**
 * The detail views, as a tab strip with the first one already open.
 *
 * This was ten unselected toggle buttons over an empty panel: expanding a match
 * showed a wall of options and nothing to read, so the reader had to guess
 * which button held what they came for. A tab strip says the same thing but
 * arrives already showing something, and scrolls rather than wrapping to three
 * ragged rows on a narrow window.
 */
function DetailViewSelector(props: {
  selectedDisplay: Displays
  choices: Displays[]
  onChange: (display: Displays) => void
  details: MatchDetails
}) {
  const handleChange = React.useCallback(
    (_: React.SyntheticEvent, v: Displays) => props.onChange(v),
    [props.onChange],
  )
  return (
    <>
      <Tabs
        value={props.selectedDisplay}
        onChange={handleChange}
        variant="scrollable"
        scrollButtons="auto"
        allowScrollButtonsMobile
        sx={{ borderBottom: 1, borderColor: "divider", mb: 1.5 }}
      >
        {props.choices.map((v) => (
          <Tab key={v} value={v} label={DISPLAY_LABELS[v] ?? v} />
        ))}
      </Tabs>
      {props.selectedDisplay === "Player Unit and spending breakdown" && (
        <ShowPlayerSummaries
          playerSummaries={props.details.player_summary}
          killEvents={props.details.killEvents ?? []}
        />
      )}
      {props.selectedDisplay === "Event Chart" && (
        <EventChart
          timelineEvents={props.details.timelineEvents ?? []}
          playerSummaries={props.details.player_summary}
        />
      )}
      {props.selectedDisplay === "Detailed Graphs" && (
        <DetailedGraphs details={props.details} />
      )}
      {props.selectedDisplay === "Income by Source" && (
        <IncomeBySourceTab details={props.details} />
      )}
      {props.selectedDisplay === "Econ" && <EconTab details={props.details} />}
      {props.selectedDisplay === "Kill Map" && (
        <KillMap
          killEvents={props.details.killEvents ?? []}
          playerSummaries={props.details.player_summary}
          mapName={props.details.mapName ?? ""}
        />
      )}
      {props.selectedDisplay === "Replay" && (
        <ReplayPlayback
          mapName={props.details.mapName ?? ""}
          mapEvents={props.details.mapEvents ?? []}
          killEvents={props.details.killEvents ?? []}
          playerSummaries={props.details.player_summary}
        />
      )}
      {props.selectedDisplay === "AI" && (
        <AIPredictions
          matchId={props.details.matchId}
          winProbOverTime={props.details.winProbOverTime}
        />
      )}
      {props.selectedDisplay === "Academy" && (
        <AcademyTable playerSummaries={props.details.player_summary} />
      )}
      {props.selectedDisplay === "Build Order" && (
        <BuildOrderTab
          buildOrders={props.details.buildOrders ?? {}}
          playerSummaries={props.details.player_summary}
        />
      )}
    </>
  )
}

export default function ShowMatchDetails(props: { id: number }) {
  // Not `null`: a tab strip is always on something, and the panel that opens
  // with the match is the one most people are here for.
  const [selectedDisplay, setSelectedDisplay] = React.useState<Displays>(
    "Player Unit and spending breakdown",
  )
  // Keyed on the match id, so switching matches shows the new match's details
  // rather than leaving the previous one's charts on screen under the new id —
  // and a response that lands after the id moved on belongs to its own key.
  const query = useQuery(
    getMatchDetailsApiDetailsMatchIdGetOptions({
      path: { match_id: props.id },
    }),
  )

  const fallback = queryFallback(query, `match #${props.id}`)
  if (fallback) return fallback
  const details = query.data as MatchDetails
  const choices: Displays[] = [
    "Player Unit and spending breakdown",
    "Event Chart",
    "Detailed Graphs",
    ...(hasIncomeBySourceData(details)
      ? (["Income by Source", "Econ"] as const)
      : []),
    "Kill Map",
    "Replay",
    "AI",
    "Academy",
    "Build Order",
  ]
  const momentum = details.winProbOverTime
    ? winnerProbSeries(details.winProbOverTime)
    : null

  return (
    <Paper>
      <Divider />
      {/* The deterministic retelling of the match (radarvan/match_narrative.py):
          every beat is a fact from the parsed replay, no model call involved.
          Collapsible because it repeats a few things the charts below also
          show, open by default because it is the fastest way to find out what
          actually happened in a game. */}
      <Accordion defaultExpanded disableGutters elevation={0}>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              width: "100%",
              mr: 1,
            }}
          >
            <Typography sx={{ fontWeight: 600 }}>What happened</Typography>
            {momentum && <MomentumSparkline points={momentum} />}
          </Box>
        </AccordionSummary>
        <AccordionDetails>
          <MatchNarrative matchId={props.id} showHeadline={false} />
        </AccordionDetails>
      </Accordion>
      <DisplayFirstBlood
        first_blood={details.first_blood ?? undefined}
        building_first_blood={details.building_first_blood ?? undefined}
      />
      <GameDetailsTable matchDetails={details} />
      <DetailViewSelector
        selectedDisplay={selectedDisplay}
        choices={choices}
        onChange={setSelectedDisplay}
        details={details}
      />
    </Paper>
  )
}
