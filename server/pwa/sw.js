// KiekeRun Mat service worker: keeps the exercise graphics, the fonts and the last /mat page available when the network drops mid-workout.
// API calls (plan, upload) are never cached.
const C = "kr-mat-v2";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(
  caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== C).map((k) => caches.delete(k)))).then(() => self.clients.claim())));
self.addEventListener("fetch", (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET") return;
  const img = u.pathname.startsWith("/api/mat/img/");
  const font = /(^|\.)(fonts\.googleapis\.com|fonts\.gstatic\.com)$/.test(u.hostname);
  const page = r.mode === "navigate" && u.pathname === "/mat";
  if (img || font) {          // stale-while-revalidate
    e.respondWith(caches.open(C).then(async (c) => {
      const hit = await c.match(r);
      const net = fetch(r).then((res) => { if (res.ok || res.type === "opaque") c.put(r, res.clone()); return res; }).catch(() => hit);
      return hit || net;
    }));
  } else if (page) {          // network first, cached copy only when offline (never cache a login redirect)
    e.respondWith(fetch(r).then((res) => {
      if (res.ok && !res.redirected) { const cp = res.clone(); caches.open(C).then((c) => c.put(r, cp)); }
      return res;
    }).catch(() => caches.match(r)));
  }
});
