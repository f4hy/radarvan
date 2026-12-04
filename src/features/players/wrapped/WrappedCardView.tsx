import Box from "@mui/material/Box"
import ButtonBase from "@mui/material/ButtonBase"
import Stack from "@mui/material/Stack"
import Typography from "@mui/material/Typography"
import type { WrappedCard, WrappedGuess } from "../../../api/types.gen"
import CountUp from "../../../components/CountUp"
import { GeneralAvatar } from "../../../components/Generals"
import { MapThumbnail } from "../../../components/Map"
import { growInSx, staggerSx } from "../../../lib/motion"

export const HEADLINE_SX = {
  fontWeight: 850,
  lineHeight: 0.98,
  letterSpacing: "-0.035em",
  textWrap: "balance",
} as const

/** The biggest type that keeps the longest word on one line, `width` being the
 * share of the story frame (in cqw) the headline has. */
export function headlineSize(text: string, width: number) {
  const longest = Math.max(...text.split(" ").map((word) => word.length))
  const cap = text.length <= 9 ? 4.6 : text.length <= 16 ? 3.5 : 2.7
  return `min(${cap}rem, ${(width / (longest * 0.64)).toFixed(1)}cqw)`
}

function Guess(props: {
  guess: WrappedGuess
  accent: string
  onPick: (option: string) => void
}) {
  return (
    <>
      <Typography
        component="h2"
        sx={{ ...HEADLINE_SX, fontSize: "2.5rem", ...staggerSx(0) }}
      >
        {props.guess.question}
      </Typography>
      <Stack spacing={1.25} sx={{ mt: 4 }}>
        {props.guess.options.map((option, i) => (
          <ButtonBase
            key={option}
            onClick={() => props.onPick(option)}
            sx={{
              justifyContent: "flex-start",
              minHeight: 54,
              px: 2.5,
              borderRadius: 2,
              border: "2px solid rgba(255, 255, 255, 0.35)",
              fontFamily: "inherit",
              fontSize: "1.15rem",
              fontWeight: 650,
              "&:hover": { borderColor: props.accent },
              ...staggerSx(i + 3),
            }}
          >
            {option}
          </ButtonBase>
        ))}
      </Stack>
    </>
  )
}

/** One screen of the story. `picked` is undefined until a guess is made or skipped. */
export default function WrappedCardView(props: {
  card: WrappedCard
  accent: string
  picked: string | undefined
  onPick: (option: string) => void
}) {
  const { card, accent, picked } = props
  if (card.guess && picked === undefined) {
    return <Guess guess={card.guess} accent={accent} onPick={props.onPick} />
  }
  const rows = card.rows ?? []
  return (
    <>
      {card.general != null && (
        <Box sx={{ mb: 3, ...staggerSx(0) }}>
          <GeneralAvatar general={card.general} size="5.5rem" />
        </Box>
      )}
      {card.mapName && (
        <Box sx={{ mb: 3, ...staggerSx(0) }}>
          <MapThumbnail mapname={card.mapName} size={148} />
        </Box>
      )}
      <Typography sx={{ fontSize: "1.2rem", fontWeight: 650, ...staggerSx(2) }}>
        {card.eyebrow}
      </Typography>
      <Typography
        component="h2"
        sx={{
          ...HEADLINE_SX,
          fontSize: headlineSize(card.headline, 84),
          color: accent,
          my: 1.5,
          ...staggerSx(6),
        }}
      >
        <CountUp value={card.headline} />
      </Typography>
      {card.guess && picked && (
        <Typography sx={{ fontWeight: 700, mb: 1, ...staggerSx(8) }}>
          {picked === card.guess.answer
            ? "You got it."
            : `You guessed ${picked}.`}
        </Typography>
      )}
      {card.caption && (
        <Typography
          sx={{ fontSize: "1.1rem", lineHeight: 1.45, ...staggerSx(10) }}
        >
          {card.caption}
        </Typography>
      )}
      {rows.length > 0 && (
        <Stack spacing={1.5} sx={{ mt: 3.5 }}>
          {rows.map((row, i) => (
            <Box key={row.label} sx={staggerSx(i + 8)}>
              <Stack
                direction="row"
                sx={{ justifyContent: "space-between", fontWeight: 650 }}
              >
                <span>{row.label}</span>
                <span style={{ fontVariantNumeric: "tabular-nums" }}>
                  {row.value}
                </span>
              </Stack>
              {row.share != null && (
                <Box
                  sx={{
                    mt: 0.5,
                    height: 6,
                    borderRadius: 3,
                    width: `${row.share * 100}%`,
                    bgcolor: accent,
                    ...growInSx,
                  }}
                />
              )}
            </Box>
          ))}
        </Stack>
      )}
    </>
  )
}
