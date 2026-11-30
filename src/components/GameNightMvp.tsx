import EmojiEventsIcon from "@mui/icons-material/EmojiEvents"
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import { alpha } from "@mui/material/styles"
import Tooltip from "@mui/material/Tooltip"
import Typography from "@mui/material/Typography"
import type { GameNightMvp } from "../api/types.gen"
import { PlayerLabel } from "./PlayerChip"

const GOLD = "#c9962b"

const MVP_EXPLAINER =
  "The MVP is the player who most outdid their own usual share of their team's output (mostly enemy units and buildings destroyed, plus money collected and losing less), allowing for the general they were dealt and who they played with, across the night's 2v2–4v4 games. It takes a clear standout across several games, so not every night has one."

const NO_MVP_TEXT: Record<string, string> = {
  below_threshold: "Nobody stood out enough for an MVP.",
  unstable: "The best performance rode on a single game.",
  no_eligible_player: "Nobody qualified for MVP this night.",
  tie: "Two players tied at the top.",
}

function noMvpText(mvp: GameNightMvp): string {
  return NO_MVP_TEXT[mvp.noMvpReason ?? ""] ?? "Nobody stood out enough."
}

function record(mvp: GameNightMvp): string {
  return `${mvp.wins}–${mvp.losses}`
}

function Explainer() {
  return (
    <Tooltip title={MVP_EXPLAINER} arrow>
      <InfoOutlinedIcon
        aria-label="How the MVP is picked"
        sx={{ fontSize: 16, color: "text.secondary", cursor: "help" }}
      />
    </Tooltip>
  )
}

/** The night's MVP, or why there isn't one, as a banner under the summary line. */
export function MvpBanner(props: {
  mvp: GameNightMvp
  onFocusMatch: (matchId: number) => void
}) {
  const { mvp } = props
  if (!mvp.mvp) {
    return (
      <Paper variant="outlined" sx={{ px: 2, py: 1 }}>
        <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
          <EmojiEventsIcon sx={{ color: "text.disabled" }} fontSize="small" />
          <Typography variant="body2" color="text.secondary">
            <strong>No MVP tonight.</strong> {noMvpText(mvp)}
          </Typography>
          <Explainer />
        </Stack>
      </Paper>
    )
  }
  return (
    <Paper
      variant="outlined"
      sx={{
        p: 2,
        borderColor: GOLD,
        borderLeftWidth: 4,
        bgcolor: alpha(GOLD, 0.06),
      }}
    >
      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={{ xs: 1, sm: 2 }}
        sx={{ alignItems: { sm: "center" } }}
      >
        <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
          <EmojiEventsIcon sx={{ color: GOLD, fontSize: 36 }} />
          <Box>
            <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
              <Typography variant="overline" sx={{ lineHeight: 1.4 }}>
                MVP of the night
              </Typography>
              <Explainer />
            </Stack>
            <PlayerLabel name={mvp.mvp} variant="h6" bold />
          </Box>
        </Stack>
        <Typography variant="body2" color="text.secondary" sx={{ flexGrow: 1 }}>
          {record(mvp)} in team games
        </Typography>
        {mvp.bestMatchId != null && (
          <Button
            size="small"
            sx={{ alignSelf: { xs: "flex-start", sm: "center" } }}
            onClick={() => props.onFocusMatch(mvp.bestMatchId as number)}
          >
            Best game
          </Button>
        )}
      </Stack>
    </Paper>
  )
}
