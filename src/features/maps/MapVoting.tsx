import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import * as React from "react"
import Alert from "@mui/material/Alert"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Snackbar from "@mui/material/Snackbar"
import InputAdornment from "@mui/material/InputAdornment"
import Stack from "@mui/material/Stack"
import TextField from "@mui/material/TextField"
import ToggleButton from "@mui/material/ToggleButton"
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup"
import Typography from "@mui/material/Typography"
import HowToVoteIcon from "@mui/icons-material/HowToVote"
import BlockIcon from "@mui/icons-material/Block"
import ThumbUpIcon from "@mui/icons-material/ThumbUp"
import LoginIcon from "@mui/icons-material/Login"
import ArrowBackIcon from "@mui/icons-material/ArrowBack"
import SearchIcon from "@mui/icons-material/Search"
import GameMap from "../../components/Map"
import Page from "../../components/Page"
import { queryFallback } from "../../components/QueryState"
import PlayerCountPicker from "../../components/PlayerCountPicker"
import { errorMessage } from "../../lib/apiError"
import { startDiscordLogin } from "../../lib/auth"
import { mapFullName, mapLabeler } from "../../lib/mapName"
import {
  getVotePageApiMapVotePlayerCountGetOptions,
  getVotePageApiMapVotePlayerCountGetQueryKey,
} from "../../api/@tanstack/react-query.gen"
import {
  type MapVoteChoice,
  type MapVoteOption,
  playerCountsQuery,
  setVote,
} from "./voting"

// Cap how many map cards render at once; the rest are behind "Load all".
const MAP_RENDER_CAP = 40

// Case- and whitespace-insensitive key for filtering.
function searchKey(s: string): string {
  return s.toLowerCase().replace(/\s+/g, "")
}

function lastPlayedLabel(days: number | null | undefined): string {
  if (days == null) return "never played"
  if (days === 0) return "played today"
  if (days === 1) return "played yesterday"
  return `${days} days ago`
}

function MapCard({
  option,
  label,
  disabled,
  onChoose,
}: {
  option: MapVoteOption
  label: string
  disabled: boolean
  onChoose: (choice: MapVoteChoice | null) => void
}) {
  // Clicking the active choice clears it; otherwise switch to the clicked one.
  const handle = (_: unknown, next: MapVoteChoice | null) => {
    onChoose(next === option.my_choice ? null : next)
  }
  return (
    <Stack spacing={1}>
      <GameMap mapname={option.map_name} deferData />
      <Typography
        variant="subtitle1"
        noWrap
        title={mapFullName(option.map_name)}
      >
        {label}
      </Typography>
      <Stack
        direction="row"
        spacing={1}
        sx={{
          alignItems: "center",
          flexWrap: "wrap",
        }}
      >
        <Chip size="small" label={`${option.game_count} games`} />
        <Chip
          size="small"
          variant="outlined"
          label={lastPlayedLabel(option.days_since_last_played)}
        />
      </Stack>
      <ToggleButtonGroup
        exclusive
        size="small"
        value={option.my_choice}
        onChange={handle}
        disabled={disabled}
        fullWidth
      >
        <ToggleButton value="vote" color="success">
          <ThumbUpIcon fontSize="small" sx={{ mr: 0.5 }} /> Vote
        </ToggleButton>
        <ToggleButton value="veto" color="error">
          <BlockIcon fontSize="small" sx={{ mr: 0.5 }} /> Veto
        </ToggleButton>
      </ToggleButtonGroup>
    </Stack>
  )
}

export default function MapVoting() {
  const [selected, setSelected] = React.useState<number | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [query, setQuery] = React.useState("")
  const [showAll, setShowAll] = React.useState(false)

  const countsQuery = useQuery(playerCountsQuery())
  const counts = countsQuery.data ?? null

  const votePageParams = { path: { player_count: selected as number } }
  const pageQuery = useQuery({
    ...getVotePageApiMapVotePlayerCountGetOptions(votePageParams),
    enabled: selected !== null,
  })
  const page = pageQuery.data ?? null

  // A fresh count starts the uncapped search clean.
  React.useEffect(() => {
    setQuery("")
    setShowAll(false)
  }, [selected])

  // Voting is a user action, so its failure is a snackbar rather than a panel.
  // The server returns the whole updated page, so it goes straight into the
  // cache — the tallies and the remaining-vote counts move without a refetch.
  const queryClient = useQueryClient()
  const vote = useMutation({
    mutationFn: ({
      mapName,
      choice,
    }: {
      mapName: string
      choice: MapVoteChoice | null
    }) => setVote(selected as number, mapName, choice),
    onSuccess: (updated) =>
      queryClient.setQueryData(
        getVotePageApiMapVotePlayerCountGetQueryKey(votePageParams),
        updated,
      ),
    onError: (e) => setError(errorMessage(e)),
  })
  const pending = vote.isPending

  const choose = async (mapName: string, choice: MapVoteChoice | null) => {
    if (selected === null) return
    await vote.mutateAsync({ mapName, choice }).catch(() => {})
  }

  const errorBar = (
    <Snackbar
      open={error !== null}
      autoHideDuration={5000}
      onClose={() => setError(null)}
      anchorOrigin={{ vertical: "bottom", horizontal: "center" }}
    >
      <Alert severity="error" onClose={() => setError(null)}>
        {error}
      </Alert>
    </Snackbar>
  )

  // Both reads get a real error state — this page used to set an error string
  // and then return <Loading /> above the snackbar that would have shown it.
  const countsFallback = queryFallback(countsQuery, "the player counts")
  if (countsFallback) return countsFallback
  if (selected !== null) {
    const pageFallback = queryFallback(pageQuery, "the map list")
    if (pageFallback) return pageFallback
  }

  if (counts !== null && counts.length === 0) {
    return (
      <Page title="Map Voting" width="narrow">
        <Alert severity="info">No maps available to vote on yet.</Alert>
      </Page>
    )
  }

  if (selected === null || page === null) {
    return (
      <Page
        surface={false}
        title="Map Voting"
        description="Vote for the maps you want in the rotation and veto the ones you don't."
      >
        {counts && (
          <PlayerCountPicker
            title="How many players?"
            subtitle="Pick a player count to see its maps and cast your votes."
            counts={counts}
            onPick={setSelected}
          />
        )}
        {errorBar}
      </Page>
    )
  }

  // Filter over all maps (search reaches everything), then cap how many render.
  const filtered = (page.maps ?? []).filter((option) =>
    searchKey(mapFullName(option.map_name)).includes(searchKey(query)),
  )
  const mapLabel = mapLabeler((page.maps ?? []).map((m) => m.map_name))
  const visible = showAll ? filtered : filtered.slice(0, MAP_RENDER_CAP)
  const hidden = filtered.length - visible.length

  return (
    <Page
      surface={false}
      title={`Map Voting — ${page.player_count} players`}
      description="Vote for the maps you want in the rotation and veto the ones you don't. In the draw, each veto cancels three votes."
      actions={
        <>
          <Button
            size="small"
            startIcon={<ArrowBackIcon />}
            onClick={() => setSelected(null)}
          >
            Player count
          </Button>
          <Chip
            icon={<HowToVoteIcon />}
            color="success"
            variant="outlined"
            label={`Votes ${page.votes_used}/${page.vote_limit}`}
          />
          <Chip
            icon={<BlockIcon />}
            color="error"
            variant="outlined"
            label={`Vetoes ${page.vetoes_used}/${page.veto_limit}`}
          />
        </>
      }
    >
      <Stack spacing={2}>
        {!page.logged_in && (
          <Alert
            severity="info"
            action={
              <Button
                color="inherit"
                size="small"
                startIcon={<LoginIcon />}
                onClick={startDiscordLogin}
              >
                Log in
              </Button>
            }
          >
            Log in with Discord to vote for and veto maps.
          </Alert>
        )}
        <TextField
          fullWidth
          size="small"
          placeholder="Search maps…"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setShowAll(false)
          }}
          slotProps={{
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon fontSize="small" />
                </InputAdornment>
              ),
            },
          }}
        />
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns:
              "repeat(auto-fill, minmax(min(300px, 100%), 1fr))",
            gap: 2,
          }}
        >
          {visible.map((option) => (
            <MapCard
              key={option.map_name}
              option={option}
              label={mapLabel(option.map_name)}
              disabled={!page.logged_in || pending}
              onChoose={(choice) => choose(option.map_name, choice)}
            />
          ))}
        </Box>
        {hidden > 0 && (
          <Button
            variant="outlined"
            fullWidth
            onClick={() => setShowAll(true)}
            sx={{ mt: 1 }}
          >
            Load all {filtered.length} maps ({hidden} more)
          </Button>
        )}
        {errorBar}
      </Stack>
    </Page>
  )
}
