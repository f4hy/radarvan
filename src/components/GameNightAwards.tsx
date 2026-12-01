import GpsFixedIcon from "@mui/icons-material/GpsFixed"
import LocalFireDepartmentIcon from "@mui/icons-material/LocalFireDepartment"
import ShieldIcon from "@mui/icons-material/Shield"
import type { SvgIconComponent } from "@mui/icons-material"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import { alpha } from "@mui/material/styles"
import Typography from "@mui/material/Typography"
import type { GameNightAwards, NightAward } from "../api/types.gen"
import { formatCash } from "../lib/utils"
import { InfoHint } from "./InfoHint"
import { PlayerLabel } from "./PlayerChip"

const AWARDS: Record<
  NightAward["kind"],
  { title: string; blurb: string; color: string; Icon: SvgIconComponent }
> = {
  bombardment: {
    title: "Bombardment",
    blurb: "Destroyed the most in enemy bases",
    color: "#d9622b",
    Icon: LocalFireDepartmentIcon,
  },
  hold_the_line: {
    title: "Hold the Line",
    blurb: "Destroyed the most attackers in their own base",
    color: "#3d7fc4",
    Icon: ShieldIcon,
  },
  search_and_destroy: {
    title: "Search and Destroy",
    blurb: "Destroyed the most raiders in a teammate's base",
    color: "#4f9a52",
    Icon: GpsFixedIcon,
  },
}

// The thresholds mirror MIN_GAMES / MIN_NIGHT_FRACTION in radarvan/night_awards.py.
const EXPLAINER =
  "Each award is the build cost of enemy units and buildings a player destroyed, averaged over their 2v2–4v4 games, split by whose base it happened in. Kills in the open middle of the map count toward none. Players need at least 3 games and half the night's games to qualify."

function AwardCard(props: {
  award: NightAward
  onFocusMatch: (matchId: number) => void
}) {
  const { title, blurb, color, Icon } = AWARDS[props.award.kind]
  const [winner, ...rest] = props.award.leaders
  return (
    <Paper
      variant="outlined"
      sx={{
        p: 1.5,
        flex: "1 1 220px",
        minWidth: 0,
        borderColor: winner ? color : undefined,
        borderTopWidth: 4,
        bgcolor: winner ? alpha(color, 0.06) : undefined,
      }}
    >
      <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
        <Icon sx={{ color: winner ? color : "text.disabled" }} />
        <Typography variant="overline" sx={{ lineHeight: 1.4 }}>
          {title}
        </Typography>
      </Stack>
      <Typography variant="caption" color="text.secondary" component="div">
        {blurb}
      </Typography>
      {winner ? (
        <Box sx={{ mt: 1 }}>
          <PlayerLabel name={winner.name} variant="h6" bold />
          <Stack
            direction="row"
            spacing={1}
            sx={{ alignItems: "center", justifyContent: "space-between" }}
          >
            <Typography variant="body2">
              <strong>{formatCash(winner.valuePerGame)}</strong> per game
            </Typography>
            <Button
              size="small"
              onClick={() => props.onFocusMatch(winner.bestMatchId)}
            >
              Best game
            </Button>
          </Stack>
          {rest.length > 0 && (
            <Typography variant="caption" color="text.secondary">
              Then{" "}
              {rest
                .map((r) => `${r.name} ${formatCash(r.valuePerGame)}`)
                .join(", ")}
            </Typography>
          )}
        </Box>
      ) : (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          Unclaimed tonight.
        </Typography>
      )}
    </Paper>
  )
}

/** The night's three battle-plan awards. */
export function NightAwards(props: {
  awards: GameNightAwards
  onFocusMatch: (matchId: number) => void
}) {
  return (
    <Stack spacing={1}>
      <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
        <Typography variant="h6">Battle plans</Typography>
        <InfoHint title={EXPLAINER} label="How the awards are picked" />
      </Stack>
      <Stack direction="row" useFlexGap spacing={1.5} sx={{ flexWrap: "wrap" }}>
        {props.awards.awards.map((award) => (
          <AwardCard
            key={award.kind}
            award={award}
            onFocusMatch={props.onFocusMatch}
          />
        ))}
      </Stack>
    </Stack>
  )
}
