import HistoryIcon from "@mui/icons-material/History"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Stack from "@mui/material/Stack"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import {
  getDatesApiDatesGetOptions,
  getMatchesByDateApiMatchesByDateDateGetOptions,
  getPlayerTeamGameCountsApiPlayerGameCountsTeamGetOptions,
} from "../../api/@tanstack/react-query.gen"
import { PlayerEnum } from "../../api/types.gen"
import { PlayerDot } from "../../components/PlayerChip"
import { usePlayerPalette } from "../../lib/PlayerColorsContext"
import { isCompetitor } from "../../lib/utils"
import { isKnownPlayer } from "./roster"
import Section from "./Section"

const REGULARS = 12
const EVERYONE = Object.values(PlayerEnum)

function RosterChip(props: {
  name: PlayerEnum
  selected: boolean
  onToggle: (name: PlayerEnum) => void
}) {
  const palette = usePlayerPalette(props.name)
  return (
    <Chip
      icon={<PlayerDot color={palette.dot} size={11} />}
      label={props.name}
      onClick={() => props.onToggle(props.name)}
      aria-pressed={props.selected}
      variant={props.selected ? "filled" : "outlined"}
      sx={{
        fontWeight: 600,
        "& .MuiChip-icon": { ml: 1, mr: -0.25 },
        ...(props.selected
          ? {
              bgcolor: palette.tint,
              color: palette.ink,
              border: `1px solid ${palette.dot}`,
              "&&:hover, &&:focus-visible": { bgcolor: palette.tintStrong },
            }
          : { color: "text.secondary" }),
      }}
    />
  )
}

/** Who played the latest team game; nights often end on a free-for-all with an AI. */
function useLastLineup(): PlayerEnum[] {
  const query = { exclude_dev: true }
  const { data: dates } = useQuery(getDatesApiDatesGetOptions({ query }))
  // Date keys are ISO dates, so the greatest string is the latest night.
  const latest = Object.keys(dates ?? {})
    .sort()
    .at(-1)
  const { data } = useQuery({
    ...getMatchesByDateApiMatchesByDateDateGetOptions({
      path: { date: new Date(latest ?? 0) },
      query,
    }),
    enabled: latest !== undefined,
  })
  // Newest first.
  const matches = data?.matches ?? []
  const last = matches.find((m) => m.composition?.isTeamGame) ?? matches[0]
  return (last?.players ?? [])
    .filter(isCompetitor)
    .map((p) => p.name.replaceAll(" ", ""))
    .filter(isKnownPlayer)
}

export default function RosterSection(props: {
  roster: PlayerEnum[]
  onChange: (roster: PlayerEnum[]) => void
}) {
  const { roster, onChange } = props
  const [showAll, setShowAll] = React.useState(false)
  const lastLineup = useLastLineup()
  const { data: counts } = useQuery(
    getPlayerTeamGameCountsApiPlayerGameCountsTeamGetOptions(),
  )

  const byGames = (counts ?? []).map((c) => c.name).filter(isKnownPlayer)
  const ordered = [...new Set([...byGames, ...EVERYONE])]
  const listed = ordered.filter(
    (name, i) => showAll || i < REGULARS || roster.includes(name),
  )
  const toggle = (name: PlayerEnum) =>
    onChange(
      roster.includes(name)
        ? roster.filter((n) => n !== name)
        : [...roster, name],
    )

  return (
    <Section
      title={
        roster.length > 0
          ? `Who's playing (${roster.length})`
          : "Who's playing?"
      }
      hint="Everything below follows from this list. Add an AI if one is filling in."
    >
      <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: "wrap" }}>
        {listed.map((name) => (
          <RosterChip
            key={name}
            name={name}
            selected={roster.includes(name)}
            onToggle={toggle}
          />
        ))}
      </Stack>
      <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: "wrap" }}>
        {lastLineup.length > 0 && (
          <Button
            size="small"
            variant="outlined"
            startIcon={<HistoryIcon />}
            onClick={() => onChange(lastLineup)}
          >
            Same as last team game
          </Button>
        )}
        <Button size="small" onClick={() => setShowAll(!showAll)}>
          {showAll ? "Regulars only" : "Everyone"}
        </Button>
        {roster.length > 0 && (
          <Button size="small" onClick={() => onChange([])}>
            Clear
          </Button>
        )}
      </Stack>
    </Section>
  )
}
