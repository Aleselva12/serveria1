const CACHE = "cora-mobile-v2";
const SHELL = ["/", "/manifest.webmanifest", "/cora-icon.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith("cora-mobile-") && key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  // OAuth return pages must reach the network; never replace them with the app shell.
  if (url.pathname.startsWith("/google-calendar-callback.") || url.pathname.startsWith("/google-mail-callback.")) return;
  if (request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/backend/")) return;
  // Navigations and version probes must see the current release.
  if (request.mode === "navigate" || url.pathname === "/") {
    event.respondWith(fetch(request, {cache: "no-store"}).then(async response => {
      if (response.ok && url.pathname === "/" && response.headers.get("content-type")?.includes("text/html")) {
        const copy = response.clone();
        await caches.open(CACHE).then(cache => cache.put("/", copy)).catch(() => {});
      }
      return response;
    }).catch(() => caches.match("/")));
    return;
  }
  if (!url.pathname.startsWith("/assets/")) return;
  event.respondWith(caches.open(CACHE).then(async cache => {
    const cached = await cache.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    if (response.ok && !response.headers.get("content-type")?.includes("text/html")) {
      const copy = response.clone();
      await cache.put(request, copy).catch(() => {});
    }
    return response;
  }));
});

self.addEventListener("push", (event) => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch { payload = { body: event.data ? event.data.text() : "" }; }
  const title = payload.title || "Cora";
  const options = {
    body: payload.body || "Hai un nuovo aggiornamento dal server.",
    icon: "/cora-icon.svg",
    badge: "/cora-icon.svg",
    data: { url: payload.url || "/#calendar" },
    tag: payload.tag || "cora",
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data?.url || "/";
  event.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const client of list) {
      if ("focus" in client) {
        client.navigate(url);
        return client.focus();
      }
    }
    return clients.openWindow ? clients.openWindow(url) : undefined;
  }));
});
