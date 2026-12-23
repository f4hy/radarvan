// biome-ignore-all lint/suspicious/noArrayIndexKey: these render the split
// of one immutable string in place. The chunks never reorder, are never
// inserted into, and hold no state — position IS the identity here.
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import * as React from "react"
import { BRAND_COLOR } from "../lib/theme"

/**
 * Renders LLM text and the tournament rules: paragraphs split by blank lines,
 * with inline `**bold**`. The prompts allow nothing else, so fix richer output
 * in the prompt.
 */

// Splits on **bold** markers into <strong> spans.
export function renderBoldSegments(text: string): React.ReactNode {
  return text
    .split(/(\*\*[^*]+\*\*)/g)
    .map((chunk, i) =>
      chunk.startsWith("**") && chunk.endsWith("**") ? (
        <strong key={i}>{chunk.slice(2, -2)}</strong>
      ) : (
        <React.Fragment key={i}>{chunk}</React.Fragment>
      ),
    )
}

// Blank-line separated paragraphs with inline emphasis.
export function renderAiText(text: string): React.ReactNode {
  const paragraphs = text.split("\n\n").filter((p) => p.trim().length > 0)
  return paragraphs.map((paragraph, pIdx) => (
    <Typography
      key={pIdx}
      variant="body2"
      sx={{ mb: pIdx === paragraphs.length - 1 ? 0 : 1 }}
    >
      {renderBoldSegments(paragraph)}
    </Typography>
  ))
}

// One italic line of LLM text behind the AI sparkle. Plain text: the match
// blurb prompt forbids markdown, so this skips renderAiText's bold handling.
export function AiBlurb(props: { text: string; mt?: number; mb?: number }) {
  return (
    <Stack
      direction="row"
      spacing={1}
      sx={{ alignItems: "baseline", mt: props.mt, mb: props.mb }}
    >
      <AutoAwesomeIcon
        fontSize="inherit"
        sx={{ color: BRAND_COLOR, flexShrink: 0 }}
      />
      <Typography variant="body2" sx={{ fontStyle: "italic" }}>
        {props.text}
      </Typography>
    </Stack>
  )
}
