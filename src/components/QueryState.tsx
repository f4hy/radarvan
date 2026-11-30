import RefreshIcon from "@mui/icons-material/Refresh"
import Alert from "@mui/material/Alert"
import AlertTitle from "@mui/material/AlertTitle"
import Box from "@mui/material/Box"
import Button from "@mui/material/Button"
import LinearProgress from "@mui/material/LinearProgress"
import type { UseQueryResult } from "@tanstack/react-query"
import type * as React from "react"
import { errorMessage } from "../lib/apiError"
import { fadeInSx } from "../lib/motion"
import Loading from "./Loading"

/**
 * The three states of a read, in one place.
 *
 * Pages used to spell this as a convention — `data === null` meant loading —
 * which had no room for "failed" at all. A request that errored left the page
 * in its skeleton forever, and on four pages the early `return <Loading />` sat
 * *above* the JSX that mounted the error snackbar, so the failure was never
 * shown to anyone. Whether a page got that right was per-file.
 *
 * `QueryState` renders the error branch itself, so a call site can't skip it,
 * and hands `children` a non-nullable `data` so the success path doesn't carry
 * null checks that only ever existed to model loading.
 */

export function ErrorState(props: {
  error: unknown
  onRetry?: () => void
  /** What failed, in the reader's terms — "Player Stats", "this match". */
  what?: string
}) {
  const text = errorMessage(props.error)
  return (
    <Alert
      severity="error"
      action={
        props.onRetry && (
          <Button
            color="inherit"
            size="small"
            startIcon={<RefreshIcon />}
            onClick={props.onRetry}
          >
            Retry
          </Button>
        )
      }
    >
      <AlertTitle>
        {props.what ? `Couldn't load ${props.what}` : "Something went wrong"}
      </AlertTitle>
      {text}
    </Alert>
  )
}

/**
 * Content that is still showing the previous answer while a new one loads —
 * a query with `placeholderData: keepPreviousData` after a filter toggle.
 * Dimming it under a thin bar keeps the page's shape instead of swapping in
 * a skeleton and jumping the scroll position.
 */
export function Refreshing(props: {
  active: boolean
  children: React.ReactNode
}) {
  return (
    <Box sx={{ position: "relative" }}>
      {props.active && (
        <LinearProgress
          sx={{
            position: "absolute",
            top: -6,
            left: 0,
            right: 0,
            height: 3,
            borderRadius: 2,
            zIndex: 1,
          }}
        />
      )}
      <Box
        aria-busy={props.active}
        sx={{
          opacity: props.active ? 0.5 : 1,
          transition: "opacity 150ms",
          pointerEvents: props.active ? "none" : undefined,
        }}
      >
        {props.children}
      </Box>
    </Box>
  )
}

export default function QueryState<T>(props: {
  query: UseQueryResult<T, unknown>
  what?: string
  /** Override the skeleton — a list page wants its own shape. */
  loading?: React.ReactNode
  children: (data: T) => React.ReactNode
}) {
  const { query } = props
  if (query.isPending) {
    return <>{props.loading ?? <Loading />}</>
  }
  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        what={props.what}
        onRetry={() => void query.refetch()}
      />
    )
  }
  // `isPending` and `isError` are both false, so data is loaded. The cast is
  // the one place this is asserted, instead of every call site testing for a
  // null that only ever meant "still loading".
  // Mounts when the skeleton unmounts, so the content fades in over it
  // instead of cutting.
  return (
    <Box sx={fadeInSx}>
      <Refreshing active={query.isPlaceholderData}>
        {props.children(query.data as T)}
      </Refreshing>
    </Box>
  )
}

/**
 * The early-return form, for a component whose hooks already depend on the
 * data (`useMemo` over the rows, an effect that seeds state from them).
 *
 * Those hooks have to sit above any conditional return, so the render-prop form
 * can't wrap them. Returns the pending/error element when there is one and null
 * when the data is ready, so a call site reads:
 *
 *     const fallback = queryFallback(query, "map stats")
 *     if (fallback) return fallback
 *     const mapStats = query.data as MapStats
 *
 * Prefer `QueryState` where the hooks don't need the data — it hands back a
 * non-nullable value instead of leaving the assertion to the caller.
 */
export function queryFallback<T>(
  query: UseQueryResult<T, unknown>,
  what?: string,
): React.ReactElement | null {
  if (query.isPending) return <Loading />
  if (query.isError) {
    return (
      <ErrorState
        error={query.error}
        what={what}
        onRetry={() => void query.refetch()}
      />
    )
  }
  return null
}
