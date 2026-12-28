import { useQuery } from "@tanstack/react-query"
import Box from "@mui/material/Box"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import Paper from "@mui/material/Paper"
import Alert from "@mui/material/Alert"
import { useTheme } from "@mui/material/styles"
import { predictMatchApiPredictMatchMatchIdGet } from "../../api/sdk.gen"
import type { MatchPrediction } from "../../api/types.gen"
import { ApiError } from "../../lib/apiError"
import { formatPercent } from "../../lib/utils"
import WinShareBar from "../../components/WinShareBar"
import Loading from "../../components/Loading"

// A panel's data once its fetch settles: the result, or a friendly error.
type Panel<T> = T | { error: string }

function describeError(e: unknown): string {
  const status = e instanceof ApiError ? e.status : undefined
  if (status === 503)
    return "The prediction model isn't deployed on this server yet."
  if (status === 404) return "Match not found."
  if (status === 422)
    return "This match isn't a two-team game, so the models can't score it."
  return "Could not load prediction."
}

function PregamePrediction(props: { pred: MatchPrediction }) {
  const theme = useTheme()
  const teamA = theme.palette.primary.main
  const teamB = theme.palette.error.main
  const { pred } = props
  const probA = pred.prob_team_a_wins
  const favoredA = pred.favored_team === pred.team_a
  return (
    <Box>
      <Typography variant="subtitle1" gutterBottom>
        Pre-game prediction
      </Typography>
      <Typography
        variant="caption"
        sx={{
          color: "text.secondary",
        }}
      >
        From the outcome model — players, generals, factions and map only (no
        in-game events).
      </Typography>
      <Stack spacing={1.5} sx={{ mt: 1.5 }}>
        <Stack
          direction="row"
          sx={{
            justifyContent: "space-between",
          }}
        >
          <Typography sx={{ color: teamA, fontWeight: "bold" }}>
            Team A: {pred.team_a_players.join(", ")}
          </Typography>
          <Typography sx={{ color: teamA }}>{formatPercent(probA)}</Typography>
        </Stack>
        {/* Probability bar: filled portion = P(Team A wins). */}
        <WinShareBar fraction={probA} leftColor={teamA} rightColor={teamB} />
        <Stack
          direction="row"
          sx={{
            justifyContent: "space-between",
          }}
        >
          <Typography sx={{ color: teamB, fontWeight: "bold" }}>
            Team B: {pred.team_b_players.join(", ")}
          </Typography>
          <Typography sx={{ color: teamB }}>
            {formatPercent(1 - probA)}
          </Typography>
        </Stack>
        <Typography variant="body2">
          Favored:{" "}
          <strong style={{ color: favoredA ? teamA : teamB }}>
            Team {favoredA ? "A" : "B"}
          </strong>{" "}
          ({formatPercent(pred.favored_win_prob)})
        </Typography>
        {pred.unknown_players && pred.unknown_players.length > 0 && (
          <Typography
            variant="caption"
            sx={{
              color: "text.secondary",
            }}
          >
            Unknown to the model (weak signal):{" "}
            {pred.unknown_players.join(", ")}
          </Typography>
        )}
      </Stack>
    </Box>
  )
}

export default function AIPredictions(props: { matchId: number }) {
  // Folded into the value rather than thrown to QueryState, because the panel
  // says which failure it was (503 not deployed, 422 not a two-team game).
  const pregameQuery = useQuery<Panel<MatchPrediction>>({
    queryKey: ["predictMatch", props.matchId],
    queryFn: () =>
      predictMatchApiPredictMatchMatchIdGet({
        path: { match_id: props.matchId },
      }).then(
        (r) => r.data,
        (e) => ({ error: describeError(e) }),
      ),

    retry: false,
  })

  if (pregameQuery.isPending) {
    return <Loading />
  }
  const pregame = pregameQuery.data as Panel<MatchPrediction>

  return (
    <Paper variant="outlined" sx={{ p: 2, maxWidth: 760 }}>
      {"error" in pregame ? (
        <Alert severity="info">{pregame.error}</Alert>
      ) : (
        <PregamePrediction pred={pregame} />
      )}
    </Paper>
  )
}
