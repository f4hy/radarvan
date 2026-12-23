import { describe, expect, it } from "vitest"
import { BILLED_QUERY_OPTIONS, queryClient, STALE_TIME_MS } from "./queryClient"

describe("BILLED_QUERY_OPTIONS", () => {
  /**
   * These endpoints bill an LLM call on a cache miss, so any automatic refetch
   * can cost money. Never loosen a flag to fix staleness; to drop a redundant
   * one, remove it here and in the object together.
   */
  it("turns off every automatic refetch", () => {
    expect(BILLED_QUERY_OPTIONS.refetchOnWindowFocus).toBe(false)
    expect(BILLED_QUERY_OPTIONS.refetchOnMount).toBe(false)
    expect(BILLED_QUERY_OPTIONS.refetchOnReconnect).toBe(false)
  })

  it("never retries, so a failure can't bill a second attempt", () => {
    expect(BILLED_QUERY_OPTIONS.retry).toBe(false)
  })

  it("never goes stale, so nothing revalidates it", () => {
    expect(BILLED_QUERY_OPTIONS.staleTime).toBe(Number.POSITIVE_INFINITY)
    expect(BILLED_QUERY_OPTIONS.gcTime).toBe(Number.POSITIVE_INFINITY)
  })
})

describe("query client defaults", () => {
  it("matches the backend's own 60s corpus poll", () => {
    // Not a taste call: `@derived(on=CORPUS)` revalidates its token on a 60s DB
    // poll, so an answer younger than that is one the server would have
    // recomputed from identical inputs.
    expect(STALE_TIME_MS).toBe(60_000)
    expect(queryClient.getDefaultOptions().queries?.staleTime).toBe(60_000)
  })

  it("retries a read once, and a mutation never", () => {
    // A write is not safe to replay on the client's own initiative.
    expect(queryClient.getDefaultOptions().queries?.retry).toBe(1)
    expect(queryClient.getDefaultOptions().mutations?.retry).toBe(0)
  })
})
