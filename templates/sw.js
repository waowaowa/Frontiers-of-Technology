/* 前沿科技情报台 · Service Worker（PWA：添加到主屏幕后像 App 一样启动，支持离线翻看已读数据）
 * 缓存策略：
 *   - 数据文件 data/*：网络优先，成功后回写缓存；断网回退缓存
 *   - 页面与静态资源：网络优先（保证拿到最新构建），失败回退缓存
 * 版本号由 src/site.py 在构建时注入，每次构建都会自动清理旧缓存。
 */
const VERSION = 'techintel-__SW_VERSION__';
const SHELL = [
  './',
  'index.html',
  'assets/style.css',
  'assets/app.js',
  'assets/bg.jpg',
  'assets/manifest.webmanifest',
  'assets/icon-192.png',
  'assets/icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.addAll(SHELL))
      .catch(() => undefined)
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== VERSION).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

function cachePut(request, response) {
  if (response && response.ok) {
    const copy = response.clone();
    caches.open(VERSION).then((cache) => cache.put(request, copy)).catch(() => undefined);
  }
  return response;
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  let url;
  try {
    url = new URL(request.url);
  } catch (err) {
    return;
  }
  if (url.origin !== self.location.origin) return;

  const isData = url.pathname.indexOf('/data/') !== -1;

  event.respondWith(
    fetch(request)
      .then((response) => cachePut(request, response))
      .catch(() => {
        return caches.match(request).then((cached) => {
          if (cached) return cached;
          if (isData) return new Response('{}', { status: 503, headers: { 'Content-Type': 'application/json' } });
          if (request.mode === 'navigate') return caches.match('index.html');
          return caches.match('./');
        });
      })
  );
});
