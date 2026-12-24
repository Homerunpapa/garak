// 인터넷이 되면 항상 최신 자료, 안 되면 마지막으로 본 자료를 보여 준다
const C='garak-v1';
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
  if(e.request.method!=='GET'||new URL(e.request.url).origin!==location.origin)return;
  const key=e.request.url.split('?')[0];
  e.respondWith(fetch(e.request,{cache:'no-cache'}).then(r=>{if(r.ok){const c=r.clone();e.waitUntil(caches.open(C).then(k=>k.put(key,c)))}return r}).catch(()=>caches.match(key).then(r=>r||Response.error())));
});
