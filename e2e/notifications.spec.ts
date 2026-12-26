import { devices, expect, type Page, test } from "@playwright/test"
import { expectClean, watchForProblems } from "./harness"
import { mockApi } from "./mockApi"

/**
 * The bell in the app bar. Subscribing talks to the browser vendor's push
 * service, so that call and the permission prompt are stubbed; the service
 * worker is the real one.
 */
const SUBSCRIPTION = {
  endpoint: "https://updates.push.services.mozilla.com/wpush/v2/abc",
  keys: { p256dh: "BrowserKey", auth: "BrowserAuth" },
}

async function stubPush(page: Page, permission: "granted" | "denied") {
  await page.addInitScript(
    ({ permission, subscription }) => {
      let answered = false
      let current: object | null = null
      Object.defineProperty(Notification, "permission", {
        get: () => (answered ? permission : "default"),
      })
      Notification.requestPermission = async () => {
        answered = true
        return permission
      }
      PushManager.prototype.getSubscription = async () =>
        current as PushSubscription | null
      PushManager.prototype.subscribe = async () => {
        current = {
          endpoint: subscription.endpoint,
          toJSON: () => subscription,
          unsubscribe: async () => {
            current = null
            return true
          },
        }
        return current as PushSubscription
      }
    },
    { permission, subscription: SUBSCRIPTION },
  )
}

test("turning notifications on and off tells the server", async ({ page }) => {
  const problems = watchForProblems(page)
  await stubPush(page, "granted")
  await mockApi(page)
  const posted: [path: string, body: unknown][] = []
  await page.route("**/api/push/*subscribe", async (route) => {
    const request = route.request()
    posted.push([new URL(request.url()).pathname, request.postDataJSON()])
    await route.fulfill({ status: 204 })
  })
  await page.goto("/tonight")

  await page.getByRole("button", { name: "Notifications" }).click()
  await page.getByRole("button", { name: "Turn on" }).click()
  await page.getByRole("button", { name: "Turn off" }).click()
  await expect(page.getByRole("button", { name: "Turn on" })).toBeVisible()

  expect(posted).toEqual([
    [
      "/api/push/subscribe",
      { endpoint: SUBSCRIPTION.endpoint, ...SUBSCRIPTION.keys },
    ],
    ["/api/push/unsubscribe", { endpoint: SUBSCRIPTION.endpoint }],
  ])
  expectClean(problems)
})

test("a failed subscribe doesn't leave the bell on", async ({ page }) => {
  await stubPush(page, "granted")
  await mockApi(page)
  await page.route("**/api/push/subscribe", (route) =>
    route.fulfill({ status: 503, json: { detail: "Not set up" } }),
  )
  await page.goto("/tonight")

  await page.getByRole("button", { name: "Notifications" }).click()
  await page.getByRole("button", { name: "Turn on" }).click()

  await expect(page.getByText("Not set up")).toBeVisible()
  await expect(page.getByRole("button", { name: "Turn on" })).toBeEnabled()
})

test("refusing permission says how to undo it", async ({ page }) => {
  await stubPush(page, "denied")
  await mockApi(page)
  await page.goto("/tonight")

  await page.getByRole("button", { name: "Notifications" }).click()
  await page.getByRole("button", { name: "Turn on" }).click()

  await expect(page.getByText(/are blocked/)).toBeVisible()
})

test.describe("on an iPhone", () => {
  test.use({
    userAgent: devices["iPhone 15"].userAgent,
    viewport: devices["iPhone 15"].viewport,
  })

  test("the bell explains adding to the home screen", async ({ page }) => {
    await mockApi(page)
    await page.goto("/tonight")
    await page.getByRole("button", { name: "Notifications" }).click()
    await expect(page.getByText(/Add to Home Screen/)).toBeVisible()
    await expect(page.getByRole("button", { name: "Turn on" })).toHaveCount(0)
  })
})
