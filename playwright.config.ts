import { defineConfig, devices } from "@playwright/test"

/**
 * End-to-end tests of the built frontend, in Firefox only. The API is mocked
 * (`e2e/mockApi.ts`), so they need no backend or database; the server's half,
 * like the SPA fallback, is tested in Python.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 3 : undefined,
  reporter: process.env.CI ? [["html"], ["list"]] : "list",
  // A hung page should fail the run, not hold it until the job times out.
  timeout: 30_000,
  expect: { timeout: 10_000 },

  use: {
    baseURL: "http://localhost:4173",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
  },

  projects: [{ name: "firefox", use: { ...devices["Desktop Firefox"] } }],

  // `vite preview` serves the production build — the same bundle that ships,
  // with the same code-splitting, rather than the dev server's module graph.
  webServer: {
    command: "npm run build && npm run preview -- --port 4173 --strictPort",
    url: "http://localhost:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
})
