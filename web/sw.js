/* Audarr service worker: makes the app installable and opens instantly. Live data (/api) is never cached. */
const SHELL = 'audarr-shell-v1', COVERS = 'audarr-covers-v2';
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (![SHELL, COVERS].includes(k)) await caches.delete(k);
  await self.clients.claim();
})()));
self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  // Numeric album IDs can be reused after a delete, restore or rescan.
  if (url.pathname.includes('/api/v1/mediacover/album/') && !url.searchParams.get('mbid')) return;
  if (url.pathname.includes('/api/v1/mediacover/')) {               // covers: cache first
    e.respondWith(caches.open(COVERS).then(async c => (await c.match(req)) || fetch(req).then(r => { if (r.ok) c.put(req, r.clone()); return r; })));
    return;
  }
  if (url.pathname.includes('/api/') || url.pathname.includes('/rip/') || url.pathname.endsWith('/login') || url.pathname.endsWith('/logout')) return;
  e.respondWith(fetch(req).then(r => {                                // app shell: network first, cache as fallback
    if (r.ok && r.type === 'basic') caches.open(SHELL).then(c => c.put(req, r.clone()));
    return r;
  }).catch(() => caches.match(req).then(m => m || caches.match(new URL('./', self.registration.scope).href))));
});
