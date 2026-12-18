// Service worker mínimo: guarda a página offline e ativos estáticos (poupança de dados).
const CACHE = 'aurora-v1';
const ASSETS = ['/css/app.css', '/js/app.js', '/offline.html'];
self.addEventListener('install', e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS))));
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== CACHE).map(x => caches.delete(x))))));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  if (u.pathname.startsWith('/css/') || u.pathname.startsWith('/js/') || u.pathname.startsWith('/icons/')) {
    e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
  } else if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(() => caches.match('/offline.html'))); // dados pessoais nunca são guardados em cache
  }
});
