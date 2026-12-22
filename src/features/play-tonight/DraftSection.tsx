import CasinoIcon from "@mui/icons-material/Casino"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import { useMutation } from "@tanstack/react-query"
import { randomizeDraftApiDraftRandomizePost } from "../../api/sdk.gen"
import type { DraftAssignment, PlayerEnum } from "../../api/types.gen"
import DisplayGeneral from "../../components/Generals"
import GameMap from "../../components/Map"
import { PlayerChip } from "../../components/PlayerChip"
import { toGeneralName } from "../../lib/general_utils"
import { useErrorSnackbar } from "../../lib/useErrorSnackbar"
import type { Teams } from "./roster"
import Section from "./Section"

function byTeam(assignments: DraftAssignment[]): [number, DraftAssignment[]][] {
  const teams = new Map<number, DraftAssignment[]>()
  for (const a of assignments) {
    teams.set(a.team, [...(teams.get(a.team) ?? []), a])
  }
  return [...teams].sort(([a], [b]) => a - b)
}

/** Remount (via `key`) when the map or teams change: the result belongs to one setup. */
export default function DraftSection(props: {
  roster: PlayerEnum[]
  teams: Teams | null
  map: string | null
}) {
  const { roster, teams, map } = props
  const { showError, errorSnackbar } = useErrorSnackbar()
  const sides = teams ?? roster.map((name) => [name])
  const draft = useMutation({
    mutationFn: async (mapName: string) => {
      const { data } = await randomizeDraftApiDraftRandomizePost({
        body: {
          map_name: mapName,
          players: sides.flatMap((side, i) =>
            side.map((name) => ({ name, team: i + 1 })),
          ),
        },
      })
      return data
    },
    onError: showError,
  })
  const assignments = draft.data?.assignments ?? []
  const grouped = byTeam(assignments)

  return (
    <Section
      title="Positions and generals"
      hint={
        teams
          ? "Teammates start near each other. Generals are random."
          : roster.length === 2
            ? "Starting positions and generals, both random."
            : "No teams picked, so this sets up a free-for-all."
      }
    >
      <Stack
        direction="row"
        useFlexGap
        spacing={1}
        sx={{ flexWrap: "wrap", alignItems: "center" }}
      >
        <Button
          variant="contained"
          startIcon={<CasinoIcon />}
          disabled={map === null || draft.isPending || draft.isSuccess}
          onClick={() => map !== null && draft.mutate(map)}
        >
          Randomize
        </Button>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          {map === null
            ? "Pick a map first."
            : draft.data
              ? `Locked at ${draft.data.randomizedAt.toLocaleTimeString()}. The same setup gives this result for 30 minutes.`
              : null}
        </Typography>
      </Stack>
      {map !== null && draft.data && (
        <Box
          sx={{
            display: "grid",
            gap: 2,
            gridTemplateColumns: { xs: "1fr", md: "minmax(0, 3fr) 2fr" },
            alignItems: "start",
          }}
        >
          <GameMap
            mapname={map}
            showDownload
            playerPositions={Object.fromEntries(
              assignments.map((a) => [
                a.positionNumber,
                {
                  name: teams ? `${a.playerName}[${a.team}]` : a.playerName,
                  general: toGeneralName(a.general),
                },
              ]),
            )}
          />
          <Stack spacing={1.5}>
            {grouped.map(([team, members]) => (
              <Box key={team}>
                {teams && (
                  <Typography
                    variant="overline"
                    sx={{ color: "text.secondary" }}
                  >
                    Team {team}
                  </Typography>
                )}
                <Stack spacing={0.75}>
                  {members.map((a) => (
                    <Stack
                      key={a.playerName}
                      direction="row"
                      spacing={1}
                      sx={{ alignItems: "center" }}
                    >
                      <Typography
                        variant="body2"
                        sx={{ color: "text.secondary", width: 24 }}
                      >
                        #{a.positionNumber}
                      </Typography>
                      <PlayerChip name={a.playerName} disableNav />
                      <DisplayGeneral general={a.general} />
                    </Stack>
                  ))}
                </Stack>
              </Box>
            ))}
          </Stack>
        </Box>
      )}
      {errorSnackbar}
    </Section>
  )
}
