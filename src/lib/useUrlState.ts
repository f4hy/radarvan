import * as React from "react"
import { useSearchParams } from "react-router"

/**
 * For every hook here, **a value equal to the default is not written**, so a
 * shared URL holds only what differs. Changing a default later therefore
 * changes what existing links show.
 */
function withParam(
  params: URLSearchParams,
  key: string,
  value: string | null,
): URLSearchParams {
  const updated = new URLSearchParams(params)
  if (value === null || value === "") {
    updated.delete(key)
  } else {
    updated.set(key, value)
  }
  return updated
}

/**
 * A query parameter as state, with the URL as the only copy, so a chip, a
 * pasted link and Back all work alike. Setting pushes a history entry; pass
 * `replace` for a control that changes continuously, like a search box.
 */
export function useUrlParam(
  key: string,
  opts: { replace?: boolean } = {},
): [string | null, (value: string | null) => void] {
  const [params, setParams] = useSearchParams()
  const replace = opts.replace ?? false
  const value = params.get(key)

  const setValue = React.useCallback(
    (next: string | null) => {
      setParams((prev) => withParam(prev, key, next), { replace })
    },
    [key, replace, setParams],
  )

  return [value, setValue]
}

/**
 * A parameter that must be one of a fixed set; anything else reads as
 * `fallback`, since a URL is untrusted input. Matches on the string form, so
 * `[1, 2, 5]` works and gives back numbers.
 */
export function useUrlChoice<T extends string | number>(
  key: string,
  options: readonly T[],
  fallback: T,
  opts: { replace?: boolean } = {},
): [T, (value: T) => void] {
  const [params, setParams] = useSearchParams()
  const replace = opts.replace ?? false
  const raw = params.get(key)
  const match = options.find((option) => String(option) === raw)
  const value = match ?? fallback

  const setValue = React.useCallback(
    (next: T) => {
      setParams(
        (prev) => withParam(prev, key, next === fallback ? null : String(next)),
        { replace },
      )
    },
    [key, fallback, replace, setParams],
  )

  return [value, setValue]
}

/**
 * A parameter as a number, clamped into range. Clamped, not rejected, so
 * `?minGames=999` shows the strictest view instead of the default.
 */
export function useUrlNumber(
  key: string,
  fallback: number,
  opts: { replace?: boolean; min?: number; max?: number } = {},
): [number, (value: number) => void] {
  const [params, setParams] = useSearchParams()
  const { replace = false, min, max } = opts
  const raw = params.get(key)
  const parsed = raw === null || raw.trim() === "" ? Number.NaN : Number(raw)
  let value = Number.isFinite(parsed) ? parsed : fallback
  if (min !== undefined) value = Math.max(min, value)
  if (max !== undefined) value = Math.min(max, value)

  const setValue = React.useCallback(
    (next: number) => {
      setParams(
        (prev) => withParam(prev, key, next === fallback ? null : String(next)),
        { replace },
      )
    },
    [key, fallback, replace, setParams],
  )

  return [value, setValue]
}

/** A parameter as a checkbox: on when present and not `0` or `false`. */
export function useUrlFlag(
  key: string,
  opts: { replace?: boolean } = {},
): [boolean, (value: boolean) => void] {
  const [params, setParams] = useSearchParams()
  const replace = opts.replace ?? false
  const raw = params.get(key)
  const value = raw !== null && raw !== "0" && raw !== "false"

  const setValue = React.useCallback(
    (next: boolean) => {
      setParams((prev) => withParam(prev, key, next ? "1" : null), { replace })
    },
    [key, replace, setParams],
  )

  return [value, setValue]
}

/**
 * Set several parameters at once; `null` removes one. Needed because
 * `setSearchParams` starts from this render's URL, so two single setters in one
 * tick lose the first. Callers must leave out defaults themselves.
 */
export function useUrlPatch(
  opts: { replace?: boolean } = {},
): (updates: Record<string, string | null>) => void {
  const [, setParams] = useSearchParams()
  const replace = opts.replace ?? false

  return React.useCallback(
    (updates: Record<string, string | null>) => {
      setParams(
        (prev) => {
          let next = prev
          for (const [key, value] of Object.entries(updates)) {
            next = withParam(next, key, value)
          }
          return next
        },
        { replace },
      )
    },
    [replace, setParams],
  )
}

/**
 * A parameter as a record id. Anything but a positive integer reads as absent,
 * so it never reaches an `/api/details/{id}` path.
 */
export function useUrlId(
  key: string,
  opts: { replace?: boolean } = {},
): [number | null, (value: number | null) => void] {
  const [raw, setRaw] = useUrlParam(key, opts)
  const value = raw !== null && /^[1-9]\d*$/.test(raw) ? Number(raw) : null

  const setValue = React.useCallback(
    (next: number | null) => setRaw(next === null ? null : String(next)),
    [setRaw],
  )

  return [value, setValue]
}
