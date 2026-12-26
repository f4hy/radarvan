// This browser's push notifications. The browser owns the subscription; the
// server only keeps a copy of where to send (radarvan/routes/push.py).

import {
  subscribeApiPushSubscribePost,
  unsubscribeApiPushUnsubscribePost,
} from "../api/sdk.gen"

export type PushState =
  | "on"
  | "off"
  | "blocked"
  // iPhones and iPads allow push only for a site opened from the home screen.
  | "needs-install"
  | "unsupported"

function isAppleMobile(): boolean {
  // An iPad calls itself a Mac, but no Mac has a touch screen.
  return (
    /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1)
  )
}

function isInstalled(): boolean {
  return window.matchMedia("(display-mode: standalone)").matches
}

async function currentSubscription(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration()
  return (await registration?.pushManager.getSubscription()) ?? null
}

export async function readPushState(): Promise<PushState> {
  if (isAppleMobile() && !isInstalled()) return "needs-install"
  if (
    !("serviceWorker" in navigator) ||
    !("PushManager" in window) ||
    !("Notification" in window)
  ) {
    return "unsupported"
  }
  if (Notification.permission === "denied") return "blocked"
  return (await currentSubscription()) ? "on" : "off"
}

export async function turnOnPush(publicKey: string): Promise<void> {
  // First, before any other await: Safari and Firefox only ask in direct
  // response to a tap.
  if ((await Notification.requestPermission()) !== "granted") return
  await navigator.serviceWorker.register("/sw.js")
  const registration = await navigator.serviceWorker.ready
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: publicKey,
  })
  const { endpoint, keys } = subscription.toJSON()
  try {
    await subscribeApiPushSubscribePost({
      body: {
        endpoint: endpoint ?? "",
        p256dh: keys?.p256dh ?? "",
        auth: keys?.auth ?? "",
      },
    })
  } catch (e) {
    // Otherwise this browser would read as "on" while the server sends nothing.
    await subscription.unsubscribe()
    throw e
  }
}

export async function turnOffPush(): Promise<void> {
  const subscription = await currentSubscription()
  if (!subscription) return
  await unsubscribeApiPushUnsubscribePost({
    body: { endpoint: subscription.endpoint },
  })
  await subscription.unsubscribe()
}
