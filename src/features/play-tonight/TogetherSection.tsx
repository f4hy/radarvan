import Box from "@mui/material/Box"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import { useQuery } from "@tanstack/react-query"
import { getRosterHistoryApiRosterHistoryGetOptions } from "../../api/@tanstack/react-query.gen"
import type { PlayerEnum, TeamRecord } from "../../api/types.gen"
import { PlayerChip } from "../../components/PlayerChip"
import { queryFallback } from "../../components/QueryState"
import WinRateChip from "../../components/WinRateChip"
import { wilsonLowerBound } from "../../lib/utils"
import Section from "./Section"

const MIN_PAIR_GAMES = 10
const PAIRS_SHOWN = 3

function PairList(props: { title: string; pairs: TeamRecord[] }) {
  return (
    <Box>
      <Typography variant="subtitle2" sx={{ mb: 0.75 }}>
        {props.title}
      </Typography>
      <Stack spacing={0.75}>
        {props.pairs.map((p) => (
          <Stack
            key={p.players.join()}
            direction="row"
            useFlexGap
            spacing={0.5}
            sx={{ flexWrap: "wrap", alignItems: "center" }}
          >
            {p.players.map((name) => (
              <PlayerChip key={name} name={name} />
            ))}
            <WinRateChip wins={p.wins} losses={p.losses} />
          </Stack>
        ))}
      </Stack>
    </Box>
  )
}

export default function TogetherSection(props: { roster: PlayerEnum[] }) {
  const query = useQuery(
    getRosterHistoryApiRosterHistoryGetOptions({
      query: { players: [...props.roster].sort() },
    }),
  )
  const pairs = (query.data?.pairs ?? []).filter(
    (p) => p.wins + p.losses >= MIN_PAIR_GAMES,
  )
  // Ranked by how sure we are, so 12-8 doesn't beat 140-90.
  const best = pairs
    .filter((p) => p.wins > p.losses)
    .sort(
      (a, b) =>
        wilsonLowerBound(b.wins, b.losses) - wilsonLowerBound(a.wins, a.losses),
    )
    .slice(0, PAIRS_SHOWN)
  const toughest = pairs
    .filter((p) => p.wins < p.losses)
    .sort(
      (a, b) =>
        wilsonLowerBound(b.losses, b.wins) - wilsonLowerBound(a.losses, a.wins),
    )
    .slice(0, PAIRS_SHOWN)
  const games = (query.data?.splits ?? []).reduce(
    (n, s) => n + s.team1_wins + s.team2_wins,
    0,
  )
  return (
    <Section
      title="Together so far"
      hint={
        games > 0
          ? `This exact group has played ${games} team game${games === 1 ? "" : "s"}.`
          : "This exact group has never played a team game together."
      }
    >
      {queryFallback(query, "this group's history") ??
        (pairs.length === 0 ? (
          <Typography variant="body2" sx={{ color: "text.secondary" }}>
            No two of these players have been teammates {MIN_PAIR_GAMES} times
            in the last {query.data?.pair_months} months.
          </Typography>
        ) : (
          <>
            <Stack
              direction="row"
              useFlexGap
              spacing={4}
              sx={{ flexWrap: "wrap" }}
            >
              {best.length > 0 && (
                <PairList title="Best records as teammates" pairs={best} />
              )}
              {toughest.length > 0 && (
                <PairList
                  title="Toughest records as teammates"
                  pairs={toughest}
                />
              )}
            </Stack>
            <Typography variant="caption" sx={{ color: "text.secondary" }}>
              Pairs with at least {MIN_PAIR_GAMES} games on the same team in the
              last {query.data?.pair_months} months.
            </Typography>
          </>
        ))}
    </Section>
  )
}
