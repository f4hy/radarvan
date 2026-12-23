import { QueryClient } from "@tanstack/react-query"
import { errorMessage } from "./apiError"

/**
 * One cache for every read. `staleTime` matches the backend, which checks for
 * new games every 60s, so asking sooner returns the same answer. `gcTime` keeps
 * browsing back and forth instant without holding every payload.
 */
export const STALE_TIME_MS = 60_000

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: STALE_TIME_MS,
      gcTime: 10 * 60_000,
      // A stats page is not worth three attempts: one retry covers a dropped
      // connection, and anything past that is the server actually being down,
      // which the error state should say rather than hide behind a spinner.
      retry: 1,
      // The rate limiter is handled in apiConfig.ts (it waits out Retry-After and
      // replays), so a 429 never reaches here as an error.
      refetchOnWindowFocus: true,
    },
    mutations: {
      retry: 0,
    },
  },
})

/**
 * Options for an endpoint where a cache *miss* bills an LLM call
 * (`matchup_commentary`, `bracket_summary`). Every automatic refetch is off,
 * and the answer is kept for the session. Spread this instead of repeating it;
 * `queryClient.test.ts` checks it.
 */
export const BILLED_QUERY_OPTIONS = {
  staleTime: Number.POSITIVE_INFINITY,
  gcTime: Number.POSITIVE_INFINITY,
  refetchOnWindowFocus: false,
  refetchOnMount: false,
  refetchOnReconnect: false,
  retry: false,
} as const

const PENDING_POLL_MS = 5000

/**
 * `refetchInterval` for a billed endpoint that answers `pending: true` while it
 * generates. Polls are free, and a failure answers 502, which ends them.
 */
export function pollWhilePending(query: {
  state: { status: string; data?: { pending?: boolean } }
}): number | false {
  return query.state.status === "success" && query.state.data?.pending
    ? PENDING_POLL_MS
    : false
}

/** A query's error as something worth showing a person. */

export { errorMessage }
