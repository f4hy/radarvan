// Shows announcements pushed by radarvan/push.py, even with the site closed.
// No fetch handler: the site is never served from a cache here.

self.addEventListener("push", (event) => {
  const { title, body, path } = event.data.json()
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: "/img/icon-192.png",
      badge: "/img/notification-badge.png",
      data: { path },
      // A newer message about the same page replaces the old one, with a new alert.
      tag: path,
      renotify: true,
    }),
  )
})

self.addEventListener("notificationclick", (event) => {
  event.notification.close()
  event.waitUntil(self.clients.openWindow(event.notification.data.path))
})
