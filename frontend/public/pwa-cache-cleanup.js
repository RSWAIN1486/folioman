// Migration from the legacy worker that stored portfolio API responses.
self.addEventListener('activate', (event) => {
  event.waitUntil(caches.delete('folioman-api'))
})
