import Box from "@mui/material/Box"
import Chip from "@mui/material/Chip"
import Typography from "@mui/material/Typography"
import * as React from "react"
import { Link } from "react-router"
import { usePlayerPalette } from "../lib/PlayerColorsContext"
import { playerProfileHref } from "../lib/links"

/**
 * A player's name, linked to their profile, with a swatch of the colour they
 * usually play. The rest of the chip is tinted from that hue
 * (utils.playerPalette). Memoized, because some pages render hundreds.
 */

/** A player's color as a plain dot. Deliberately not a `Box`/`sx`: this is the
 * hottest leaf in the app and none of these six properties reads a theme
 * token, so going through emotion would buy nothing but a serialize-and-hash
 * per chip. */
export const PlayerDot = React.memo(function PlayerDot(props: {
  color: string
  size?: number
  /** Chip's `icon` slot injects its spacing class here. */
  className?: string
}) {
  const size = props.size ?? 9
  return (
    <span
      className={props.className}
      style={{
        width: size,
        height: size,
        borderRadius: "50%",
        background: props.color,
        flexShrink: 0,
        // A hairline of the page's own ink so a pale swatch (yellow, silver)
        // still has an edge against the surface behind it.
        boxShadow: "inset 0 0 0 1px rgba(26, 34, 48, 0.22)",
      }}
    />
  )
})

export const PlayerChip = React.memo(function PlayerChip(props: {
  name: string
  size?: "small" | "medium"
  /** Opt out of navigation — for a chip inside another control. */
  disableNav?: boolean
  /** Where the chip points instead of the player's profile. */
  to?: string
}) {
  const palette = usePlayerPalette(props.name)
  // Linking to the profile is the default, not something each call site has to
  // remember: every chip in the app points at that player unless it's told
  // otherwise, which is what makes the stats browsable rather than a set of
  // unconnected reports.
  const linked = !props.disableNav
  const medium = props.size === "medium"
  return (
    <Chip
      icon={<PlayerDot color={palette.dot} size={medium ? 11 : 9} />}
      label={props.name}
      size={props.size ?? "small"}
      variant="filled"
      clickable={linked}
      {...(linked
        ? { component: Link, to: props.to ?? playerProfileHref(props.name) }
        : {})}
      sx={{
        bgcolor: palette.tint,
        color: palette.ink,
        border: `1px solid ${palette.edge}`,
        fontWeight: 600,
        "& .MuiChip-icon": { ml: medium ? 1 : 0.75, mr: -0.25 },
        "& .MuiChip-label": { px: medium ? 1 : 0.85 },
        ...(linked && {
          "&:hover, &:focus-visible": { bgcolor: palette.tintStrong },
        }),
      }}
    />
  )
})

/** Swatch + name with no chip around it, for dense rows and table cells. */
export const PlayerLabel = React.memo(function PlayerLabel(props: {
  name: string
  bold?: boolean
  /** Type scale for the name — defaults to body2 for dense rows. */
  variant?: "body2" | "h6"
}) {
  const palette = usePlayerPalette(props.name)
  const large = props.variant === "h6"
  return (
    <Box
      component={Link}
      to={playerProfileHref(props.name)}
      sx={{
        display: "inline-flex",
        alignItems: "center",
        gap: large ? 1 : 0.75,
        border: 0,
        p: 0,
        bgcolor: "transparent",
        font: "inherit",
        color: "inherit",
        textDecoration: "none",
        cursor: "pointer",
        textAlign: "left",
        "&:hover .MuiTypography-root": { color: palette.ink },
      }}
    >
      <PlayerDot color={palette.dot} size={large ? 12 : 9} />
      <Typography
        variant={props.variant ?? "body2"}
        component="span"
        sx={{ fontWeight: props.bold ? 700 : 500, transition: "color 120ms" }}
      >
        {props.name}
      </Typography>
    </Box>
  )
})

export default PlayerChip
