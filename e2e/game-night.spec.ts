import { expect, test } from "@playwright/test"
import { expectClean, watchForProblems } from "./harness"
import { MATCH, MATCH_OF_THE_NIGHT_BLURB } from "./fixtures"
import { mockApi } from "./mockApi"

test("the match of the night card shows its written blurb", async ({
  page,
}) => {
  const problems = watchForProblems(page)
  await mockApi(page)
  await page.goto("/game-night?date=2026-08-28")
  await expect(page.getByText("Match of the night")).toBeVisible()
  await expect(page.getByText(MATCH_OF_THE_NIGHT_BLURB)).toBeVisible()
  expectClean(problems)
})

test("the match of the night is featured above the smaller cards", async ({
  page,
}) => {
  await mockApi(page)
  await page.goto("/game-night?date=2026-08-28")
  const featured = await page.getByText("Match of the night").boundingBox()
  const tile = await page.getByText("Longest game").boundingBox()
  if (!featured || !tile) throw new Error("both cards should be on the page")
  expect(featured.y).toBeLessThan(tile.y)
})

test("games are numbered in the order they were played", async ({ page }) => {
  await mockApi(page)
  // Newest first, as the API sends them.
  await page.route("**/api/matches/by_date/**", (route) =>
    route.fulfill({
      json: {
        matches: [
          { ...MATCH.body, id: 2, timestamp: "2026-08-29T03:00:00Z" },
          { ...MATCH.body, id: 1, timestamp: "2026-08-29T02:00:00Z" },
        ],
      },
    }),
  )
  const asked: string[] = []
  await page.route("**/api/narrative/**", (route) => {
    asked.push(route.request().url().split("/").at(-1) ?? "")
    return route.fallback()
  })
  await page.goto("/game-night?date=2026-08-28")
  await page.getByText("Game by game").click()
  await expect(page.getByText("Game 1", { exact: true })).toBeVisible()
  await expect.poll(() => asked).toEqual(["1", "2"])
})
