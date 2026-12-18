// 在页面读取主题和列布局之前执行。仅补齐本浏览器尚未设置的项。
(function (saved, keys, pattern) {
  'use strict';
  const known = new Set(keys), dynamic = new RegExp(pattern);
  let storage, last, sending = false, retryAfter = 0;
  function snapshot() {
    const result = {};
    for (let i = 0; i < storage.length; i++) {
      const key = storage.key(i);
      if (key && (known.has(key) || dynamic.test(key))) {
        const value = storage.getItem(key);
        if (value !== null && value.length <= 24576) result[key] = value;
      }
    }
    return result;
  }
  try {
    storage = window.localStorage;
    for (const [key, value] of Object.entries(saved)) {
      if (storage.getItem(key) === null) storage.setItem(key, value);
    }
    last = snapshot();
  } catch (_) { return; }
  // 首次接入只上报磁盘上还没有的项。其他窗口保持不变的旧值不会覆盖新值。
  for (const key of Object.keys(last)) {
    if (!(key in saved)) delete last[key];
  }
  async function sync() {
    if (sending || Date.now() < retryAfter) return;
    let now;
    try { now = snapshot(); } catch (_) { return; }
    const delta = {};
    for (const key of new Set([...Object.keys(last), ...Object.keys(now)])) {
      if (last[key] !== now[key]) delta[key] = now[key] ?? null;
    }
    if (!Object.keys(delta).length) return;
    sending = true;
    try {
      const response = await fetch('/api/portable/preferences', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify(delta), keepalive:true, signal:AbortSignal.timeout(5000)
      });
      if (!response.ok) throw new Error('preferences');
      last = now;
    } catch (_) { retryAfter = Date.now() + 15000; }
    finally { sending = false; }
  }
  sync();
  setInterval(sync, 2000);
  window.addEventListener('pagehide', sync);
  document.addEventListener('visibilitychange', sync);
})
