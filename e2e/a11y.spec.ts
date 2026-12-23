import { expect, test } from "@playwright/test"
import { mockApi } from "./mockApi"

/**
 * Keyboard use of things that aren't ordinary buttons. The calendar's cells are
 * SVG, and its library spreads its own props over ours, so a cell can look
 * accessible and still ignore Enter. Only pressing the key shows it.
 */

test("the activity calendar is operable by keyboard", async ({ page }) => {
  await mockApi(page)
  await page.goto("/game-night")

  await page.getByRole("button", { name: /All nights/i }).click()

  const cells = page.locator('svg g[role="button"]')
  await expect(cells.first()).toBeVisible()

  // Don't remove this wait. Until the calendar's lazy Tooltip chunk loads,
  // cells keep their own handlers; afterwards the library's props override
  // them. Without the wait this passes against a broken calendar.
  await page.waitForLoadState("networkidle")

  const first = cells.first()
  await expect(first).toHaveAttribute("tabindex", "0")
  // Screen readers get the count and the date, not "group".
  await expect(first).toHaveAttribute(
    "aria-label",
    /\d+ games? on \d{4}-\d{2}-\d{2}/,
  )

  // Not the night already selected, or the assertion would be trivially true.
  const current = new URL(page.url()).searchParams.get("date")
  expect(current, "the page should have landed on a night").toBeTruthy()

  const labels = await cells.evaluateAll((els) =>
    els.map((e) => e.getAttribute("aria-label") ?? ""),
  )
  const otherIndex = labels.findIndex(
    (l) => l.includes("on ") && !l.includes(current as string),
  )
  expect(
    otherIndex,
    "need a second playable night to switch to",
  ).toBeGreaterThanOrEqual(0)
  const date = labels[otherIndex].match(/(\d{4}-\d{2}-\d{2})/)?.[1]

  await cells.nth(otherIndex).focus()
  // Focus alone must not select — otherwise the assertion below would pass on a
  // calendar whose key handler does nothing.
  await expect(page).toHaveURL(new RegExp(`date=${current}`))

  await page.keyboard.press("Enter")

  // Activating a night selects it — the same thing a click does.
  await expect(page).toHaveURL(new RegExp(`date=${date}`))
})

test("nights with no games are not keyboard targets", async ({ page }) => {
  // Only two nights in the fixtures have games, so most cells are empty. An
  // empty cell offering a tab stop would make the calendar 400 stops of nothing.
  await mockApi(page)
  await page.goto("/game-night")
  await page.getByRole("button", { name: /All nights/i }).click()

  const playable = page.locator('svg g[role="button"]')
  await expect(playable.first()).toBeVisible()
  const playableCount = await playable.count()
  const allCells = await page.locator("svg g rect[data-date]").count()

  expect(playableCount).toBeGreaterThan(0)
  expect(
    playableCount,
    "only nights with games should be focusable",
  ).toBeLessThan(allCells)
})

test("the page has one h1 and a labelled nav", async ({ page }) => {
  await mockApi(page)
  await page.goto("/matches")

  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1)
  await expect(
    page.getByRole("navigation", { name: "Primary navigation" }),
  ).toBeVisible()
})
