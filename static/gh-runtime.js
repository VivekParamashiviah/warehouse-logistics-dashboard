/* Greenhouse runtime for the Warehouse & Logistics board.
   Gives the page the same small interface it used inside Claude (db, user, downloads),
   backed by this site's own API. Live updates are polled every 20 seconds. */
(function () {
  const POLL_MS = 20000;
  const api = async (method, url, body) => {
    const r = await fetch(url, {
      method, credentials: 'same-origin', cache: 'no-store',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (r.status === 401) { location.href = '/login'; throw new Error('signed out'); }
    if (!r.ok) { const e = new Error('request failed ' + r.status); e.status = r.status; throw e; }
    return r.status === 204 ? null : r.json();
  };
  const [collOf, idOf] = [p => p.split('/')[0], p => p.split('/').slice(1).join('/')];

  /* one poller per path, shared by every listener */
  const watchers = {};
  function watch(key, fetcher, cb, err) {
    let w = watchers[key];
    if (!w) {
      w = watchers[key] = { cbs: new Set(), last: undefined, timer: null };
      const tick = async () => {
        try {
          const v = await fetcher(); const s = JSON.stringify(v);
          if (s !== w.last) { w.last = s; w.value = v; w.cbs.forEach(f => { try { f.cb(v) } catch (e) { console.error(e) } }); }
        } catch (e) { w.cbs.forEach(f => f.err && f.err(e)); }
      };
      w.tick = tick; tick(); w.timer = setInterval(tick, POLL_MS);
    } else if (w.value !== undefined) { setTimeout(() => cb(w.value), 0); }
    const entry = { cb, err }; w.cbs.add(entry);
    return () => { w.cbs.delete(entry); if (!w.cbs.size) { clearInterval(w.timer); delete watchers[key]; } };
  }
  const refreshNow = key => { const w = watchers[key]; if (w) w.tick(); };

  const docSnap = (id, res) => ({ id, exists: !!(res && res.exists), data: () => (res && res.data) || {} });
  const collSnap = map => ({ docs: Object.entries(map || {}).map(([id, d]) => ({ id, data: () => d })) });

  const db = {
    doc(path) {
      const c = collOf(path), id = idOf(path), url = `/api/docs/${encodeURIComponent(c)}/${encodeURIComponent(id)}`;
      return {
        get: async () => docSnap(id, await api('GET', url)),
        set: async data => { await api('PUT', url, data); refreshNow('d:' + path); refreshNow('c:' + c); },
        delete: async () => { await api('DELETE', url); refreshNow('d:' + path); refreshNow('c:' + c); },
        onSnapshot: (cb, err) => watch('d:' + path, () => api('GET', url), v => cb(docSnap(id, v)), err),
      };
    },
    collection(name) {
      const url = `/api/docs/${encodeURIComponent(name)}`;
      return { onSnapshot: (cb, err) => watch('c:' + name, () => api('GET', url), v => cb(collSnap(v)), err) };
    },
  };

  let mePromise = null;
  const me = () => (mePromise = mePromise || api('GET', '/api/me'));
  const user = {
    id: async () => (await me()).email,
    isOwner: async () => (await me()).role === 'owner',
    profiles: async ids => api('GET', '/api/profiles?ids=' + encodeURIComponent(ids.join(','))),
    search: async q => api('GET', '/api/people?q=' + encodeURIComponent(q)),
  };

  const downloads = {
    save: async ({ filename, data }) => {
      const a = document.createElement('a'); a.href = URL.createObjectURL(data); a.download = filename;
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    },
  };

  window.claude = { use: async name => ({ db, user, downloads }[name] || null) };

  /* signed-in name + sign out link in the header */
  document.addEventListener('DOMContentLoaded', async () => {
    try {
      const m = await me(); const hr = document.querySelector('.hr'); if (!hr) return;
      const s = document.createElement('span'); s.className = 'who';
      s.innerHTML = `<span></span> · <a href="/logout">Sign out</a>`; s.firstChild.textContent = m.name || m.email;
      hr.appendChild(s);
    } catch (e) { /* not signed in: api() already redirects */ }
  });
})();
