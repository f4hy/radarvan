import Box from "@mui/material/Box"
import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import * as React from "react"

/**
 * The one page shell: title, actions and description. Always give a description
 * that says what the page counts and what it leaves out.
 */

// `narrow` is for form-shaped pages (a picker and a result) where the full
// column just spreads two controls apart; the default inherits Menu's cap.
const NARROW_WIDTH = 960

type PageWidth = "default" | "narrow"

function PageHeader(props: {
  title: string
  description?: React.ReactNode
  /** Filters, toggles or actions — sits under the description, above content. */
  actions?: React.ReactNode
}) {
  return (
    <Box sx={{ mb: 2 }}>
      <Typography variant="h5" component="h1">
        {props.title}
      </Typography>
      {props.description && (
        <Typography
          variant="body2"
          sx={{ color: "text.secondary", mt: 0.5, maxWidth: "80ch" }}
        >
          {props.description}
        </Typography>
      )}
      {props.actions && (
        <Stack
          direction="row"
          spacing={1.5}
          useFlexGap
          sx={{ flexWrap: "wrap", alignItems: "center", mt: 1.5 }}
        >
          {props.actions}
        </Stack>
      )}
    </Box>
  )
}

// Mirrors radarvan/seo.py's TITLE_SUFFIX, so the title a crawler renders
// matches the one the server sent.
const TITLE_SUFFIX = "Radarvan – C&C Generals Zero Hour Stats"

export default function Page(props: {
  title: string
  /** Browser tab text when it should say more than `title` (which player, which night). */
  tabTitle?: string
  description?: React.ReactNode
  actions?: React.ReactNode
  width?: PageWidth
  /**
   * False puts the content straight on the canvas, for pages that lay out their
   * own cards. True wraps it in one surface.
   */
  surface?: boolean
  children: React.ReactNode
}) {
  const tab = props.tabTitle ?? props.title
  React.useEffect(() => {
    document.title = `${tab} · ${TITLE_SUFFIX}`
    return () => {
      document.title = TITLE_SUFFIX
    }
  }, [tab])
  const maxWidth = props.width === "narrow" ? NARROW_WIDTH : undefined
  // A surface-less page sits straight on the canvas so it can compose its own
  // cards; otherwise it gets the single white surface most pages still use.
  const bare = props.surface === false
  const Surface = bare ? Box : Paper
  return (
    <Surface
      sx={{
        maxWidth,
        ...(bare ? {} : { p: { xs: 1.5, sm: 2 } }),
      }}
    >
      <PageHeader
        title={props.title}
        description={props.description}
        actions={props.actions}
      />
      {props.children}
    </Surface>
  )
}
