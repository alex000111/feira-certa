// Feira Certa: guarda os arquivos do app para abrir sem internet.
const CACHE = 'feiracerta-v10';
const FILES = ['./', 'index.html', 'manifest.webmanifest', 'icons/mascote-logo.webp', 'icons/mascote-128.webp', 'icons/icon-192.png', 'icons/icon-512.png', 'icons/icon-maskable-512.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES))); self.skipWaiting(); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});
// O leitor de fotos (tesseract.js) vem do cdn.jsdelivr.net e também fica guardado.
// Rede primeiro (pega versão nova), cache se estiver offline.
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  e.respondWith(
    fetch(e.request).then(r => {
      if (r.ok && (new URL(e.request.url).origin === location.origin || new URL(e.request.url).host === 'cdn.jsdelivr.net')) {
        const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy));
      }
      return r;
    }).catch(() => caches.match(e.request).then(m => m || caches.match('index.html')))
  );
});
