import * as React from "react"
import { useNavigate } from "react-router"

/**
 * Where a player's name points. An href, not a click handler, so opening in a
 * new tab and copying the link both work. URLSearchParams keeps a name like "pc
 * | purple" intact.
 */

export function playerProfileHref(playerName: string): string {
  return `/player-profile?${new URLSearchParams({ player: playerName })}`
}

export function headToHeadHref(player1: string, player2?: string): string {
  const params = new URLSearchParams({ player1 })
  if (player2 != null) params.set("player2", player2)
  return `/head-to-head?${params}`
}

/** One evening's recap. The link Matches puts on every night row, and the one
 * people paste into chat. */
export function gameNightHref(date: string): string {
  return `/game-night?${new URLSearchParams({ date })}`
}

/** Deep-links to Map Stats with that map expanded and scrolled to (the page's
 * own `focusedMap` url param). */
export function mapStatsHref(mapName: string): string {
  return `/map-stats?${new URLSearchParams({ map: mapName })}`
}

/** One match on its own page — what the copy-link button on a match card puts
 * on the clipboard. */
export function matchHref(matchId: number): string {
  return `/match/${matchId}`
}

/**
 * The imperative form, for navigating from something that isn't a link, like a
 * chart segment.
 */
export function usePlayerNav() {
  const navigate = useNavigate()
  return React.useMemo(
    () => ({
      goToPlayerProfile: (playerName: string) =>
        navigate(playerProfileHref(playerName)),
      goToHeadToHead: (player1: string, player2: string) =>
        navigate(headToHeadHref(player1, player2)),
    }),
    [navigate],
  )
}
