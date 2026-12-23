import { expect, type Page } from "@playwright/test"

/**
 * Collects console errors and page errors, so every spec can assert there were
 * none. A page can render its heading and still throw in a chart below.
 */
export interface PageProblems {
  consoleErrors: string[]
  pageErrors: string[]
}

export function watchForProblems(page: Page): PageProblems {
  const problems: PageProblems = { consoleErrors: [], pageErrors: [] }
  page.on("console", (msg) => {
    if (msg.type() === "error") problems.consoleErrors.push(msg.text())
  })
  page.on("pageerror", (err) => problems.pageErrors.push(err.message))
  return problems
}

export function expectClean(problems: PageProblems) {
  expect(problems.pageErrors, "uncaught exceptions").toEqual([])
  expect(problems.consoleErrors, "console errors").toEqual([])
}

/**
 * The page didn't fall into its error boundary. Checked separately because a
 * caught render error leaves the shell up, so waiting for an `<h1>` alone can
 * pass.
 */
export async function expectNoErrorBoundary(page: Page) {
  await expect(page.getByText("Something went wrong in this page")).toHaveCount(
    0,
  )
}

/** Wait for the routed page to have settled onto its heading. */
export async function heading(page: Page): Promise<string> {
  const h1 = page.locator("h1").first()
  await h1.waitFor({ state: "visible" })
  return (await h1.textContent()) ?? ""
}
