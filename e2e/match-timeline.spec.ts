import { expect, test } from "@playwright/test"
import * as fx from "./fixtures"
import { expectClean, expectNoErrorBoundary, watchForProblems } from "./harness"
import { mockApi, unmockedReport } from "./mockApi"

test("the story, the odds and the playhead share one clock", async ({
  page,
}) => {
  const problems = watchForProblems(page)
  const mock = await mockApi(page)
  await page.goto("/match/1")

  // Ends with the last thing that happened, not the curve's rounded-up sample.
  await expect(page.getByText("0:00 / 9:48")).toBeVisible()

  const beat = page.getByRole("button", { name: /4:00.*Turning point/ })
  await beat.click()
  await expect(page.getByText("4:00 / 9:48")).toBeVisible()
  await expect(beat).toHaveAttribute("aria-current", "step")
  // Team B won, so the odds shown are team B's.
  await expect(page.getByText("Skip: 30% to win")).toBeVisible()
  await expect(page.getByText("Earned: $8K vs $12K")).toBeVisible()
  for (const amount of ["value destroyed", "income"]) {
    await expect(
      page.getByRole("img", { name: `Cumulative lead in ${amount}` }),
    ).toBeVisible()
  }

  const slider = page.getByRole("slider", { name: "Match time" })
  await slider.press("Shift+ArrowRight")
  await expect(page.getByText("5:00 / 9:48")).toBeVisible()

  await page.getByRole("button", { name: "Play", exact: true }).click()
  await expect(page.getByText("5:00 / 9:48")).toHaveCount(0)
  await page.getByRole("button", { name: "Pause" }).click()

  await page.getByRole("button", { name: "Show all events" }).click()
  await expect(page.getByText("rank ups")).toBeVisible()

  await expect(page.getByRole("tab")).toHaveCount(0)
  await page.getByRole("button", { name: "More stats" }).click()
  await expect(page.getByRole("tab", { name: "Build Order" })).toBeVisible()

  await expectNoErrorBoundary(page)
  expectClean(problems)
  expect(mock.unmocked, unmockedReport(mock)).toEqual([])
})

test("a match without win odds still has its timeline", async ({ page }) => {
  const problems = watchForProblems(page)
  await mockApi(page, {
    "/api/details/": {
      ...(fx.MATCH_DETAILS.body as object),
      winProbOverTime: null,
    },
  })
  await page.goto("/match/1")
  await expect(page.getByText(/No win odds/)).toBeVisible()
  await expect(page.getByText("Value destroyed", { exact: true })).toBeVisible()
  await page.getByRole("button", { name: /2:00.*first blood/ }).click()
  await expect(page.getByText("2:00 / 9:48")).toBeVisible()
  expectClean(problems)
})

test("a match with nothing timed shows its story and no player", async ({
  page,
}) => {
  await mockApi(page, {
    "/api/details/": {
      ...(fx.MATCH_DETAILS.body as object),
      winProbOverTime: null,
      killEvents: [],
      timelineEvents: [],
    },
  })
  await page.goto("/match/1")
  await expect(page.getByText("Skip took it at 9.8 minutes.")).toBeVisible()
  await expect(
    page.getByRole("button", { name: "Play", exact: true }),
  ).toHaveCount(0)
})
