import LockIcon from "@mui/icons-material/Lock"
import Alert from "@mui/material/Alert"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Chip from "@mui/material/Chip"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import * as React from "react"
import { Link } from "react-router"
import {
  getWrappedApiWrappedPlayerGetOptions,
  getWrappedStatusApiWrappedGetOptions,
} from "../../api/@tanstack/react-query.gen"
import type { WrappedStatus } from "../../api/types.gen"
import Loading from "../../components/Loading"
import Page from "../../components/Page"
import QueryState, { ErrorState } from "../../components/QueryState"
import { useAuth } from "../../lib/AuthContext"
import { startDiscordLogin } from "../../lib/auth"
import { useUrlParam } from "../../lib/useUrlState"
import WrappedStory from "./wrapped/WrappedStory"

// The date everyone's opens, as the group's own calendar has it.
function openingDay(opensAt: Date) {
  return opensAt.toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    timeZone: "America/New_York",
  })
}

function othersNote(status: WrappedStatus) {
  if (status.canOpenOthers) return "Pick a player to see their year."
  return status.opensAt > new Date()
    ? `Coming soon: you can open these on ${openingDay(status.opensAt)}.`
    : "Log in to open these."
}

function Opener(props: { player: string; year: number; mine: boolean }) {
  const [playing, setPlaying] = React.useState(false)
  const query = useQuery(
    getWrappedApiWrappedPlayerGetOptions({ path: { player: props.player } }),
  )
  return (
    <Box
      sx={{
        bgcolor: "#12233f",
        color: "#fff",
        borderRadius: 3,
        px: { xs: 3, sm: 5 },
        py: { xs: 5, sm: 7 },
      }}
    >
      <Typography
        component="h2"
        sx={{
          fontSize: { xs: "2.6rem", sm: "4rem" },
          fontWeight: 850,
          lineHeight: 1,
          letterSpacing: "-0.035em",
        }}
      >
        {props.mine ? "Your" : `${props.player}'s`} {props.year}
      </Typography>
      <Typography sx={{ mt: 1.5, mb: 3, fontSize: "1.1rem" }}>
        Team games and the 1v1 tournament, one card at a time.
      </Typography>
      {query.isError ? (
        <ErrorState error={query.error} what="this Wrapped" />
      ) : (
        <Button
          size="large"
          loading={query.isPending}
          onClick={() => setPlaying(true)}
          sx={{
            bgcolor: "#ffb52e",
            color: "#12233f",
            fontWeight: 750,
            px: 4,
            "&:hover": { bgcolor: "#fff" },
          }}
        >
          Start
        </Button>
      )}
      {playing && query.data && (
        <WrappedStory data={query.data} onClose={() => setPlaying(false)} />
      )}
    </Box>
  )
}

function Everyone(props: {
  status: WrappedStatus
  selected: string | null
  onSelect: (player: string) => void
}) {
  const { status } = props
  return (
    <Box sx={{ mt: 4 }}>
      <Typography variant="h6" component="h2">
        Everyone else's
      </Typography>
      <Typography sx={{ color: "text.secondary", mb: 1.5 }}>
        {othersNote(status)}
      </Typography>
      <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: "wrap" }}>
        {status.players
          .filter((player) => player !== props.selected)
          .map((player) =>
            status.canOpenOthers ? (
              <Chip
                key={player}
                label={player}
                onClick={() => props.onSelect(player)}
              />
            ) : (
              <Chip
                key={player}
                label={player}
                icon={<LockIcon />}
                variant="outlined"
              />
            ),
          )}
      </Stack>
    </Box>
  )
}

function Mine(props: { status: WrappedStatus }) {
  const { status } = props
  const { status: auth, loading } = useAuth()
  const [chosen, setChosen] = useUrlParam("player")
  const me = auth?.user?.player_name ?? null
  const player = (status.canOpenOthers && chosen) || me

  if (loading) return <Loading />
  return (
    <>
      {player && status.players.includes(player) ? (
        <Opener
          key={player}
          player={player}
          year={status.year}
          mine={player === me}
        />
      ) : player ? (
        <Alert severity="info">
          {player} didn't play enough this year for a Wrapped.
        </Alert>
      ) : auth?.logged_in ? (
        <Button component={Link} to="/account" variant="contained">
          Choose your player name to see your Wrapped
        </Button>
      ) : (
        <Button variant="contained" size="large" onClick={startDiscordLogin}>
          Log in with Discord to see your Wrapped
        </Button>
      )}
      <Everyone status={status} selected={player} onSelect={setChosen} />
    </>
  )
}

export default function Wrapped() {
  const query = useQuery(getWrappedStatusApiWrappedGetOptions())
  return (
    <Page title="Wrapped" width="narrow" surface={false}>
      <QueryState query={query} what="Wrapped">
        {(status) => <Mine status={status} />}
      </QueryState>
    </Page>
  )
}
