import { expect, test } from "@playwright/test"
import {
  expectClean,
  expectNoErrorBoundary,
  heading,
  watchForProblems,
} from "./harness"
import { mockApi, unmockedReport } from "./mockApi"

/**
 * Every page renders without incident. Slugs and titles are repeated here on
 * purpose: importing the route table would agree with it by construction.
 */
const PAGES: [slug: string, title: string][] = [
  ["matches", "Matches"],
  ["game-night", "Game Night"],
  ["tournaments", "Tournaments"],
  ["bracket", "1v1 Bracket"],
  ["tonight", "Tonight"],
  ["superlatives", "Records"],
  ["team-stats", "Team Stats"],
  ["general-stats", "General Stats"],
  ["composition-predictor", "Composition Predictor"],
  ["powers", "Generals Powers"],
  ["game-length", "Game Length"],
  ["ffa", "Free-For-All"],
  ["wrapped", "Wrapped"],
  ["player-stats", "Player Stats"],
  ["player-profile", "Player Profile"],
  ["head-to-head", "Head to Head"],
  ["player-rating-trend", "Rating Trend"],
  ["map-stats", "Map Stats"],
  ["map-voting", "Map Voting"],
  ["manage-maps", "Manage Maps"],
  ["account", "Account"],
]

/**
 * Pages missing from the sidebar but reachable by URL, on purpose (see rating
 * levels in the root CLAUDE.md). They render their own headings and have no
 * `<h1>`, so check for errors only.
 */
const GATED_PAGES = [
  "player-rating",
  "player-synergy",
  "debug-data",
  "match-netstats",
  "admin-panel",
]

for (const [slug, title] of PAGES) {
  test(`/${slug} renders "${title}"`, async ({ page }) => {
    const problems = watchForProblems(page)
    const mock = await mockApi(page)

    await page.goto(`/${slug}`)

    expect(await heading(page)).toBe(title)
    // After the heading, not instead of it: the heading can render a frame
    // before a chart below it throws.
    await page.waitForLoadState("networkidle")
    await expectNoErrorBoundary(page)
    expectClean(problems)
    expect(
      mock.unmocked,
      `page called endpoints with no fixture: ${unmockedReport(mock)}`,
    ).toEqual([])
  })
}

for (const slug of GATED_PAGES) {
  test(`/${slug} renders without incident`, async ({ page }) => {
    const problems = watchForProblems(page)
    const mock = await mockApi(page)

    await page.goto(`/${slug}`)
    await page.waitForLoadState("networkidle")

    await expectNoErrorBoundary(page)
    expectClean(problems)
    expect(
      mock.unmocked,
      `page called endpoints with no fixture: ${unmockedReport(mock)}`,
    ).toEqual([])
  })
}

test("an unknown path renders the in-app not-found page", async ({ page }) => {
  const problems = watchForProblems(page)
  await mockApi(page)

  await page.goto("/no-such-page")

  expect(await heading(page)).toBe("Page not found")
  await expect(page.getByText("/no-such-page")).toBeVisible()
  await expectNoErrorBoundary(page)
  expectClean(problems)
})
