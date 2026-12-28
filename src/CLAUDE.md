# Frontend (`src/`)

## Layout

`lib/` (non-UI: helpers, hooks, contexts), `components/` (shared UI), `features/<nav heading>/` (pages), `api/` (generated, never hand-edit). The app shell stays at the root: `App.tsx`, `index.tsx`, `routes.tsx`, `Menu.tsx`.

- **`features/` buckets are `routes.tsx`'s `HEADING_ORDER`.** A new page goes in the directory named after its nav heading.
- **A page must not import another page**, or it drags that page into its chunk. Shared pieces go in `components/`, like `MatchCard`.

## End-to-end tests (`e2e/`)

- **`npm run test:e2e`: Firefox, no backend, no database.** The API is served from typed fixtures (`e2e/mockApi.ts`) against a preview of the production bundle. pytest owns server behaviour, vitest owns pure functions, and this owns what only a browser can answer: routing, links, error states, caching, keyboard use.
- **Fixtures go through `wire<T>()`** (`e2e/fixtures.ts`), inline mocks too, so a backend model change fails `tsc -p tsconfig.e2e.json`. That config is separate so `src` can't use Node globals.
- **A fixture must be complete.** A missing field can throw in the page and look like an app bug.
- **`mockApi` records unmocked paths** and the smoke test asserts there are none. Register it _before_ a per-test override: Playwright matches routes in reverse order, so a catch-all added last wins.
- **Assert `expectNoErrorBoundary` as well as a clean console.** A caught render error leaves the shell up, so waiting for an `<h1>` can pass.
- **Keep the calendar keyboard test's `networkidle` wait.** The bug it catches appears only once a lazy chunk loads.

## Lint and types

- **Biome `recommended` plus its `react` domain**; `biome.json` holds only deliberate deltas.
- **Keep `reportUnnecessaryDependencies: false`.** Turning it on would flag reset effects (`useEffect(() => setFailed(false), [basename])`), which need that dependency.
- **A `biome-ignore` needs its reason on one line.** A wrapped `//` makes it inert, and Biome then reports `suppressions/unused`.
- **`noArrayIndexKey` is an error.** Use an index key only for purely positional items, with a one-line reason.
- **`noUncheckedIndexedAccess` is off** (88 errors to fix first). Warnings are judgment calls; errors must stay at zero.

## Data fetching

- **Every read goes through TanStack Query**, never a `useEffect`. `lib/queryClient.ts` holds the one cache. `staleTime` is 60s to match the backend's own corpus check.
- **`QueryState` renders the error branch** and hands `children` non-null `data`. Use `queryFallback(query, what)` only where the component's own hooks need the data. Don't add a page-local `loading`/`data === null` pair: it has no way to say "failed".
- **A filter toggle keeps the old answer on screen**, with `placeholderData: keepPreviousData`; `QueryState` dims it. A `queryFallback` page wraps its body in `<Refreshing active={query.isPlaceholderData}>`. Don't do this where the key is _which thing_ is shown: one player's data under another's name misleads.
- **Every failed call throws an `ApiError`** (`lib/apiError.ts`) with the `status` and a readable `message`. The generated types say otherwise, so treat a query's `error` as `unknown` and narrow with `instanceof ApiError`.
- **Spread `BILLED_QUERY_OPTIONS` on the two endpoints that cost money**: `GET /api/matchup_commentary/` and `GET /api/bracket_summary/{id}` bill an LLM call on a cache miss, so any automatic refetch can spend money. `queryClient.test.ts` checks each flag.
- **A read gets an error panel; a write gets a snackbar** (`useErrorSnackbar`). When a write returns the updated resource, `setQueryData` it instead of refetching.
- **A command is a mutation, not a query**: a `useQuery` behind a submit button would fetch as you type.
- **`ErrorBoundary` catches render-time throws**: one around the page in `Menu`, and one around the app with a plain-DOM fallback, since the theme may be what failed.

## API client

- **`@hey-api/openapi-ts`**, configured in `openapi-ts.config.mjs` and run by `gen_client.sh` with its own TypeScript 6, because the generator needs a JS API TypeScript 7 lacks. Functions come from `api/sdk.gen`, `…Options()`/`…QueryKey()` from `api/@tanstack/react-query.gen`, and types from `api/types.gen`.
- **A read is `useQuery(xOptions({ path, query }))`**, which brings its key, so pages asking the same thing share a cache entry. Spread to add options; put a derived view in `select`. Hand-write a key only when it must carry more than the request does (`Bracket.tsx`). Keys aren't typed: use `setQueryData<T>`.
- **Field names are the wire's own, and mixed**: camelCase (`GameNightRecap.matchCount`), snake_case (`MatchInfo.duration_minutes`) and cncstats' PascalCase (`PlayerSummary.Name`), sometimes in one model.
- **Optional fields are `T | null | undefined`: compare with `== null`.** `match.winner !== null && match.winner === match.player_a` is true for an unplayed match where both are `undefined`. The logged-out test is `!status.user`.
- **Dates are `Date`**, parsed by the response transformers. Date _params_ serialize with `toISOString()`, so a date key must be UTC midnight: `new Date("YYYY-MM-DD")`. `useCountdownMs(null)` returns `NaN` on purpose, which keeps an unscheduled match's poll open.
- **Keep `baseUrl` `""` in `lib/apiConfig.ts`.** Relative is same-origin in dev and prod; an absolute URL stops dev sending the session cookie. Its `fetch` also replays 429s after `Retry-After`. Node tests need `client.setConfig({ baseUrl: "http://localhost" })`.
- The client sends its API key on cookie routes too, which is harmless. `adminApi.adminRequest` stays a generic path+method helper because `AdminPanel`'s `SECTIONS` are data.

## Routing

- **`routes.tsx` is the one list of pages**: slug, title, icon, heading, gate and lazy component. It drives the router, the sidebar, the title and `SiteSearch`. A route's `title` is also its `Page`'s `<h1>`.
- **URLs are paths, and the server has to cooperate.** `http_cache.CachedStaticFiles` serves `index.html` for any path that isn't a file, except `/api` and `/assets`, which keep their 404s. `tests/test_spa_fallback.py` holds that.
- **`?page=` links must keep working**: they are all over Discord. `LegacyPageRedirect` translates them, and sends an unknown slug to `DEFAULT_ROUTE`. So don't just rename a slug: one folded into another page goes in `RETIRED_SLUGS` (and `seo.py`'s copy).
- **Navigation is links, not handlers**, so opening in a new tab and copying a link work. Build hrefs with the `lib/links.ts` helpers: a template string breaks on a name like `pc | purple`. `usePlayerNav()` is for the few call sites that aren't links.
- **A query param that matters is `useUrlParam`, not `useState`** (`lib/useUrlState.ts`): the URL is the only copy, so chips, pasted links and Back all work. It pushes history by default; pass `{ replace: true }` for a value that changes continuously or that the page writes itself. Use `useUrlPatch` to write several at once.
- **`SiteSearch` fetches players only once opened**, and an e2e test pins that. Its label avoids the word "player", which would collide with `getByLabel("Player")`.

## Components and pages

- recharts Sankey `nodePadding` is uniform across columns; `node`/`link` accept custom elements receiving layout props; `payload.sourceLinks` detects leaf nodes.
- Use `getColorHex`/`buildPlayerColorMap` from `lib/utils.ts` for player colours; `WinRateRadar` is the shared radar chart (`data: {name, winRate}[]`).
- **`MatchActivityCalendar` needs both nested `<g>`s.** The library clones the outer one and overwrites its `onKeyDown` and `ref`, so interactive props go on the inner one, or Enter silently does nothing.
- Format toggles: a `FORMAT_OPTIONS` array drives the group, the choice goes up as `gameFormat`, and dependent state resets on change.
- `Bracket.tsx`'s `ROUND_CODE` maps the backend's `round_name` to short labels (`WSF-a`), so a new round name in `bracket.py` needs an entry. Shared bracket data comes from `useBracketData()`; don't thread it through props.
- `AdminPanel.tsx`'s tasks are data: a new admin endpoint is a new `SECTIONS` entry. A task that destroys data or bills a call sets `confirmWord`. The backend's `OPS_ADMIN` gate is the real boundary, not the hidden nav item.
- **Matches filters on the server, with the same three params on both endpoints** (`player`/`mapName`/`gameFormat` to `/api/dates` _and_ `/api/matches/by_date`), so a night's count equals what it expands to. Send back the stored map string, not the display name. Night rows are keyed on the filters so open ones refetch.
- **Two forms of the general icon, two of the map image.** `DisplayGeneral` has a name badge; `GeneralAvatar` is the bare logo, for rows that already write the name. `GameMap` is the full article; `MapThumbnail` is the lazy picture for long lists.
- **A map's display name is not unique.** `mapDisplayName` drops leading `[rank]`-style tags, so use `mapFullName` for links, search and tooltips, `mapKey` to join, and `mapLabeler(names)` for a list or picker (it keeps the tag where two maps would read the same). `replay_files.py` has the same split.
- **Map Stats has a reader-side games floor on top of the backend's.** `map_stats.MIN_GAMES` (5) is the server's; the `Min games` toggle is the browsing aid over it, and **search deliberately ignores it** — someone who typed a map's name wants that map however thin it is. A best/worst badge click pins its map past the floor rather than scrolling to a row that isn't rendered, so the scroll waits a render (`scrollTo` state, not an inline `scrollIntoView`).
- **Match details is one timeline, then "More stats".** `MatchTimeline` owns the only clock: win odds, value destroyed, income, the event lanes, the map and the story all read its `minute`, and every track is a `Track` so they share one axis under one playhead. About half of matches have no win curve (free-for-alls, uneven teams, some even ones), so nothing there may depend on it. A new time-based view is another track, not a new tab. The tabs under "More stats" mount only when opened; `Displays` strings are their switch keys and `DISPLAY_LABELS` only shortens the label.
- **Two bars, and they answer different questions.** `WinRateBar` fills by _rate_, so 3-0 and 30-0 draw the same bar; `WinLossVolumeBar` sets the bar's _length_ by games played and splits it by result, for where sample size is the point (Build Orders). Its `max` comes from the set being compared, and a row off that scale (Build Orders' "Other") gets no bar rather than a clamped full one.
- **`WinRateIntervals` shows which differences are real**: dot = rate, bar = 95% Wilson interval, axis zoomed to the data, dashed line at `baseline`. Use it where rates cluster near even; the radar beside it shows overall shape. On FFA numbers pass `baseline` ≈ 1/field size, there and to any `WinRateChip`/`winRateTone`, or every player reads as losing.
- **One fact, one encoding.** Don't add a chart that repeats a number another panel on the page already shows better.
