import Alert from "@mui/material/Alert"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Link from "@mui/material/Link"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import { useMutation, useQuery } from "@tanstack/react-query"
import * as React from "react"
import {
  balanceTeamsApiBalanceTeamsGetOptions,
  getRosterHistoryApiRosterHistoryGetOptions,
} from "../../api/@tanstack/react-query.gen"
import { announceTeamsApiBalanceTeamsAnnouncePost } from "../../api/sdk.gen"
import type { PlayerEnum, SplitRecord } from "../../api/types.gen"
import { PlayerChip, PlayerDot } from "../../components/PlayerChip"
import { queryFallback } from "../../components/QueryState"
import { useIsAdmin } from "../../lib/AuthContext"
import { usePlayerPalette } from "../../lib/PlayerColorsContext"
import { useErrorSnackbar } from "../../lib/useErrorSnackbar"
import {
  movePlayer,
  pastResults,
  sameTeams,
  shownSplits,
  type Split,
  type Teams,
} from "./roster"
import Section from "./Section"

const SPLITS_SHOWN = 5

const percent = (p: number) => `${Math.round(p * 100)}%`

function Side(props: { players: string[] }) {
  return (
    <Stack direction="row" useFlexGap spacing={0.5} sx={{ flexWrap: "wrap" }}>
      {props.players.map((p) => (
        <PlayerChip key={p} name={p} disableNav />
      ))}
    </Stack>
  )
}

function SplitRow(props: {
  split: Split
  past: [number, number] | null
  selected: boolean
  onPick: () => void
}) {
  const { teams, odds } = props.split
  return (
    <Paper
      variant="outlined"
      sx={{
        p: 1.25,
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 1,
        borderColor: props.selected ? "primary.main" : undefined,
      }}
    >
      <Side players={teams[0]} />
      <Typography
        variant="body2"
        sx={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}
      >
        {percent(odds)} – {percent(1 - odds)}
      </Typography>
      <Side players={teams[1]} />
      <Typography
        variant="caption"
        sx={{ color: "text.secondary", ml: { sm: "auto" } }}
      >
        {props.past
          ? `Played before: ${props.past[0]}–${props.past[1]}`
          : "Never played"}
      </Typography>
      <Button
        size="small"
        variant={props.selected ? "contained" : "outlined"}
        onClick={props.onPick}
        aria-pressed={props.selected}
      >
        {props.selected ? "Picked" : "Pick"}
      </Button>
    </Paper>
  )
}

function MovableChip(props: { name: string; onMove: () => void }) {
  const palette = usePlayerPalette(props.name)
  return (
    <Chip
      size="small"
      icon={<PlayerDot color={palette.dot} />}
      label={props.name}
      onClick={props.onMove}
      sx={{ fontWeight: 600 }}
    />
  )
}

function AnnounceButton(props: {
  team1: PlayerEnum[]
  team2: PlayerEnum[]
  onError: (e: unknown) => void
}) {
  const announce = useMutation({
    mutationFn: () =>
      announceTeamsApiBalanceTeamsAnnouncePost({
        body: { team1: props.team1, team2: props.team2 },
      }),
    onError: props.onError,
  })
  return (
    <Button
      size="small"
      variant="outlined"
      onClick={() => announce.mutate()}
      disabled={announce.isPending || announce.isSuccess}
    >
      {announce.isSuccess ? "Announced" : "Announce teams"}
    </Button>
  )
}

function PickedTeams(props: {
  teams: Teams
  onChange: (teams: Teams | null) => void
}) {
  const { teams, onChange } = props
  const { showError, errorSnackbar } = useErrorSnackbar()
  const announceable =
    teams[0].length === teams[1].length && teams[0].length >= 2
  return (
    <Box sx={{ p: 1.5, borderRadius: 1, bgcolor: "action.hover" }}>
      <Stack
        direction="row"
        useFlexGap
        spacing={3}
        sx={{ flexWrap: "wrap", alignItems: "flex-start" }}
      >
        {teams.map((team, i) => (
          <Box key={[...team].sort().join()}>
            <Typography variant="overline" sx={{ color: "text.secondary" }}>
              Team {i + 1}
            </Typography>
            <Stack
              direction="row"
              useFlexGap
              spacing={0.5}
              sx={{ flexWrap: "wrap" }}
            >
              {team.map((name) => (
                <MovableChip
                  key={name}
                  name={name}
                  onMove={() => onChange(movePlayer(teams, name))}
                />
              ))}
            </Stack>
          </Box>
        ))}
      </Stack>
      <Stack
        direction="row"
        useFlexGap
        spacing={1}
        sx={{ mt: 1, flexWrap: "wrap", alignItems: "center" }}
      >
        {announceable && (
          <AnnounceButton
            // A different split is a different post.
            key={teams.map((t) => [...t].sort().join()).join("|")}
            team1={teams[0]}
            team2={teams[1]}
            onError={showError}
          />
        )}
        <Button size="small" onClick={() => onChange(null)}>
          Clear teams
        </Button>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          Click a name to move them to the other team.
        </Typography>
      </Stack>
      {errorSnackbar}
    </Box>
  )
}

function TwoTeams(props: {
  roster: PlayerEnum[]
  teams: Teams | null
  records: SplitRecord[]
  onChange: (teams: Teams) => void
}) {
  const [showAll, setShowAll] = React.useState(false)
  const isAdmin = useIsAdmin()
  const query = useQuery(
    // Sorted so re-picking the same people is the same question.
    balanceTeamsApiBalanceTeamsGetOptions({
      query: { players: [...props.roster].sort() },
    }),
  )
  const splits = shownSplits(query.data ?? {}, props.roster, isAdmin)
  const listed = showAll ? splits : splits.slice(0, SPLITS_SHOWN)
  return (
    queryFallback(query, "the team splits") ?? (
      <Stack spacing={1}>
        {listed.map((split) => (
          <SplitRow
            key={split.teams[0].join()}
            split={split}
            past={pastResults(props.records, split.teams)}
            selected={sameTeams(split.teams, props.teams)}
            onPick={() => props.onChange(split.teams)}
          />
        ))}
        {splits.length > SPLITS_SHOWN && (
          <Button
            size="small"
            sx={{ alignSelf: "flex-start" }}
            onClick={() => setShowAll(!showAll)}
          >
            {showAll ? "Show fewer" : `Show all ${splits.length}`}
          </Button>
        )}
      </Stack>
    )
  )
}

export default function TeamsSection(props: {
  roster: PlayerEnum[]
  teams: Teams | null
  onChange: (teams: Teams | null) => void
}) {
  const { roster, teams, onChange } = props
  const count = roster.length
  const { data: history } = useQuery(
    getRosterHistoryApiRosterHistoryGetOptions({
      query: { players: [...roster].sort() },
    }),
  )

  return (
    <Section
      title="Teams"
      hint={
        <>
          The closest ways to split this group, with each side's chance of
          winning. Based on{" "}
          <Link href="https://jmlr.org/papers/volume12/weng11a/weng11a.pdf">
            everyone's results so far
          </Link>
          .
        </>
      }
    >
      {teams && <PickedTeams teams={teams} onChange={onChange} />}
      {count === 2 ? (
        <Typography variant="body2" sx={{ color: "text.secondary" }}>
          One on one, so there are no teams to balance.
        </Typography>
      ) : count % 2 !== 0 ? (
        <Alert severity="info">
          {count} players don't make even teams. Add or drop someone, add an AI,
          or carry on below as a free-for-all.
        </Alert>
      ) : (
        <TwoTeams
          roster={roster}
          teams={teams}
          records={history?.splits ?? []}
          onChange={onChange}
        />
      )}
    </Section>
  )
}
