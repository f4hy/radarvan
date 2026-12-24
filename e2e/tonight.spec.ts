import { expect, test } from "@playwright/test"
import type { ChooseMapResult, DraftResult } from "../src/api/types.gen"
import { wire } from "./fixtures"
import { expectClean, watchForProblems } from "./harness"
import { mockApi } from "./mockApi"

const MAP = "maps/tournament island"
const ROSTER = "players=Skip.CoreDawg.Neo.Syn"

const CHOICE = wire<ChooseMapResult>({
  player_count: 4,
  chosen_map: MAP,
  candidates: [
    {
      map_name: MAP,
      votes: 3,
      vetoes: 0,
      weight: 3,
      eligible: true,
      recently_played: false,
    },
  ],
})

const DRAFT = wire<DraftResult>({
  randomizedAt: "2026-08-29T02:00:00Z",
  assignments: ["Skip", "Neo", "CoreDawg", "Syn"].map((playerName, i) => ({
    playerName,
    team: i < 2 ? 1 : 2,
    positionNumber: i + 1,
    general: i,
  })),
})

test("one roster runs through teams, map and draft, and the link holds it", async ({
  page,
}) => {
  const problems = watchForProblems(page)
  // Skips the draw's animation.
  await page.emulateMedia({ reducedMotion: "reduce" })
  await mockApi(page, {
    "/api/map_vote/4/choose": CHOICE.body,
    "/api/draft/randomize": DRAFT.body,
  })
  await page.goto("/tonight")
  await expect(page.getByRole("heading", { name: "Teams" })).toHaveCount(0)

  await page.getByRole("button", { name: "Everyone" }).click()
  for (const name of ["Skip", "CoreDawg", "Neo", "Syn"]) {
    await page.getByRole("button", { name, exact: true }).click()
  }
  // Past results read in the order the teams are shown.
  await expect(page.getByText("Played before: 5–2")).toBeVisible()
  // The lopsided split would hint at who is rated what.
  await expect(page.getByText("81% – 19%")).toHaveCount(0)

  await page.getByRole("button", { name: "Pick", exact: true }).first().click()
  await page.getByRole("button", { name: "Draw from votes" }).click()
  await expect(page).toHaveURL(/map=/)

  const sent = page.waitForRequest("**/api/draft/randomize")
  await page.getByRole("button", { name: "Randomize" }).click()
  expect((await sent).postDataJSON()).toEqual({
    map_name: MAP,
    players: [
      { name: "Skip", team: 1 },
      { name: "Neo", team: 1 },
      { name: "CoreDawg", team: 2 },
      { name: "Syn", team: 2 },
    ],
  })
  await expect(page.getByText(/^Locked at/)).toBeVisible()

  await page.goto(page.url())
  await expect(page.getByRole("button", { name: "Picked" })).toBeVisible()
  await expect(page.getByLabel("Or pick a map")).toHaveValue(
    "tournament island",
  )
  expectClean(problems)
})

test("changing how many are playing drops the teams and the map", async ({
  page,
}) => {
  await mockApi(page)
  const map = `map=${encodeURIComponent(MAP)}`
  await page.goto(`/tonight?${ROSTER}&teams=Skip.Neo_CoreDawg.Syn&${map}`)
  await expect(
    page.getByRole("button", { name: "Post to Discord" }),
  ).toBeVisible()

  await page.getByRole("button", { name: "Skip", exact: true }).first().click()

  await expect(page).toHaveURL(/players=CoreDawg\.Neo\.Syn$/)
  await expect(page.getByText(/don't make even teams/)).toBeVisible()
})

for (const slug of ["balance-teams", "choose-map", "draft"]) {
  test(`/${slug} still leads somewhere`, async ({ page }) => {
    await mockApi(page)
    await page.goto(`/${slug}`)
    await expect(page).toHaveURL(/\/tonight$/)
    await page.goto(`/?page=${slug}`)
    await expect(page).toHaveURL(/\/tonight$/)
  })
}

test("eight players get two teams, with their history above the map", async ({
  page,
}) => {
  await mockApi(page)
  await page.goto(
    "/tonight?players=Skip.Neo.Syn.Gorn.Modus.Pancake.WildCard.Tytan",
  )
  await expect(page.getByRole("heading", { level: 2 })).toHaveText([
    /^Who's playing/,
    "Teams",
    "Together so far",
    "Map",
    "Positions and generals",
  ])
  await expect(page.getByText(/teams of/)).toHaveCount(0)
  await expect(page.getByText(/in the last 12 months/)).toBeVisible()
})

test("more players than one game holds are asked to trim the list", async ({
  page,
}) => {
  await mockApi(page)
  await page.goto(
    "/tonight?players=Skip.Neo.Syn.Gorn.Modus.Pancake.WildCard.Tytan.CoreDawg",
  )
  await expect(page.getByText(/holds 8 players at most/)).toBeVisible()
  await expect(page.getByRole("heading", { name: "Teams" })).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Map" })).toHaveCount(0)
})
