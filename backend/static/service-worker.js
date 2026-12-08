const CACHE_NAME = "routewise-shell-v14";
//cache files for app install
 const APP_SHELL = [
  "/",
  "/static/css/app.css?v=phone-panels-3",
  "/static/js/map.js?v=phone-panels-3",
  "/static/js/connection-status.js",
  "/static/manifest.webmanifest",
  "/static/icons/routewise-192.png",
  "/static/icons/routewise-512.png"
];
const APP_SHELL_PATHS = new Set(APP_SHELL.map(path => new URL(path, self.location.origin).pathname));

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll(APP_SHELL);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const cacheNames = await caches.keys();
    await Promise.all(cacheNames
      .filter(name => name.startsWith("routewise-shell-") && name !== CACHE_NAME)
      .map(name => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);

  if (request.method !== "GET" || url.origin !== self.location.origin || !APP_SHELL_PATHS.has(url.pathname)) {
    return;
  }

  if (request.mode === "navigate" && url.pathname === "/") {
    event.respondWith(fetch(request).then(async response => {
      if (response.ok) {
        const cache = await caches.open(CACHE_NAME);
        await cache.put("/", response.clone());
      }
      return response;
    }).catch(() => caches.match("/")));
    return;
  }

  event.respondWith(caches.match(request).then(cached => cached || fetch(request)));
});







