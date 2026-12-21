import Paper from "@mui/material/Paper"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import type * as React from "react"

/** One card of the Tonight page. */
export default function Section(props: {
  title: string
  hint?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <Paper component="section" sx={{ p: { xs: 1.5, sm: 2 } }}>
      <Typography variant="h6" component="h2">
        {props.title}
      </Typography>
      {props.hint && (
        <Typography variant="body2" sx={{ color: "text.secondary" }}>
          {props.hint}
        </Typography>
      )}
      <Stack spacing={1.5} sx={{ mt: 1.5 }}>
        {props.children}
      </Stack>
    </Paper>
  )
}
