/*
 * NirmaanOps field service worker.
 *
 * Caches exactly three things: the /field app shell (HTML and hashed build
 * files), icons, and prompt audio. API responses, uploads and /cockpit are
 * never intercepted, so nothing with a rate, wage or cash figure can land here.
 * The /field HTML must therefore stay free of server-rendered user data.
 *
 * Bump VERSION to discard every cached file.
 */
const VERSION = 'v1';
const SHELL_CACHE = `nirmaanops-shell-${VERSION}`;
const STATIC_CACHE = `nirmaanops-static-${VERSION}`;
const MEDIA_CACHE = `nirmaanops-media-${VERSION}`;
const CURRENT_CACHES = [SHELL_CACHE, STATIC_CACHE, MEDIA_CACHE];

const SHELL_PATHS = ['/field', '/field/capture', '/field/drafts'];
const ICON_FILES = ['/favicon.ico', '/manifest.webmanifest', '/manifest.json'];
const NAVIGATION_TIMEOUT_MS = 3000;
const MAX_STATIC_ENTRIES = 300;

const isShell = (path) => SHELL_PATHS.includes(path);
const isStatic = (path) => path.startsWith('/_next/static/');
const isMedia = (path) =>
  path.startsWith('/icons/') ||
  /^\/prompts\/(mr|hi|en)\//.test(path) ||
  ICON_FILES.includes(path);

/* A redirect here means the sign-in page, which must not pose as /field. */
const isStorable = (response) =>
  Boolean(response) && response.status === 200 && response.type === 'basic' && !response.redirected;

const normalise = (path) => (path.length > 1 ? path.replace(/\/+$/, '') : path);

async function cacheStaticFiles(urls) {
  const cache = await caches.open(STATIC_CACHE);
  await Promise.allSettled(
    urls.map(async (value) => {
      const url = new URL(value, self.location.origin);
      if (url.origin !== self.location.origin || !isStatic(url.pathname)) return;
      if (await cache.match(url.href)) return;
      const response = await fetch(url.href, { credentials: 'same-origin' });
      if (isStorable(response)) await cache.put(url.href, response);
    }),
  );
}

async function storeShell(path, response) {
  const cache = await caches.open(SHELL_CACHE);
  const html = await response.clone().text();
  await cache.put(path, response);
  /* The first visit loads its scripts before this worker takes control. */
  const files = html.match(/\/_next\/static\/[^"'\\\s)<>]+/g) || [];
  await cacheStaticFiles([...new Set(files)]);
}

async function precacheShell() {
  await Promise.allSettled(
    SHELL_PATHS.map(async (path) => {
      const response = await fetch(path, { credentials: 'same-origin', cache: 'no-cache' });
      if (isStorable(response)) await storeShell(path, response);
    }),
  );
}

async function trimStaticCache() {
  const cache = await caches.open(STATIC_CACHE);
  const keys = await cache.keys();
  const excess = keys.slice(0, Math.max(0, keys.length - MAX_STATIC_ENTRIES));
  await Promise.all(excess.map((key) => cache.delete(key)));
}

self.addEventListener('install', (event) => {
  event.waitUntil(precacheShell());
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((name) => name.startsWith('nirmaanops-') && !CURRENT_CACHES.includes(name))
          .map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
});

/* The page reports the build files it loaded, which covers lazy chunks. */
self.addEventListener('message', (event) => {
  const data = event.data;
  if (!data || data.type !== 'CACHE_SHELL' || !Array.isArray(data.urls)) return;
  const urls = data.urls.filter((url) => typeof url === 'string');
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL_CACHE);
      /* Installed while signed out: every shell page redirected, so try again. */
      if (!(await cache.match('/field'))) await precacheShell();
      await cacheStaticFiles(urls);
      await trimStaticCache();
    })(),
  );
});

async function handleNavigation(event, path) {
  const network = fetch(event.request);
  event.waitUntil(
    network
      .then((response) => (isStorable(response) ? storeShell(path, response.clone()) : undefined))
      .catch(() => undefined),
  );
  const cached = await (await caches.open(SHELL_CACHE)).match(path);
  if (!cached) return network;
  return Promise.race([
    network.then((response) => (response.status >= 500 ? cached : response)).catch(() => cached),
    new Promise((resolve) => {
      setTimeout(() => resolve(cached), NAVIGATION_TIMEOUT_MS);
    }),
  ]);
}

async function handleStatic(event) {
  const cache = await caches.open(STATIC_CACHE);
  const cached = await cache.match(event.request.url);
  if (cached) return cached;
  const response = await fetch(event.request);
  if (isStorable(response)) {
    const client = event.clientId ? await self.clients.get(event.clientId) : undefined;
    if (client && new URL(client.url).pathname.startsWith('/field')) {
      event.waitUntil(cache.put(event.request.url, response.clone()));
    }
  }
  return response;
}

async function handleMedia(event) {
  const cache = await caches.open(MEDIA_CACHE);
  const cached = await cache.match(event.request.url);
  const refresh = fetch(event.request).then(async (response) => {
    if (isStorable(response)) await cache.put(event.request.url, response.clone());
    return response;
  });
  if (!cached) return refresh;
  event.waitUntil(refresh.catch(() => undefined));
  return cached;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET' || request.headers.has('range')) return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  const path = normalise(url.pathname);

  if (request.mode === 'navigate') {
    if (isShell(path)) event.respondWith(handleNavigation(event, path));
    return;
  }
  if (isStatic(path)) event.respondWith(handleStatic(event));
  else if (isMedia(path)) event.respondWith(handleMedia(event));
});
