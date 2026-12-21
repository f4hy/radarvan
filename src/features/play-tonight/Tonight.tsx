import LinkIcon from "@mui/icons-material/Link"
import Alert from "@mui/material/Alert"
import Button from "@mui/material/Button"
import Stack from "@mui/material/Stack"
import * as React from "react"
import { useSearchParams } from "react-router"
import Page from "../../components/Page"
import { useUrlPatch } from "../../lib/useUrlState"
import DraftSection from "./DraftSection"
import MapSection from "./MapSection"
import RosterSection from "./RosterSection"
import {
  formatRoster,
  formatTeams,
  MAX_IN_GAME,
  parseRoster,
  parseTeams,
} from "./roster"
import TeamsSection from "./TeamsSection"
import TogetherSection from "./TogetherSection"

function CopyLinkButton() {
  const [copied, setCopied] = React.useState(false)
  React.useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])
  return (
    <Button
      size="small"
      variant="outlined"
      startIcon={<LinkIcon />}
      onClick={() =>
        navigator.clipboard.writeText(window.location.href).then(
          () => setCopied(true),
          () => {},
        )
      }
    >
      {copied ? "Copied" : "Copy link to this setup"}
    </Button>
  )
}

/** Roster first; teams, map, positions and history all follow from it. The URL
 * is the only copy of the setup, so a pasted link opens the same one. */
export default function Tonight() {
  const [params] = useSearchParams()
  const patch = useUrlPatch({ replace: true })
  const rosterParam = params.get("players")
  const teamsParam = params.get("teams")
  const map = params.get("map")

  const roster = React.useMemo(() => parseRoster(rosterParam), [rosterParam])
  const teams = React.useMemo(
    () => parseTeams(teamsParam, roster),
    [teamsParam, roster],
  )
  const setMap = React.useCallback(
    (next: string | null) => patch({ map: next }),
    [patch],
  )
  const ready = roster.length >= 2

  return (
    <Page
      title="Tonight"
      width="narrow"
      surface={false}
      description="Say who's playing, then sort out teams, a map, and starting positions."
      actions={ready && <CopyLinkButton />}
    >
      <Stack spacing={2}>
        <RosterSection
          roster={roster}
          onChange={(next) => {
            const sameSize = next.length === roster.length
            patch({
              players: formatRoster(next),
              teams: null,
              // Maps are per player count.
              map: sameSize ? map : null,
            })
          }}
        />
        {ready && (
          <>
            <TeamsSection
              roster={roster}
              teams={teams}
              onChange={(next) => patch({ teams: formatTeams(next) })}
            />
            {roster.length <= MAX_IN_GAME ? (
              <>
                <MapSection roster={roster} map={map} onChange={setMap} />
                <DraftSection
                  key={`${rosterParam}|${teamsParam}|${map}`}
                  roster={roster}
                  teams={teams}
                  map={map}
                />
              </>
            ) : (
              <Alert severity="info">
                A game holds {MAX_IN_GAME} players at most. Trim the list to one
                game's players to choose a map and positions.
              </Alert>
            )}
            <TogetherSection roster={roster} />
          </>
        )}
      </Stack>
    </Page>
  )
}
