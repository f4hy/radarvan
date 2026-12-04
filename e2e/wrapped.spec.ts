import { expect, test } from "@playwright/test"
import { ADMIN_USER } from "./fixtures"
import { expectClean, watchForProblems } from "./harness"
import { mockApi } from "./mockApi"

const LOGGED_IN = { "/api/auth/me": ADMIN_USER.body }

test("a player can walk through their own Wrapped", async ({ page }) => {
  const problems = watchForProblems(page)
  await mockApi(page, LOGGED_IN)
  await page.goto("/wrapped")
  await page.getByRole("button", { name: "Start" }).click()

  await expect(page.getByText("You were at war for")).toBeVisible()
  await page.keyboard.press("ArrowRight")
  await page.getByRole("button", { name: "Neo" }).click()
  await expect(page.getByText("You guessed Neo.")).toBeVisible()
  await page.keyboard.press("ArrowRight")
  await expect(page.getByRole("button", { name: "Share image" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  expectClean(problems)
})

// A refused request alerts the maintainer's webhook, so the page mustn't send one.
test("someone else's Wrapped is not requested before it opens", async ({
  page,
}) => {
  const mock = await mockApi(page, LOGGED_IN)
  await page.goto("/wrapped?player=Neo")
  await expect(page.getByText(/Coming soon.*December 25/)).toBeVisible()
  await expect(page.getByRole("button", { name: "Neo" })).toHaveCount(0)
  expect(mock.calls).not.toContain("/api/wrapped/Neo")
})

test("logged out, the page asks for a login and requests no Wrapped", async ({
  page,
}) => {
  const mock = await mockApi(page)
  await page.goto("/wrapped?player=Neo")
  await expect(
    page.getByRole("button", { name: /Log in with Discord/ }),
  ).toBeVisible()
  expect(mock.calls.filter((c) => c.startsWith("/api/wrapped/"))).toEqual([])
})
