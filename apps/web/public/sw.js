/*
 * The app's service worker (growth backlog G.7.1, G.7.3). It caches nothing: no brand data
 * is ever kept on the device by it. It shows a pushed alert and opens the alert's page in
 * the app when tapped; a link to anywhere but this app is ignored.
 */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  if (!event.data) return;
  let alert;
  try {
    alert = event.data.json();
  } catch {
    return;
  }
  const options = {
    body: typeof alert.body === "string" ? alert.body : "",
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    data: { link: typeof alert.link === "string" ? alert.link : "/" },
  };
  event.waitUntil(self.registration.showNotification(String(alert.title || "Super Grow OS"), options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const link = String(event.notification.data?.link || "/");
  // Only a path inside this app.
  const target = link.startsWith("/") && !link.startsWith("//") ? link : "/";
  event.waitUntil(self.clients.openWindow(target));
});
