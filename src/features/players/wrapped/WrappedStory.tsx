import ChevronLeftIcon from "@mui/icons-material/ChevronLeft"
import ChevronRightIcon from "@mui/icons-material/ChevronRight"
import CloseIcon from "@mui/icons-material/Close"
import IosShareIcon from "@mui/icons-material/IosShare"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import Dialog from "@mui/material/Dialog"
import IconButton from "@mui/material/IconButton"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import * as React from "react"
import type { PlayerWrapped } from "../../../api/types.gen"
import { staggerSx } from "../../../lib/motion"
import WrappedCardView, { HEADLINE_SX, headlineSize } from "./WrappedCardView"

interface Look {
  bg: string
  accent: string
}

// White text and the accent both clear 4.5:1 on their background.
const LOOKS: Look[] = [
  { bg: "#12233f", accent: "#ffb52e" },
  { bg: "#7a1d1a", accent: "#ffd0a1" },
  { bg: "#33421a", accent: "#d8f07a" },
  { bg: "#0c4a4a", accent: "#8ff0dc" },
  { bg: "#54381a", accent: "#ffdc8a" },
  { bg: "#1c1f24", accent: "#7ee787" },
]

// A radar scope: range rings spreading from the bottom corner.
const ringsSx = {
  position: "absolute",
  inset: 0,
  background:
    "repeating-radial-gradient(circle at 100% 100%, transparent 0 62px, rgba(255, 255, 255, 0.09) 62px 64px)",
} as const

const SWIPE_PX = 50

// All divs: the exported copy regains the default margins of <p> and <h2>.
function ShareCard(props: {
  data: PlayerWrapped
  look: Look
  ref: React.Ref<HTMLDivElement>
}) {
  const { data, look } = props
  return (
    <Box
      ref={props.ref}
      sx={{
        position: "relative",
        overflow: "hidden",
        bgcolor: look.bg,
        color: "#fff",
        border: `2px solid ${look.accent}`,
        borderRadius: 3,
        p: 3,
      }}
    >
      <Box sx={ringsSx} />
      <Box sx={{ position: "relative" }}>
        <Typography component="div" sx={{ fontWeight: 700 }}>
          {data.player}'s {data.year}
        </Typography>
        <Typography
          component="div"
          sx={{
            ...HEADLINE_SX,
            fontSize: headlineSize(data.commanderType, 68),
            color: look.accent,
            mt: 0.5,
            mb: 2.5,
          }}
        >
          {data.commanderType}
        </Typography>
        <Box
          sx={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 1.75 }}
        >
          {data.highlights.map((row) => (
            <Box key={row.label}>
              <Typography
                component="div"
                sx={{ fontSize: "0.85rem", opacity: 0.85 }}
              >
                {row.label}
              </Typography>
              <Typography
                component="div"
                sx={{ fontWeight: 750, lineHeight: 1.25 }}
              >
                {row.value}
              </Typography>
            </Box>
          ))}
        </Box>
        <Typography component="div" sx={{ mt: 2, fontWeight: 700 }}>
          radarvan
        </Typography>
      </Box>
    </Box>
  )
}

async function shareImage(node: HTMLElement, filename: string) {
  const { domToBlob } = await import("modern-screenshot")
  const file = new File([await domToBlob(node, { scale: 2 })], filename, {
    type: "image/png",
  })
  if (navigator.canShare?.({ files: [file] })) {
    // Rejects when the viewer closes the share sheet, which is not an error.
    await navigator.share({ files: [file] }).catch(() => undefined)
    return
  }
  const link = document.createElement("a")
  link.download = filename
  link.href = URL.createObjectURL(file)
  link.click()
}

/** The full-screen story: tap, swipe or arrow through it, ending on a share card. */
export default function WrappedStory(props: {
  data: PlayerWrapped
  onClose: () => void
}) {
  const { data, onClose } = props
  const [index, setIndex] = React.useState(0)
  // Guesses by card id; "" means the question was skipped.
  const [picks, setPicks] = React.useState<Record<string, string>>({})
  const shareRef = React.useRef<HTMLDivElement>(null)
  const touchX = React.useRef<number | null>(null)

  const screens = data.cards.length + 1
  const card = data.cards.at(index)
  const look = LOOKS[index % LOOKS.length]
  const isLast = index === screens - 1

  const back = () => setIndex((i) => Math.max(0, i - 1))
  const next = () => {
    if (card?.guess && picks[card.id] === undefined) {
      setPicks({ ...picks, [card.id]: "" })
    } else {
      setIndex((i) => Math.min(screens - 1, i + 1))
    }
  }

  // On the window: answering a guess removes the focused button, leaving focus
  // outside the dialog, where MUI's own Escape handler never sees the key.
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") next()
      if (e.key === "ArrowLeft") back()
      if (e.key === "Escape") onClose()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  })

  const arrowSx = {
    display: { xs: "none", sm: "inline-flex" },
    color: "#fff",
    border: "1px solid rgba(255, 255, 255, 0.4)",
    "&.Mui-disabled": { opacity: 0.3, color: "#fff" },
  }

  return (
    <Dialog
      open
      fullScreen
      onClose={onClose}
      slotProps={{
        paper: {
          "aria-label": `${data.player}'s ${data.year} Wrapped`,
          sx: {
            bgcolor: "#0b0d10",
            color: "#fff",
            backgroundImage: "none",
            border: 0,
          },
        },
      }}
    >
      <Stack
        direction="row"
        useFlexGap
        spacing={3}
        sx={{ height: "100%", alignItems: "center", justifyContent: "center" }}
      >
        <IconButton
          aria-label="Previous card"
          onClick={back}
          disabled={index === 0}
          sx={arrowSx}
        >
          <ChevronLeftIcon />
        </IconButton>
        <Box
          onClick={(e) => {
            if ((e.target as Element).closest("button")) return
            const frame = e.currentTarget.getBoundingClientRect()
            if (e.clientX < frame.left + frame.width * 0.3) back()
            else next()
          }}
          onTouchStart={(e) => {
            touchX.current = e.touches[0].clientX
          }}
          onTouchEnd={(e) => {
            const moved = e.changedTouches[0].clientX - (touchX.current ?? 0)
            if (Math.abs(moved) < SWIPE_PX) return
            // Stops the tap from counting as well.
            e.preventDefault()
            if (moved < 0) next()
            else back()
          }}
          sx={{
            position: "relative",
            containerType: "inline-size",
            overflow: "hidden",
            cursor: "pointer",
            userSelect: "none",
            bgcolor: look.bg,
            transition: "background-color 300ms",
            width: { xs: "100%", sm: "min(440px, 56dvh)" },
            height: { xs: "100%", sm: "min(880px, 94dvh)" },
            borderRadius: { xs: 0, sm: 4 },
          }}
        >
          <Box sx={ringsSx} />
          <Stack
            direction="row"
            spacing={0.5}
            sx={{
              position: "absolute",
              top: 12,
              left: 12,
              right: 12,
              zIndex: 1,
            }}
          >
            {Array.from({ length: screens }, (_, i) => (
              <Box
                // biome-ignore lint/suspicious/noArrayIndexKey: fixed-length progress segments
                key={i}
                sx={{
                  flex: 1,
                  height: 3,
                  borderRadius: 2,
                  bgcolor: i <= index ? "#fff" : "rgba(255, 255, 255, 0.3)",
                }}
              />
            ))}
          </Stack>
          <IconButton
            aria-label="Close"
            onClick={onClose}
            sx={{
              position: "absolute",
              top: 22,
              right: 6,
              zIndex: 1,
              color: "#fff",
            }}
          >
            <CloseIcon />
          </IconButton>
          <Box
            key={index}
            aria-live="polite"
            sx={{
              position: "absolute",
              inset: 0,
              pt: 9,
              pb: 4,
              px: 3.5,
              display: "flex",
              flexDirection: "column",
              // `safe` keeps the top reachable when a card is taller than the screen.
              justifyContent: "safe center",
              overflowY: "auto",
            }}
          >
            {card ? (
              <WrappedCardView
                card={card}
                accent={look.accent}
                picked={picks[card.id]}
                onPick={(option) => setPicks({ ...picks, [card.id]: option })}
              />
            ) : (
              <Box sx={staggerSx(0)}>
                <ShareCard data={data} look={look} ref={shareRef} />
                <Button
                  fullWidth
                  size="large"
                  startIcon={<IosShareIcon />}
                  onClick={() => {
                    if (shareRef.current) {
                      void shareImage(
                        shareRef.current,
                        `${data.player}-wrapped-${data.year}.png`,
                      )
                    }
                  }}
                  sx={{
                    mt: 2,
                    bgcolor: look.accent,
                    color: look.bg,
                    fontWeight: 750,
                    "&:hover": { bgcolor: "#fff" },
                  }}
                >
                  Share image
                </Button>
              </Box>
            )}
          </Box>
        </Box>
        <IconButton
          aria-label="Next card"
          onClick={next}
          disabled={isLast}
          sx={arrowSx}
        >
          <ChevronRightIcon />
        </IconButton>
      </Stack>
    </Dialog>
  )
}
