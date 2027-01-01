'use strict';
/* Vinyl: a Spotify-style front end for the local library.
   Likes, play history and playlists come from the Rust server; recommendations are
   computed here from those plus play counts. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const enc = encodeURIComponent;
const lsGet = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } };

async function api(path, opts = {}) {
  const o = { method: opts.method || 'GET', headers: {} };
  if (opts.body !== undefined) { o.body = JSON.stringify(opts.body); o.headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, o);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).error || m; } catch { /* no body */ } throw new Error(m); }
  return r.status === 204 ? null : r.json();
}

/* section icons for the Settings cards */
const SET_ICON = {
  np: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="2.6"/></svg>',
  discord: '<svg viewBox="0 0 24 24"><path d="M7 7.5c3-1.4 7-1.4 10 0M7 16.5c3 1.4 7 1.4 10 0M7 7.5 4.5 16l3 2 1-1.5M17 7.5 19.5 16l-3 2-1-1.5"/><circle cx="9.5" cy="12" r="1"/><circle cx="14.5" cy="12" r="1"/></svg>',
  sound: '<svg viewBox="0 0 24 24"><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/></svg>',
  folder: '<svg viewBox="0 0 24 24"><path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/></svg>',
  update: '<svg viewBox="0 0 24 24"><path d="M19.5 12a7.5 7.5 0 0 1-13 5.1M4.5 12a7.5 7.5 0 0 1 13-5.1M17.5 3.5v3.6h-3.6M6.5 20.5v-3.6h3.6"/></svg>',
  view: '<svg viewBox="0 0 24 24"><path d="M12 4v16M8 8l4-4 4 4M8 16l4 4 4-4"/></svg>',
  ai: '<svg viewBox="0 0 24 24"><path d="M10.5 5.5c.7 4.6 3.4 7.3 8 8-4.6.7-7.3 3.4-8 8-.7-4.6-3.4-7.3-8-8 4.6-.7 7.3-3.4 8-8zM18 2.5c.3 2 1.5 3.2 3.5 3.5-2 .3-3.2 1.5-3.5 3.5-.3-2-1.5-3.2-3.5-3.5 2-.3 3.2-1.5 3.5-3.5z"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="M12 4 21 19.5H3zM12 10v4.5M12 17.2v.1"/></svg>',
};
const ICON = {
  copy: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M16 8V6.5A2.5 2.5 0 0 0 13.5 4h-7A2.5 2.5 0 0 0 4 6.5v7A2.5 2.5 0 0 0 6.5 16H8" fill="none" stroke="currentColor" stroke-width="2"/></svg>',
  pin: '<svg viewBox="0 0 24 24"><path d="M14.5 3.5l6 6-2 1-2.2 2.2.5 4.3-1.3 1.3-3.3-3.3-5.2 5.2-1-1 5.2-5.2-3.3-3.3 1.3-1.3 4.3.5L13.5 5.5z"/></svg>',
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg>',
  pause: '<svg viewBox="0 0 24 24"><path d="M6 4.5h4v15H6zM14 4.5h4v15h-4z"/></svg>',
  aiStars: '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M10.5 5.5c.7 4.6 3.4 7.3 8 8-4.6.7-7.3 3.4-8 8-.7-4.6-3.4-7.3-8-8 4.6-.7 7.3-3.4 8-8zM18 2.5c.3 2 1.5 3.2 3.5 3.5-2 .3-3.2 1.5-3.5 3.5-.3-2-1.5-3.2-3.5-3.5 2-.3 3.2-1.5 3.5-3.5z"/></svg>',
  reload: '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M20 12a8 8 0 1 1-2.4-5.7M20 3.5v4.7h-4.7"/></svg>',
  heart: '<svg viewBox="0 0 24 24"><path d="M12 20.5s-8.5-5-8.5-11.2A4.7 4.7 0 0 1 12 6.6a4.7 4.7 0 0 1 8.5 2.7c0 6.2-8.5 11.2-8.5 11.2z"/></svg>',
  heartFill: '<svg viewBox="0 0 24 24"><path d="M12 20.5s-8.5-5-8.5-11.2A4.7 4.7 0 0 1 12 6.6a4.7 4.7 0 0 1 8.5 2.7c0 6.2-8.5 11.2-8.5 11.2z"/></svg>',
  more: '<svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M11 4h2v7h7v2h-7v7h-2v-7H4v-2h7z"/></svg>',
  info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9" fill="none"/><path d="M12 11v5M12 7.8v.2"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="m4 12.5 5 5L20 6.5" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  shuffle: '<svg viewBox="0 0 24 24"><path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  repeat: '<svg viewBox="0 0 24 24"><path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  repeat1: '<svg viewBox="0 0 24 24"><path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 0 1-3 3H3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M11 10l1.5-1v6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  vol: '<svg viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
  mute: '<svg viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="m16 9.5 5 5m0-5-5 5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
  queue: '<svg viewBox="0 0 24 24"><path d="M3 6h13M3 11h13M3 16h8M17 14v6l5-3z" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  user: '<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7z"/></svg>',
  radio: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="2.4"/><path d="M7.5 7.5a6.4 6.4 0 0 0 0 9M16.5 7.5a6.4 6.4 0 0 1 0 9M4.6 4.6a10.5 10.5 0 0 0 0 14.8M19.4 4.6a10.5 10.5 0 0 1 0 14.8" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  edit: '<svg viewBox="0 0 24 24"><path d="m4 20 1-4L16.5 4.5l3 3L8 19zM14 7l3 3" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>',
  x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6 6 18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  image: '<svg viewBox="0 0 24 24"><path d="M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="9" cy="9" r="1.6"/></svg>',
  list: '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 11h10M4 16h13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
};

/* ------------------------------------------------------------------ state */

const S = {
  tracks: [], by: new Map(), likes: new Map(), history: [], playlists: [],
  ver: 0, cache: {}, lists: {}, sort: lsGet('vinyl.sort', 'added'), sortDir: lsGet('vinyl.sortDir', null), libFilter: 'all',
  recs: lsGet('vinyl.recs', null), q: '', web: new Map(), pv: new Map(), webItems: {}, picked: new Set(), jobs: [], np: lsGet('vinyl.np', false), lyrics: lsGet('vinyl.lyrics', true),
};
const P = { order: [], pos: -1, ctx: [], userQ: [], shuffle: false, repeat: 'off', cur: null, recorded: false, vol: 70, label: '' };
let audio = $('#audio'), standby = new Audio();
function onPlaybackEvent(event, handler) {
  for (const deck of [audio, standby]) deck.addEventListener(event, e => {
    if (deck === audio) handler(e);
  });
}

const trackOf = id => S.by.get(id) || S.pv.get(id);
/* Songs you don't own are playable as 30 s previews: they live in S.pv under a "pv:" id. */
function registerPv(it) {
  const id = 'pv:' + it.id;
  S.webItems[it.id] = it;
  S.pv.set(id, { id, title: it.title, artist: it.artist, duration: it.preview ? 30 : it.duration, cover: it.thumbnail, preview: it.preview, plays: 0, added: 0, isPv: true, item: it });
  return id;
}
const stash = items => { items.forEach(i => { S.webItems[i.id] = i; }); return items; };
const isLiked = id => S.likes.has(id);
const fmt = s => { s = Math.max(0, Math.round(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return h ? `${h}:${String(m).padStart(2, '0')}:${String(x).padStart(2, '0')}` : `${m}:${String(x).padStart(2, '0')}`; };
const fmtLong = s => { const m = Math.round(s / 60); return m >= 60 ? `${Math.floor(m / 60)} hr ${m % 60} min` : `${m} min`; };
const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? '' : 's'}`;
const hash32 = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; };
const rng = seed => () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const shuffled = (arr, r = Math.random) => { const a = arr.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(r() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };

// Keep each Undo independent. Repeated notices refresh their timer in place.
function toast(msg, { retry = null, undo = null, icon = null } = {}) {
  const box = $('#toasts'), action = undo || retry;
  const previous = !undo && [...box.children].find(t => t.dataset.msg === msg && !t.inert);
  if (previous) {
    previous.refresh(action);
    return;
  }
  const el = document.createElement('div');
  el.className = 'toast-slot';
  const card = document.createElement('div');
  card.className = 'toast';
  el.appendChild(document.createElement('div')).append(card);
  if (!undo) el.dataset.msg = msg;
  const symbol = icon || (retry ? ICON.reload : undo ? ICON.trash : ICON.info);
  card.innerHTML = `<span class="toast-icon" aria-hidden="true">${symbol}</span>
    <span class="toast-text"></span>
    <button class="toast-act" hidden></button>
    <button class="toast-close" aria-label="Dismiss notification">${ICON.x}</button>`;
  $('.toast-text', el).textContent = msg;
  const button = $('.toast-act', el);
  let timer, deadline, remaining;

  function dismiss() {
    if (el.inert) return;
    clearTimeout(timer);
    el.inert = true;
    el.classList.add('leaving');
    // Wait for the stack to close the gap, including interrupted entrances.
    Promise.allSettled(el.getAnimations().map(animation => animation.finished))
      .then(() => el.remove());
  }
  function pause() {
    if (!timer) return;
    clearTimeout(timer);
    timer = null;
    remaining = Math.max(1200, deadline - performance.now());
  }
  function resume() {
    if (el.inert || timer || el.matches(':hover, :focus-within')) return;
    deadline = performance.now() + remaining;
    timer = setTimeout(dismiss, remaining);
  }
  el.dismiss = dismiss;
  el.refresh = callback => {
    pause();
    remaining = callback ? 9000 : Math.min(7000, 3200 + msg.length * 20);
    button.hidden = !callback;
    button.textContent = callback ? (undo ? 'Undo' : 'Retry') : '';
    button.onclick = callback ? () => { dismiss(); callback(); } : null;
    resume();
  };
  el.onmouseenter = pause;
  el.onmouseleave = resume;
  el.addEventListener('focusin', pause);
  el.addEventListener('focusout', () => queueMicrotask(resume));
  $('.toast-close', el).onclick = dismiss;
  box.append(el);
  el.refresh(action);
  // Prefer retiring a passive message over losing a pending action.
  const visible = [...box.children].filter(t => !t.inert);
  if (visible.length > 4) {
    const oldest = visible.find(t => $('.toast-act', t).hidden) || visible[0];
    oldest.dismiss();
  }
}

/* ------------------------------------------------------------------ data */

async function fetchData() {
  const [tracks, likes, history, playlists] = await Promise.all([
    api('/api/library'), api('/api/likes').catch(() => []), api('/api/history').catch(() => []), api('/api/playlists').catch(() => []),
  ]);
  return { tracks, likes, history, playlists };
}
function applyData(d) {
  S.tracks = d.tracks;
  S.by = new Map(d.tracks.map(t => [t.id, t]));
  S.likes = new Map(d.likes.filter(l => S.by.has(l.id)).map(l => [l.id, l.at]));
  S.history = d.history.filter(h => S.by.has(h.id));
  S.playlists = pinSort(d.playlists);
  S.ver++;
}
async function loadSettings() {
  try {
    const s = await api('/api/settings');
    const changed = JSON.stringify(s) !== JSON.stringify(S.settings);
    S.settings = s;
    if (changed && route?.name === 'settings') renderSettings(); // the page may have drawn with defaults first
  } catch { S.settings = S.settings || {}; }
}
/* A tiny fingerprint of the song list; the 30 second poll compares it instead of downloading the library. */
async function fetchSig() { try { return (await api('/api/library/sig')).sig; } catch { return null; } }
async function loadAll() {
  loadSettings(); // not awaited: the library paints first; applyVolume reads it when it arrives
  const sigP = fetchSig(); // asked before the data, so a change while loading is caught by the next poll
  const d = await fetchData();
  S.libSig = await sigP;
  applyData(d);
  lsSet('vinyl.data', d); // the next start paints from this while the server is still answering
}
/* What you can see on screen: if this hasn't changed since the cached copy, there is nothing to redraw. */
const dataSig = d => JSON.stringify([d.tracks.map(t => [t.id, t.title, t.artist, t.album, t.cover]), d.likes.map(l => l.id), d.playlists.map(p => [p.id, p.name, p.track_ids, p.cover, p.pinned, p.description])]);

/* pinned playlists come first (each group keeps its own order) */
const pinSort = list => [...list.filter(p => p.pinned), ...list.filter(p => !p.pinned)];
async function refreshPlaylists() { S.playlists = pinSort(await api('/api/playlists')); S.ver++; renderLibrary(); }

async function toggleLike(id, force) {
  const pt = trackOf(id); if (pt?.isPv) { addPv(pt); return; }
  const want = force ?? !isLiked(id);
  if (want) S.likes.set(id, Date.now() / 1000); else S.likes.delete(id);
  S.ver++;
  syncHearts();
  renderLibrary();
  try { await api(`/api/likes/${enc(id)}`, { method: want ? 'PUT' : 'DELETE' }); }
  catch (e) { if (want) S.likes.delete(id); else S.likes.set(id, Date.now() / 1000); syncHearts(); toast("Couldn't update Liked Songs", { retry: () => toggleLike(id, want) }); return; }
  toast(want ? 'Added to Liked Songs' : 'Removed from Liked Songs', { icon: want ? ICON.heartFill : ICON.check });
  if (route.name === 'liked') renderRoute(true);
}

/* --------------------------------------------------------------- artwork */

function hueOf(t) { return hash32((t.artist || '') + (t.title || '')) % 360; }
function artHTML(t, cls = '') {
  if (!t) return `<div class="art ${cls}"></div>`;
  if (t.cover) return `<div class="art ${cls}"><img class="art-img" src="${esc(t.cover)}" alt="" loading="lazy" decoding="async" onload="this.classList.add('in')" onerror="this.remove()"></div>`;
  const h = hueOf(t);
  return `<div class="art ${cls}" style="background:linear-gradient(135deg,hsl(240 4% ${30 + h % 8}%),hsl(240 4% ${17 + h % 6}%))"><span class="ph">${esc((t.title || '?').trim().charAt(0).toUpperCase())}</span></div>`;
}
function mosaicHTML(ids, cls = '') {
  const ts = ids.map(trackOf).filter(Boolean);
  if (!ts.length) return `<div class="art ${cls}"></div>`;
  if (ts.length < 4) return artHTML(ts[0], cls);
  return `<div class="art ${cls}"><div class="mosaic">${ts.slice(0, 4).map(t => t.cover ? `<div><img class="art-img" src="${esc(t.cover)}" alt="" loading="lazy" decoding="async" onload="this.classList.add('in')" onerror="this.remove()"></div>` : `<div style="background:hsl(240 4% ${26 + hueOf(t) % 8}%)"></div>`).join('')}</div></div>`;
}
new MutationObserver(muts => {
  for (const m of muts) for (const n of m.addedNodes) {
    if (n.nodeType !== 1) continue;
    for (const img of (n.matches?.('img.art-img') ? [n] : n.querySelectorAll?.('img.art-img') || [])) {
      if (img.complete && img.naturalWidth) img.classList.add('in', 'nofade');
    }
  }
}).observe(document.body, { childList: true, subtree: true });
const likedArt = cls => `<div class="art liked ${cls}">${ICON.heartFill}</div>`;

/* ---------------------------------------------------- recommendation engine */

/* Splitting "A, B & C feat. D" into its artists. Some names hold a separator themselves, so those are kept whole:
   the ones listed here, and anything like "X & The Y" or "Tyler, The Creator". */
const WHOLE_NAMES = ['Earth, Wind & Fire', 'Simon & Garfunkel', 'Mumford & Sons', 'Hall & Oates', 'Above & Beyond', 'Chase & Status', 'Brooks & Dunn', 'Emerson, Lake & Palmer', 'Crosby, Stills & Nash', 'Kool & The Gang'];
const WHOLE_RE = new RegExp(`(${[...WHOLE_NAMES].sort((a, b) => b.length - a.length).map(n => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'i');
const SPLIT_RE = /\s*(?:;|,(?!\s*(?:the|jr\.?|sr\.?)\b)|&(?!\s*(?:the|his|her)\b)|\b(?:feat|ft)\b\.?|\bfeaturing\b|\s\(?with\s)\s*/i;
function splitArtists(a) {
  const out = [];
  String(a || '').split(WHOLE_RE).forEach((part, i) => out.push(...(i % 2 ? [part] : part.split(SPLIT_RE))));
  return out.map(n => n.replace(/^[\s([]+|[\s)\]]+$/g, '')).filter(Boolean);
}
/* Everyone on a track: the artist field, then any "(feat. X)" or "(with X)" in the title. */
function artistsOf(t) {
  const guests = [...String(t.title || '').matchAll(/[([](?:feat\.?|ft\.?|featuring|with)\s+([^)\]]+)[)\]]/gi)].flatMap(m => splitArtists(m[1]));
  const seen = new Map();
  for (const n of [...splitArtists(t.artist), ...guests]) if (!seen.has(n.toLowerCase())) seen.set(n.toLowerCase(), n);
  return [...seen.values()];
}
const joinArtists = names => names.length === 2 ? names.join(' & ') : names.join(', '); // two get "&", more get commas
const artistText = t => joinArtists(artistsOf(t)) || 'Unknown artist';
const primaryArtist = a => splitArtists(a)[0] || 'Unknown';
const akey = t => primaryArtist(t.artist).toLowerCase();

/* Builds (and caches per data version) the taste model:
   - affinity: how much you like each artist (plays, likes, recent listening)
   - sim: how related two artists are (shared playlists, played back to back,
     liked together, added in the same import) */
function taste() {
  if (S.cache.taste?.ver === S.ver) return S.cache.taste;
  const now = Date.now() / 1000, aff = new Map(), sim = new Map(), names = new Map(), byArtist = new Map(), appears = new Map();
  const bump = (m, k, v) => m.set(k, (m.get(k) || 0) + v);
  for (const t of S.tracks) {
    const k = akey(t);
    names.set(k, primaryArtist(t.artist));
    (byArtist.get(k) || byArtist.set(k, []).get(k)).push(t);
    for (const n of new Set([primaryArtist(t.artist), ...artistsOf(t)])) {
      const a = n.toLowerCase();
      if (!names.has(a)) names.set(a, n);
      (appears.get(a) || appears.set(a, []).get(a)).push(t);
    }
    bump(aff, k, 1.2 * Math.log1p(t.plays || 0) + (isLiked(t.id) ? 4 : 0));
  }
  for (const h of S.history) {
    const t = trackOf(h.id); if (!t) continue;
    bump(aff, akey(t), 2 * Math.exp(-(now - h.at) / 86400 / 14));
  }
  const link = (a, b, w) => {
    if (a === b) return;
    for (const [x, y] of [[a, b], [b, a]]) { const m = sim.get(x) || sim.set(x, new Map()).get(x); m.set(y, (m.get(y) || 0) + w); }
  };
  for (const pl of S.playlists) {
    const ks = [...new Set((pl.track_ids || []).map(trackOf).filter(Boolean).map(akey))];
    const w = 1 / Math.sqrt(Math.max(1, ks.length));
    for (let i = 0; i < ks.length; i++) for (let j = i + 1; j < ks.length; j++) link(ks[i], ks[j], w);
  }
  for (let i = 1; i < S.history.length; i++) {
    const a = trackOf(S.history[i - 1].id), b = trackOf(S.history[i].id);
    if (a && b && S.history[i].at - S.history[i - 1].at < 1800) link(akey(a), akey(b), 1);
  }
  const likedKs = [...new Set([...S.likes.keys()].map(trackOf).filter(Boolean).map(akey))];
  for (let i = 0; i < likedKs.length; i++) for (let j = i + 1; j < likedKs.length; j++) link(likedKs[i], likedKs[j], 0.3);
  const byAdded = S.tracks.slice().sort((a, b) => a.added - b.added); // same import batch -> likely same taste
  for (let i = 0; i < byAdded.length; i++) for (let j = i + 1; j < Math.min(byAdded.length, i + 4); j++) link(akey(byAdded[i]), akey(byAdded[j]), 0.35);
  const top = [...aff.entries()].filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]).map(([k]) => k);
  const maxAff = Math.max(1, ...aff.values());
  return (S.cache.taste = { ver: S.ver, aff, sim, names, byArtist, appears, top, maxAff });
}

const dayRng = salt => rng(hash32(new Date().toDateString() + salt));

function relatedArtists(k, n = 8) {
  const m = taste().sim.get(k); if (!m) return [];
  return [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, n).map(([x]) => x);
}

/* Scores every track for a set of seed artists (weights). Unheard songs get a bump,
   very recent plays a penalty, and a day-seeded jitter keeps mixes fresh but stable. */
function scoreTracks(seeds, { r = dayRng('x'), exclude = new Set(), novelty = 0.35 } = {}) {
  const T = taste(), now = Date.now() / 1000, lastPlay = new Map();
  for (const h of S.history) lastPlay.set(h.id, h.at);
  const out = [];
  for (const t of S.tracks) {
    if (exclude.has(t.id)) continue;
    const k = akey(t); let s = 0;
    for (const [sk, w] of seeds) {
      if (sk === k) s += w;
      else s += w * 0.7 * Math.min(1, (T.sim.get(sk)?.get(k) || 0) / 2);
    }
    s += 0.25 * (T.aff.get(k) || 0) / T.maxAff;
    if (isLiked(t.id)) s += 0.25;
    if (!t.plays) s += novelty;
    const lp = lastPlay.get(t.id);
    if (lp && now - lp < 3 * 3600) s -= 0.5;
    out.push({ t, s: s + r() * 0.3 });
  }
  return out.sort((a, b) => b.s - a.s);
}

/* Interleaves so the same artist doesn't fill a whole run of the list. */
function spread(scored, n, maxRun = 2) {
  const out = [], left = scored.slice();
  while (out.length < n && left.length) {
    let i = 0;
    const last = out.slice(-maxRun).map(t => akey(t));
    if (last.length === maxRun && last.every(k => k === last[0])) {
      const j = left.findIndex(x => akey(x.t) !== last[0]); if (j >= 0) i = j;
    }
    out.push(left.splice(i, 1)[0].t);
  }
  return out;
}

function similarTo(track, n = 20) {
  const T = taste(), k = akey(track), seeds = new Map([[k, 1]]);
  for (const r of relatedArtists(k, 6)) seeds.set(r, 0.8);
  const scored = scoreTracks(seeds, { r: Math.random, exclude: new Set([track.id]), novelty: 0.1 });
  for (const x of scored) { // closeness in loudness/length is a faint "vibe" signal
    if (track.gain_db != null && x.t.gain_db != null) x.s += 0.15 * Math.max(0, 1 - Math.abs(track.gain_db - x.t.gain_db) / 8);
    x.s += 0.2 * Math.exp(-Math.abs(track.added - x.t.added) / 900);
  }
  scored.sort((a, b) => b.s - a.s);
  return spread(scored, n, 3);
}

function mixes() {
  if (S.cache.mixes?.ver === S.ver) return S.cache.mixes.list;
  const T = taste(), list = [], used = new Set();
  const tops = T.top.slice(0, 12);
  const count = Math.min(3, Math.max(0, Math.ceil(S.tracks.length / 8)), tops.length);
  for (let i = 0; i < count; i++) {
    const seed = tops.find(k => !used.has(k)); if (!seed) break;
    const group = [seed, ...relatedArtists(seed, 3).filter(k => !used.has(k)).slice(0, 2)];
    group.forEach(k => used.add(k));
    const seeds = new Map(group.map((k, j) => [k, j ? 0.8 : 1]));
    const ids = spread(scoreTracks(seeds, { r: dayRng('mix' + i) }), 30).map(t => t.id);
    if (ids.length >= 3) list.push({ n: i, name: `Daily Mix ${i + 1}`, ids, artists: group.map(k => T.names.get(k)) });
  }
  S.cache.mixes = { ver: S.ver, list };
  return list;
}

function shelves() {
  const T = taste(), now = Date.now() / 1000, out = {};
  const seenRecent = [];
  for (let i = S.history.length - 1; i >= 0 && seenRecent.length < 16; i--) if (!seenRecent.includes(S.history[i].id)) seenRecent.push(S.history[i].id);
  out.recent = seenRecent;
  out.mixes = mixes();
  out.topArtists = T.top.slice(0, 12);
  const k0 = T.top[0];
  if (k0) {
    const seeds = new Map([[k0, 0.6], ...relatedArtists(k0, 5).map(k => [k, 1])]);
    out.because = { artist: T.names.get(k0), ids: spread(scoreTracks(seeds, { exclude: new Set(S.tracks.filter(t => akey(t) === k0).map(t => t.id)) }), 12).map(t => t.id) };
    const k1 = T.top.find(k => k !== k0 && k !== T.top[0]) || null;
    if (k1) out.because2 = { artist: T.names.get(k1), ids: spread(scoreTracks(new Map([[k1, 1], ...relatedArtists(k1, 4).map(k => [k, 0.8])]), { exclude: new Set(S.tracks.filter(t => akey(t) === k1).map(t => t.id)) }), 12).map(t => t.id) };
  }
  const seeds = new Map(T.top.slice(0, 8).map((k, i) => [k, 1 - i * 0.08]));
  out.discover = spread(scoreTracks(seeds, { exclude: new Set(S.tracks.filter(t => t.plays || isLiked(t.id)).map(t => t.id)), novelty: 0 }), 12).map(t => t.id);
  out.onRepeat = S.tracks.map(t => {
    let s = 0; for (const h of S.history) if (h.id === t.id) s += Math.exp(-(now - h.at) / 86400 / 10);
    return [t.id, s || (t.plays || 0) * 0.2];
  }).filter(([, s]) => s > 0.15).sort((a, b) => b[1] - a[1]).slice(0, 12).map(([id]) => id);
  const lastAt = new Map(S.history.map(h => [h.id, h.at]));
  out.rediscover = [...S.likes.keys()].filter(id => now - (lastAt.get(id) || 0) > 14 * 86400).sort(() => dayRng('re')() - 0.5).slice(0, 12);
  out.added = S.tracks.slice().sort((a, b) => b.added - a.added).slice(0, 12).map(t => t.id);
  return out;
}

/* --------------------------------------------------------------- playback */

const fadeMode = () => lsGet('vinyl.fadeMode', 'Off');
const fadeQuality = () => lsGet('vinyl.fadeQuality', 'Better');
const fadeSeconds = () => Number(lsGet('vinyl.fadeSeconds', 5));
let prepared = null, overlap = null, promoting = false;

function trackVolume(track) {
  const gain = S.settings?.normalize_volume === false ? 0 : track?.gain_db || 0;
  return (P.vol / 100) ** 2 * Math.min(1, 10 ** (gain / 20));
}

const mixer = new FadeMixer();
for (const event of ['pointerdown', 'keydown']) document.addEventListener(event, () => {
  if (fadeMode() !== 'Off' && mixer.context?.state !== 'running') mixer.unlock();
});
/* During a fade the next song starts on the spare deck. Halfway through, when it has become the louder one,
   the decks swap and it becomes the current song (title, lyrics, queue and all). */
const fadeDecks = () => overlap.swapped ? [audio, standby] : [standby, audio]; // [incoming, outgoing]
function mixVolumes() {
  if (!overlap) { mixer.level(audio, trackVolume(P.cur)); return; }
  const [incoming, outgoing] = fadeDecks();
  mixer.fade(incoming, outgoing, trackVolume(trackOf(overlap.to)), trackVolume(trackOf(overlap.from)), incoming.currentTime, overlap.seconds, !audio.paused);
}
function swapDecks() {
  const incoming = standby;
  standby = audio;
  audio = incoming;
  overlap.swapped = true;
  promoting = true;
  try { next(true); } finally { promoting = false; }
  scheduleTransitions(); pushRemote();
}

function clearTransition() {
  prepared = null;
  overlap = null;
  standby.pause();
  if (standby.hasAttribute('src')) { standby.removeAttribute('src'); standby.load(); }
  mixVolumes();
}

function upcomingId() {
  if (P.repeat === 'one') return null;
  return P.userQ[0] || P.order[P.pos + 1] || (P.repeat === 'all' && P.order[0]);
}

async function chooseOverlap(plan) {
  const edge = (id, side) => api(`/api/tracks/${enc(id)}/crossfade/${plan.quality.toLowerCase()}/${side}`);
  try {
    const [tail, head] = await Promise.all([edge(plan.from, 'outro'), edge(plan.to, 'intro')]);
    if (!Number.isFinite(tail.strength) || !Number.isFinite(head.strength)) return;
    // Give two strong passages less time to compete, and fading passages more room.
    let length = plan.seconds * (1 - 0.65 * Math.min(tail.strength, head.strength));
    if (head.beat && tail.beat && Math.abs(head.beat - tail.beat) < head.beat * .12) {
      length = Math.max(head.beat, Math.round(length / head.beat) * head.beat);
    }
    plan.seconds = Math.min(plan.seconds, length);
  } catch { /* Keep the fixed overlap when either profile is unavailable. */ }
}

function checkTransition() {
  if (overlap) {
    if (audio.paused) return;
    if (!overlap.swapped) {
      if (upcomingId() !== overlap.to) { clearTransition(); pushRemote(); return; } // the queue changed
      if (standby.currentTime >= overlap.seconds / 2) swapDecks();
    }
    if (!overlap) return;
    const [incoming, outgoing] = fadeDecks();
    if (incoming.currentTime >= overlap.seconds || (overlap.swapped && outgoing.ended)) { clearTransition(); pushRemote(); }
    else if (!mixer.nodes.has(incoming)) mixVolumes();
    return;
  }
  if (fadeMode() === 'Off' || audio.paused || audio.seeking || !P.cur || !Number.isFinite(audio.duration)) return;
  const left = audio.duration - audio.currentTime;
  if (left > fadeSeconds() + 25) return;
  const id = upcomingId(), candidate = trackOf(id);
  if (!candidate || candidate.isPv || id === P.cur.id) { if (prepared) clearTransition(); return; }
  if (!prepared || prepared.to !== id || prepared.from !== P.cur.id) {
    clearTransition();
    prepared = { from: P.cur.id, to: id, quality: fadeQuality(), seconds: fadeSeconds() };
    mixer.level(standby, 0);
    standby.preload = 'auto';
    standby.src = `/audio/${enc(id)}`;
    if (fadeMode() === 'Smart') chooseOverlap(prepared);
  }
  if (prepared.starting || standby.readyState < 3 || left < .15 ||
      left > Math.min(prepared.seconds, audio.duration / 3, standby.duration / 3)) return;
  const plan = prepared, incoming = standby;
  plan.starting = true;
  incoming.play().then(() => {
    if (prepared !== plan) return;
    if (audio.paused || audio.seeking || upcomingId() !== id) { clearTransition(); return; }
    overlap = { from: plan.from, to: id, seconds: Math.max(.1, audio.duration - audio.currentTime),
      start: audio.currentTime, swapped: false };
    prepared = null;
    mixVolumes(); pushRemote();
  }).catch(() => { /* Leave ordinary end-of-track advancement in control. */ });
}

onPlaybackEvent('seeking', () => { if (prepared || overlap) { clearTransition(); pushRemote(); } });
/* Pausing holds both songs where they are in the fade; playing carries on from there. (A song also "pauses"
   when it runs out, which must not stop the one fading in.) */
onPlaybackEvent('pause', () => { if (overlap && !audio.ended) { standby.pause(); mixVolumes(); } });
onPlaybackEvent('play', () => {
  if (!overlap) return;
  if (!standby.ended) standby.play().catch(() => { });
  mixVolumes();
});
let fadeTimer;
function scheduleTransitions() {
  clearInterval(fadeTimer);
  if (fadeMode() !== 'Off' && !audio.paused) fadeTimer = setInterval(checkTransition, 50);
}
onPlaybackEvent('play', scheduleTransitions);
onPlaybackEvent('pause', () => clearInterval(fadeTimer));

function applyVolume() {
  mixVolumes();
  const slider = $('#vol'), mute = $('#b-mute'), level = P.vol + '%';
  slider.value = P.vol;
  slider.style.setProperty('--p', level);
  slider.setAttribute('aria-valuetext', level);
  const bubble = $('#vol-level');
  bubble.textContent = level;
  bubble.style.setProperty('--level', P.vol / 100);
  mute.title = P.vol ? 'Mute' : 'Unmute';
  mute.setAttribute('aria-label', mute.title);
  mute.innerHTML = P.vol ? ICON.vol : ICON.mute;
}

function setContext(ids, start = 0, { shuffle = P.shuffle, label = '' } = {}) {
  ids = ids.filter(id => trackOf(id));
  if (!ids.length) return;
  P.ctx = ids; P.label = label; P.userQ = P.userQ.slice();
  if (shuffle !== P.shuffle) { P.shuffle = shuffle; }
  const first = ids[start] ?? ids[0];
  P.order = P.shuffle ? [first, ...shuffled(ids.filter(x => x !== first))] : ids.slice();
  P.pos = P.shuffle ? 0 : Math.max(0, start);
  syncControls();
  loadTrack(P.order[P.pos], true);
}

/* The Now Playing record is either the real-looking vinyl (default) or the ASCII one; only the chosen one runs. */
const record = () => (lsGet('vinyl.record', 'real') === 'ascii' ? 'ascii' : 'real');
function syncRecord() {
  document.body.dataset.record = record();
  if (record() === 'real') { AsciiVinyl.stop(); RealVinyl.show(); RealVinyl.setCover(P.cur?.cover); }
  else if (S.np) { AsciiVinyl.start(() => !audio.paused); AsciiVinyl.setCover(P.cur?.cover); }
  else AsciiVinyl.stop();
}
const wordsOn = () => lsGet('vinyl.words', true) !== false; // word-by-word lyrics
/* Lyric timing nudge, in milliseconds: sound reaches the speakers a little after the player reports it, more over
   Bluetooth, so some people need the lyrics to run a bit ahead (+) or behind (-). */
const lyricOffset = () => (+lsGet('vinyl.lyricOffset', 0) || 0) / 1000;
const lyricTime = () => audio.currentTime + lyricOffset();
const spinCover = () => lsGet('vinyl.spincover', false) === true; // the cover stays still unless asked to turn
document.body.dataset.record = record();
document.body.dataset.spincover = spinCover() ? 'on' : 'off';

/* Smooth scrolling: the mouse wheel glides instead of jumping a notch at a time, in the pages, song lists, lyrics and menus. */
const smoothOn = () => lsGet('vinyl.smooth', true) !== false;
const applySmooth = () => { document.body.dataset.smooth = smoothOn() ? 'on' : 'off'; };
applySmooth();
const SMOOTH_BOXES = '.view, .lib-list, .lyr, .menu, .pick-list, .md.fold.open';
const glide = new WeakMap(); // box -> { to, raf }
function scrollableAbove(el) {
  for (let b = el.closest?.(SMOOTH_BOXES); b; b = b.parentElement?.closest(SMOOTH_BOXES)) {
    if (b.scrollHeight > b.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(b).overflowY)) return b;
  }
  return null;
}
document.addEventListener('wheel', e => {
  if (!smoothOn() || e.ctrlKey || e.shiftKey || e.defaultPrevented || !e.deltaY || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
  const box = scrollableAbove(e.target); if (!box) return;
  if (box._ease) { cancelAnimationFrame(box._ease); box._ease = 0; }  // the user takes over from an eased lyric scroll
  const max = box.scrollHeight - box.clientHeight;
  const g = glide.get(box) || { to: box.scrollTop, raf: 0 };
  if (!g.raf) g.to = box.scrollTop;
  const unit = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? box.clientHeight : 1;
  const next = Math.max(0, Math.min(max, g.to + e.deltaY * unit));
  // at an end, let the wheel pass on (a list inside a page scrolls the page once it can't go further)
  if (next === g.to && (g.to <= 0 || g.to >= max)) { const outer = box.parentElement && scrollableAbove(box.parentElement); if (!outer) return; }
  e.preventDefault();
  g.to = next; glide.set(box, g);
  if (g.raf) return;
  box.style.scrollBehavior = 'auto';
  const step = () => {
    const d = g.to - box.scrollTop;
    if (Math.abs(d) < 0.5) { box.scrollTop = g.to; g.raf = 0; box.style.scrollBehavior = ''; return; }
    box.scrollTop += d * 0.18 + Math.sign(d) * 0.3;
    g.raf = requestAnimationFrame(step);
  };
  g.raf = requestAnimationFrame(step);
}, { passive: false });
function loadTrack(id, autoplay, resumeAt = 0) {
  const t = trackOf(id); if (!t) return;
  if (!promoting) clearTransition();
  P.cur = t; P.recorded = !!t.isPv;
  (record() === 'real' ? RealVinyl : AsciiVinyl).setCover(t.cover);
  lsSet('vinyl.cover', t.cover || null);
  if (t.isPv) { // not in the library yet: download it, then play the real file
    audio.pause(); audio.removeAttribute('src');
    renderBarTrack(); renderNP(); markNow();
    toast(`Downloading ${t.title}…`);
    downloadPv(t).then(real => {
      if (P.cur?.id !== t.id) return; // the user moved on
      if (real) loadTrack(real, autoplay);
      else { toast(`Couldn't download ${t.title}`); next(false); }
    });
    return;
  }
  if (!promoting) audio.src = `/audio/${enc(t.id)}`;
  applyVolume();
  if (resumeAt) audio.addEventListener('loadedmetadata', () => { audio.currentTime = resumeAt; }, { once: true });
  if (autoplay) audio.play().catch(() => { });
  renderBarTrack(); renderNP(); markNow(); mediaSession(); saveStateSoon();
}

function togglePlay() {
  if (!P.cur) { const all = S.tracks.map(t => t.id); if (all.length) setContext(shuffled(all), 0, { shuffle: false, label: 'Your library' }); return; }
  if (audio.paused) audio.play().catch(() => { }); else audio.pause();
}

function next(auto = false) {
  if (P.repeat === 'one' && auto) { audio.currentTime = 0; audio.play().catch(() => { }); return; }
  if (P.userQ.length) { loadTrack(P.userQ.shift(), true); return; }
  if (P.pos + 1 < P.order.length) { P.pos++; loadTrack(P.order[P.pos], true); return; }
  if (P.repeat === 'all' && P.order.length) { P.pos = 0; loadTrack(P.order[0], true); return; }
  audio.pause();
}

function prev() {
  if (audio.currentTime > 3 || P.pos <= 0) { audio.currentTime = 0; return; }
  P.pos--; loadTrack(P.order[P.pos], true);
}

function toggleShuffle() {
  P.shuffle = !P.shuffle;
  const cur = P.cur?.id;
  if (P.shuffle) { P.order = [cur, ...shuffled(P.ctx.filter(x => x !== cur))].filter(Boolean); P.pos = 0; }
  else { P.order = P.ctx.slice(); P.pos = Math.max(0, P.order.indexOf(cur)); }
  syncControls(); renderNP(); saveStateSoon();
}

function queueNext(ids) { P.userQ.unshift(...ids); toast(ids.length > 1 ? `${ids.length} songs play next` : 'Plays next', { icon: ICON.queue }); renderNP(); if (route.name === 'queue') renderRoute(true); saveStateSoon(); }
function queueEnd(ids) { P.userQ.push(...ids); toast(ids.length > 1 ? `${ids.length} songs added to queue` : 'Added to queue', { icon: ICON.queue }); renderNP(); if (route.name === 'queue') renderRoute(true); saveStateSoon(); }

function startRadio(t) {
  const ids = [t.id, ...similarTo(t, 25).map(x => x.id)];
  setContext(ids, 0, { shuffle: false, label: `${t.title} radio` });
  toast(`Started radio for ${t.title}`);
}

function syncControls() {
  pushRemote();
  syncShell(); // the taskbar's Repeat button follows
  $('#b-shuffle').classList.toggle('on', P.shuffle);
  const rp = $('#b-repeat');
  rp.innerHTML = P.repeat === 'one' ? ICON.repeat1 : ICON.repeat;
  rp.classList.toggle('on', P.repeat !== 'off');
  rp.title = { off: 'Repeat', all: 'Repeat all', one: 'Repeat one' }[P.repeat];
  $('#b-lyrics').classList.toggle('on', S.np && S.lyrics);
}

onPlaybackEvent('play', () => { try { navigator.mediaSession.playbackState = 'playing'; } catch { /* unsupported */ } document.body.classList.add('playing'); document.body.classList.remove('paused'); $('#b-play').innerHTML = ICON.pause; $('#b-play').title = 'Pause'; });
onPlaybackEvent('pause', () => { try { navigator.mediaSession.playbackState = 'paused'; } catch { /* unsupported */ } document.body.classList.remove('playing'); document.body.classList.add('paused'); $('#b-play').innerHTML = ICON.play; $('#b-play').title = 'Play'; });
onPlaybackEvent('ended', () => { if (overlap && !overlap.swapped) swapDecks(); else next(true); });
onPlaybackEvent('error', () => { if (P.cur) { toast(`Couldn't play ${P.cur.title}`); setTimeout(() => next(true), 600); } });
let seeking = false;
onPlaybackEvent('timeupdate', () => {
  const d = audio.duration || P.cur?.duration || 0, c = audio.currentTime;
  $('#t-cur').textContent = fmt(c); $('#t-dur').textContent = fmt(d);
  if (!seeking && d) { const p = c / d * 1000; $('#seek').value = p; $('#seek').style.setProperty('--p', p / 10 + '%'); }
  if (P.cur && !P.recorded && d && c >= Math.min(30, d / 2)) recordPlay(P.cur);
  highlightLyric();
  saveStateSoon(4000);
});

function recordPlay(t) {
  P.recorded = true;
  t.plays = (t.plays || 0) + 1;
  S.history.push({ id: t.id, at: Date.now() / 1000 }); S.ver++;
  api(`/api/tracks/${enc(t.id)}/play`, { method: 'POST' }).catch(() => { });
}

$('#b-play').onclick = togglePlay;
$('#b-next').onclick = () => next(false);
$('#b-prev').onclick = prev;
$('#b-shuffle').onclick = toggleShuffle;
$('#b-repeat').onclick = () => cycleRepeat();
$('#b-mute').onclick = () => { if (P.vol) { P.prevVol = P.vol; P.vol = 0; } else P.vol = P.prevVol || 70; applyVolume(); lsSet('vinyl.vol', P.vol); };
const volumeSlider = $('#vol');
function positionVolumeBubble(event) {
  const track = volumeSlider.getBoundingClientRect();
  const x = Math.max(0, Math.min(track.width, event.clientX - track.left));
  $('#vol-level').style.setProperty('--cursor', x + 'px');
}
function followVolumeThumb() {
  $('#vol-level').style.removeProperty('--cursor');
}
volumeSlider.onpointerdown = event => {
  if (!event.isPrimary || event.button !== 0) return;
  const drag = new AbortController();
  const options = { signal: drag.signal, capture: true };
  const finish = () => {
    drag.abort();
    followVolumeThumb();
  };
  positionVolumeBubble(event);
  window.addEventListener('pointermove', e => {
    if (e.pointerId === event.pointerId) positionVolumeBubble(e);
  }, options);
  for (const type of ['pointerup', 'pointercancel', 'blur']) window.addEventListener(type, finish, options);
};
volumeSlider.oninput = e => { P.vol = +e.target.value; applyVolume(); lsSet('vinyl.vol', P.vol); };
$('#seek').addEventListener('input', e => { seeking = true; e.target.style.setProperty('--p', e.target.value / 10 + '%'); $('#t-cur').textContent = fmt(e.target.value / 1000 * (audio.duration || 0)); });
$('#seek').addEventListener('change', e => { if (audio.duration) audio.currentTime = e.target.value / 1000 * audio.duration; seeking = false; });
$('#b-queue').onclick = () => go(route.name === 'queue' ? '#/home' : '#/queue');
// Closed: open Now Playing with the lyrics showing. Open: just show or hide the lyrics and stay there.
$('#b-lyrics').onclick = () => { if (!S.np) { S.np = true; S.lyrics = true; } else S.lyrics = !S.lyrics; applyNPState(); };
$('#bar-track').addEventListener('click', e => { if (e.target.closest('.disc')) { S.np = !S.np; applyNPState(); } });
$('#nav-np').onclick = () => { S.np = !S.np; applyNPState(); };
function applyNPState() {
  document.body.classList.toggle('stage-open', S.np);
  document.body.classList.toggle('lyrics-off', !S.lyrics);
  $('#nav-np')?.classList.toggle('on', S.np);
  lsSet('vinyl.np', S.np); lsSet('vinyl.lyrics', S.lyrics); syncControls();
  syncRecord(); if (S.np) renderNP();
}

/* The phone remote: a QR code opens a page on the phone (same Wi-Fi) that controls this player and can play the sound
   itself. This window stays in charge: it tells the server what is playing, and does what the phone asks (see
   vinyl/system/remote.py). While the phone plays the sound, this window stays quiet but keeps going, so its time,
   lyrics and visuals keep working. */
const remote = { on: false, phones: 0, output: false, v: -1, loop: false, timer: 0 };
function applyRemote(s) {
  if (!s) return;
  remote.on = !!s.enabled; remote.phones = s.phones || 0;
  $('#b-phone')?.classList.toggle('on', remote.on);
  const out = remote.on && !!s.output;
  if (out !== remote.output) { remote.output = out; audio.muted = standby.muted = out; if (out) toast('Playing on your phone'); }
  if (remote.on && !remote.loop) remoteLoop();
}
function pushRemote() {
  if (!remote.on) return;
  clearTimeout(remote.timer);
  remote.timer = setTimeout(async () => {
    const t = P.cur;
    const body = t && !t.isPv ? {
      id: t.id, title: t.title, artist: t.artist, album: t.album || '', cover: t.cover || '', duration: audio.duration || t.duration || 0,
      fade: overlap && { from: overlap.from, to: overlap.to, start: overlap.start, seconds: overlap.seconds, elapsed: fadeDecks()[0].currentTime, at: audio.currentTime || 0 },
      position: audio.currentTime || 0, lyricOffset: lyricOffset(), playing: !audio.paused, shuffle: P.shuffle, repeat: P.repeat,
      queue: [...P.userQ, ...P.order.slice(P.pos + 1)].slice(0, 25).map(trackOf).filter(Boolean).map(x => ({ id: x.id, title: x.title, artist: x.artist, cover: x.cover || '' })),
    } : {};
    try { applyRemote(await api('/api/remote/state', { method: 'POST', body })); } catch { /* the server is gone */ }
  }, 12);
}
['play', 'pause', 'seeked', 'loadedmetadata'].forEach(ev => onPlaybackEvent(ev, pushRemote));
setInterval(pushRemote, 4000); // also keeps the phone's idea of the position honest
function jumpTo(id) {
  const q = P.userQ.indexOf(id);
  if (q >= 0) { P.userQ.splice(0, q + 1); loadTrack(id, true); return; }
  const i = P.order.indexOf(id);
  if (i >= 0) { P.pos = i; loadTrack(id, true); }
}
function remoteCmd(c) {
  switch (c.cmd) {
    case 'play': audio.play().catch(() => { }); break;
    case 'pause': audio.pause(); break;
    case 'toggle': togglePlay(); break;
    case 'next': next(false); break;
    case 'prev': prev(); break;
    case 'seek': if (Number.isFinite(+c.to) && audio.duration) audio.currentTime = Math.max(0, Math.min(audio.duration, +c.to)); break;
    case 'shuffle': toggleShuffle(); break;
    case 'repeat': cycleRepeat(); break;
    case 'select': {
      const key = typeof c.playlist === 'string' ? 'playlist:' + c.playlist : 'all';
      const ids = sourceIds(key).filter(id => S.by.has(id));
      const index = ids.indexOf(c.id);
      if (index >= 0) setContext(ids, index, { label: sourceLabel(key) });
      break;
    }
    case 'lyrics-updated':
      lyricCache.delete(c.id);
      if (S.np && S.lyrics && P.cur?.id === c.id) loadLyrics(P.cur);
      break;
    case 'jump': if (typeof c.id === 'string') jumpTo(c.id); break;
    case 'like': if (P.cur && !P.cur.isPv) toggleLike(P.cur.id); break;
  }
  pushRemote();
}
async function remoteLoop() {
  if (remote.loop) return;
  remote.loop = true;
  let errors = 0;
  while (remote.on) {
    try {
      const r = await api(`/api/remote/poll?v=${remote.v}`);
      errors = 0; remote.v = r.version;
      applyRemote(r);
      for (const c of r.cmds || []) remoteCmd(c);
    } catch { if (++errors >= 5) break; await new Promise(res => setTimeout(res, 2000)); }
  }
  remote.loop = false;
}
/* Other programs on this computer drive the player through /api/control (vinyl/system/control.py). */
async function control(c) {
  const wanted = Array.isArray(c.ids) ? c.ids : [];
  if (c.cmd === 'refresh' || wanted.some(id => !S.by.has(id))) { // changed from outside: reload before using it
    await loadAll(); renderLibrary();
    if (route.name !== 'settings') renderRoute(true);
  }
  const ids = wanted.filter(id => S.by.has(id));
  switch (c.cmd) {
    case 'play':
      if (ids.length) setContext(c.shuffle ? shuffled(ids) : ids, 0, { shuffle: !!c.shuffle, label: c.label || 'Your library' });
      else if (!P.cur) togglePlay();
      else await audio.play().catch(() => { });
      break;
    case 'pause': audio.pause(); break;
    case 'next': next(false); break;
    case 'prev': prev(); break;
    case 'seek': if (Number.isFinite(c.to) && audio.duration) audio.currentTime = Math.max(0, Math.min(audio.duration, c.to)); break;
    case 'volume': if (Number.isFinite(c.level)) { P.vol = Math.round(Math.max(0, Math.min(100, c.level))); applyVolume(); lsSet('vinyl.vol', P.vol); } break;
    case 'shuffle': if (!!c.on !== P.shuffle) toggleShuffle(); break;
    case 'repeat': if (['off', 'all', 'one'].includes(c.mode)) { P.repeat = c.mode; syncControls(); saveStateSoon(); } break;
    case 'queue_next': if (ids.length) queueNext(ids); break;
    case 'queue_end': if (ids.length) queueEnd(ids); break;
    case 'clear_queue': P.userQ = []; renderNP(); if (route.name === 'queue') renderRoute(true); saveStateSoon(); break;
    case 'like': for (const id of ids) await toggleLike(id, c.on !== false); break;
    case 'settings': await loadSettings(); applyVolume(); break;
  }
}
async function controlLoop() {
  for (;;) {
    try {
      const { commands } = await api('/api/control/poll');
      for (const c of commands) {
        try { await control(c); } catch (e) { console.error(e); }
        await new Promise(done => setTimeout(done, 300)); // let playback settle before describing it
        await api('/api/control/result', { method: 'POST', body: { n: c.n, state: {
          playing: !audio.paused, song: P.cur?.id || null, position: audio.currentTime || 0, volume: P.vol, shuffle: P.shuffle,
          repeat: P.repeat, label: P.label, up_next: [...P.userQ, ...P.order.slice(P.pos + 1)].slice(0, 20),
        } } });
      }
    } catch { await new Promise(done => setTimeout(done, 5000)); }
  }
}
async function phoneDialog() {
  let s;
  try { s = await api('/api/remote', { method: 'POST', body: { enabled: true } }); } catch (e) { toast(e.message); return; }
  applyRemote(s); pushRemote();
  const w = $('#modal');
  w.innerHTML = `<div class="modal phone" role="dialog" aria-modal="true" aria-labelledby="ph-title">
    <div class="phone-pair">
      <img class="qr" alt="Scan to open the Vinyl remote" src="/api/remote/qr.svg?t=${Date.now()}">
      <div class="phone-info">
        <h3 id="ph-title">Phone remote</h3>
        <div id="ph-status" role="status"></div>
        <p>Connect your phone to the same Wi-Fi as this computer, then scan the code with your camera.</p>
        <div class="phone-link"><code id="ph-url">${esc(s.url)}</code>
          <button class="icon-btn" data-c="copy" aria-label="Copy remote link" title="Copy remote link">${ICON.copy}</button>
        </div>
      </div>
    </div>
    <details><summary>Having trouble connecting?</summary>
      <p>If Windows asks for network access, allow Vinyl on private networks. You can also copy the link and open it in your phone's browser.</p>
    </details>
    <div class="btns">
      <button class="chip" data-c="stop">Stop sharing</button>
      <button class="chip" data-c="reset" title="Replace the code and invalidate the existing link">New code</button>
      <button class="pill-btn" data-c="">Done</button>
    </div></div>`;
  w.hidden = false;
  const dialog = $('.phone', w), indicator = $('#ph-status', dialog);
  const status = () => {
    const label = !remote.on ? 'Sharing stopped' : remote.output ? 'Playing on your phone' : remote.phones ? `${remote.phones} phone${remote.phones > 1 ? 's' : ''} connected` : 'Waiting for connection';
    if (indicator.textContent !== label) indicator.textContent = label;
    indicator.classList.toggle('connected', remote.on && !!(remote.phones || remote.output));
  };
  status();
  let busy = false;
  const timer = setInterval(async () => {
    if (busy) return;
    try {
      const state = await api('/api/remote');
      if (dialog.isConnected && !busy) { applyRemote(state); status(); }
    } catch { /* Try again on the next poll. */ }
  }, 1500);
  const close = () => {
    clearInterval(timer); w.hidden = true; w.innerHTML = ''; modal.close = null;
    $('#b-phone').focus();
  };
  modal.close = close;
  $('[data-c=""]', dialog).focus();
  w.onclick = async e => {
    const b = e.target.closest('[data-c]');
    if (e.target === w || b?.dataset.c === '') { close(); return; }
    if (!b || busy) return;
    if (b.dataset.c === 'copy') { await copyText(s.url, 'Remote link copied'); return; }
    busy = true;
    try {
      if (b.dataset.c === 'stop') {
        applyRemote(await api('/api/remote', { method: 'POST', body: { enabled: false } }));
        if (dialog.isConnected) close();
        toast('Phone sharing stopped');
      } else if (b.dataset.c === 'reset') {
        s = await api('/api/remote/reset', { method: 'POST' });
        applyRemote(s); pushRemote();
        if (!dialog.isConnected) return;
        $('.qr', dialog).src = `/api/remote/qr.svg?t=${Date.now()}`;
        $('#ph-url', dialog).textContent = s.url;
        status();
      }
    } catch (err) { toast(err.message); }
    finally { busy = false; }
  };
}
$('#b-phone').onclick = phoneDialog;
api('/api/remote').then(applyRemote).catch(() => { }); // sharing may already be on (the page was reloaded)

/* The desktop window shows what is playing in the Windows media overlay, named "Vinyl" (see vinyl/system/smtc.py). */
let overlayTimer = 0;
function pushOverlay() {
  if (!document.body.classList.contains('desktop') && !S.settings?.discord_presence) return; // (the Discord status also needs it, in a browser)
  clearTimeout(overlayTimer);
  overlayTimer = setTimeout(() => {
    const t = P.cur; if (!t) return;
    api('/api/media/state', { method: 'POST', body: { id: t.id, title: t.title, artist: t.artist, album: t.album || '', cover: t.cover ? new URL(t.cover, location.origin).href : '', playing: !audio.paused, position: audio.currentTime || 0, duration: audio.duration || t.duration || 0 } }).catch(() => { });
  }, 150);
}
['play', 'pause', 'seeked', 'loadedmetadata'].forEach(ev => onPlaybackEvent(ev, pushOverlay));
function mediaSession() {
  pushOverlay();
  if (!('mediaSession' in navigator) || !P.cur) return;
  const t = P.cur;
  navigator.mediaSession.metadata = new MediaMetadata({ title: t.title, artist: t.artist, artwork: t.cover ? [{ src: new URL(t.cover, location.origin).href, sizes: '600x600', type: 'image/jpeg' }] : [] });
  for (const [a, f] of [['play', () => audio.play()], ['pause', () => audio.pause()], ['nexttrack', () => next(false)], ['previoustrack', prev], ['stop', () => audio.pause()]]) { try { navigator.mediaSession.setActionHandler(a, f); } catch { /* unsupported */ } }
}

let saveTimer = 0;
function saveStateSoon(gap = 800) {
  if (saveTimer) return;
  saveTimer = setTimeout(() => {
    saveTimer = 0;
    const body = { version: 2, currentId: P.cur?.id || null, position: audio.currentTime || 0, queue: P.ctx.slice(0, 500), upNext: P.userQ, shuffle: P.shuffle, repeat: P.repeat, label: P.label };
    lsSet('vinyl.state', body);
    api('/api/state', { method: 'POST', body }).catch(() => { });
  }, gap);
}

function restoreFrom(st) {
  P.vol = lsGet('vinyl.vol', 70);
  if (st) {
    P.shuffle = !!st.shuffle; P.repeat = ['off', 'all', 'one'].includes(st.repeat) ? st.repeat : 'off';
    P.label = st.label || '';
    const ctx = (st.queue || []).filter(id => S.by.has(id));
    if (st.currentId && S.by.has(st.currentId)) {
      P.ctx = ctx.includes(st.currentId) ? ctx : [st.currentId, ...ctx];
      const cur = st.currentId;
      P.order = P.shuffle ? [cur, ...shuffled(P.ctx.filter(x => x !== cur))] : P.ctx.slice();
      P.pos = Math.max(0, P.order.indexOf(cur));
      P.userQ = (st.upNext || []).filter(id => S.by.has(id) && id !== cur);
      loadTrack(cur, false, st.position || 0);
    }
  }
  applyVolume(); syncControls();
}

/* ------------------------------------------------------------ player bar */

function heartBtn(id, extra = '') {
  const on = isLiked(id);
  return `<button class="heart ${on ? 'on' : ''} ${extra}" data-act="like" data-id="${esc(id)}" title="${on ? 'Remove from Liked Songs' : 'Save to Liked Songs'}" aria-label="${on ? 'Remove from Liked Songs' : 'Save to Liked Songs'}" aria-pressed="${on}">${ICON.heart}</button>`;
}
// One link per artist, separated the same way joinArtists does it.
const artistLink = t => {
  const names = artistsOf(t);
  if (!names.length) names.push('Unknown artist');
  return names.map(n => `<a href="#/artist/${enc(n)}">${esc(n)}</a>`).join(names.length === 2 ? ' &amp; ' : ', ');
};

function renderBarTrack() {
  syncShell();
  const t = P.cur, el = $('#bar-track');
  if (!t) { el.innerHTML = '<div class="disc"><div class="label"></div></div><div class="txt"><div class="empty-note">Nothing playing</div></div>'; return; }
  const cover = t.cover ? `background-image:url('${esc(t.cover)}')` : `background:hsl(240 4% ${30 + hueOf(t) % 8}%)`;
  el.innerHTML = `<div class="disc" title="Now playing"><div class="label" style="${cover}"></div></div><div class="txt"><div class="tt">${esc(t.title)}</div><div class="ta">${t.isPv ? `<span class="newtag">DOWNLOADING</span>${esc(t.artist)}` : artistLink(t)}</div></div>${heartBtn(t.id)}`;
}
function syncHearts() {
  syncShell(); // the taskbar's Like button follows
  $$('.heart[data-id]').forEach(b => {
    const on = isLiked(b.dataset.id);
    b.classList.toggle('on', on); b.setAttribute('aria-pressed', on);
    b.title = on ? 'Remove from Liked Songs' : 'Save to Liked Songs';
  });
}
let markedId = null;
function markNow() {
  // Clicking a song to play it also selects it: once playback moves on, drop that lone selection
  // so the highlight doesn't stay behind on the old song. A selection of several is left alone.
  if (markedId !== P.cur?.id) {
    const sel = $$('.row.sel');
    if (sel.length === 1 && sel[0].dataset.id === markedId) { sel[0].classList.remove('sel'); updateSelBar(); }
    markedId = P.cur?.id;
  }
  $$('.row').forEach(r => r.classList.toggle('now', r.dataset.id === P.cur?.id));
  $$('.lib-item').forEach(r => r.classList.toggle('now', !!r.dataset.playing && r.dataset.playing === P.cur?.id));
}

/* ------------------------------------------------------- now playing panel */

const lyricCache = new Map();
let lyricLines = [], lyricIdx = -1, lyricFor = null;

function renderNP() {
  const el = $('#np'); if (!S.np) return;
  const t = P.cur;
  if (!t) { el.innerHTML = `<div class="np-head">Now playing</div><p class="note">Play something and the record spins up here, with its lyrics.</p>`; return; }
  el.innerHTML = `
    <div class="np-head">${esc(P.label || 'Now playing')}</div>
    <div class="np-title"><div class="tt">${esc(t.title)}</div><div class="np-artist">${t.isPv ? esc(t.artist) + (t.item?.album ? ' · ' + esc(t.item.album) : '') : artistLink(t) + (t.album ? ` · <a href="${albumHref(t)}">${esc(t.album)}</a>` : '')}</div></div>
    ${t.isPv ? `<div class="pv-note">Downloading this song to your library. It starts playing as soon as it is ready.</div>` : ''}
    ${t.isPv || !S.lyrics ? '' : `<div class="np-sec grow"><h4>Lyrics <button class="lyr-btn" id="ai-btn" data-act="ai-sync" hidden>${ICON.aiStars}</button><button class="lyr-btn" data-act="refresh-lyrics" title="Reload lyrics" aria-label="Reload lyrics">${ICON.reload}</button></h4><div id="lyr" class="lyr plain"><p class="note">Loading lyrics…</p></div><button class="lyr-jump" id="lyr-jump" data-act="lyr-jump" hidden></button></div>`}`;
  if (!t.isPv && S.lyrics) loadLyrics(t);
}

async function loadLyrics(t, refresh = false) {
  lyricFor = t.id; lyricLines = []; lyricIdx = -1; lyricBrowsedAt = 0;
  let res = !refresh && lyricCache.get(t.id);
  if (!res) {
    try { res = await api(`/api/tracks/${enc(t.id)}/lyrics${refresh ? '?refresh=1' : ''}`); lyricCache.set(t.id, res); }
    catch { res = { status: 'error' }; }
  }
  if (lyricFor !== t.id) return;
  if (res.ai === 'pending') awaitAiTiming(t);
  showAiButton(res);
  const box = $('#lyr'); if (!box) return;
  if (res.status !== 'found') {
    const msg = { none: 'No lyrics found for this song.', instrumental: 'Instrumental.', disabled: 'Lyrics are turned off.', error: "Couldn't reach the lyrics service." }[res.status] || 'No lyrics.';
    box.innerHTML = `<p class="note">${msg}</p>`; showAiSyncing(res.ai); return;
  }
  if (res.synced?.length) {
    lyricLines = groupLyrics(res.synced);
    box.className = 'lyr';
    box.innerHTML = lyricLines.map((l, i) => lyricLineHTML(l, i)).join('');
    box.onscroll = syncJump;
    highlightLyric();
    showAiSyncing(res.ai);
  } else {
    box.className = 'lyr plain';
    box.innerHTML = String(res.plain || '').split('\n').map(l => `<p>${esc(l) || '&nbsp;'}</p>`).join('');
    showAiSyncing(res.ai);
  }
}
/* A line is one paragraph; with word times (and Word-by-word lyrics on) each word is its own span so it can light up as it is sung. */
/* Syllables, for songs timed at Ultra quality (the aligner gives a time for every letter). English has no
   exact rule, so this splits a word the way it is usually sung: a syllable per vowel sound, a single consonant
   going with the vowel after it and two with a split between them, "-ing" on its own, a silent final e dropped. */
const ONSETS = new Set(['bl', 'br', 'cl', 'cr', 'dr', 'fl', 'fr', 'gl', 'gr', 'pl', 'pr', 'sc', 'sk', 'sl', 'sm', 'sn', 'sp', 'st', 'sw', 'tr', 'tw',
  'th', 'ch', 'sh', 'ph', 'wh', 'kn', 'wr', 'str', 'spr', 'spl', 'scr', 'thr', 'shr', 'chr']);
const isLetter = ch => /[A-Za-z'’]/.test(ch);
const letterCount = tok => (tok.match(/[A-Za-z'’]/g) || []).length;
function syllableStarts(word) {
  const L = word.toLowerCase().replace(/’/g, "'").replace(/[^a-z']/g, ''), n = L.length;
  if (n < 3) return [0];
  const ing = n >= 5 && L.endsWith('ing') ? n - 3 : -1;
  const vowel = i => 'aeiou'.includes(L[i]) || (L[i] === 'y' && i > 0 && !'aeiou\''.includes(L[i - 1]))
    || (L[i] === 'w' && i > 0 && 'aeo'.includes(L[i - 1]) && !(i + 1 < n && 'aeiouy'.includes(L[i + 1])));
  let groups = [];
  for (let i = 0; i < n;) {
    if (!vowel(i)) { i++; continue; }
    const start = i; i++;
    while (i < n && vowel(i) && i !== ing) i++;
    groups.push([start, i - 1]);
  }
  const last = groups[groups.length - 1];
  if (groups.length > 1 && last[0] === last[1]) {
    const e = last[0];
    const silentE = e === n - 1 && L[e] === 'e' && !(e >= 2 && L[e - 1] === 'l' && !'aeiou'.includes(L[e - 2]));
    const silentEd = L[e] === 'e' && e === n - 2 && L[n - 1] === 'd' && !'td'.includes(L[e - 1]);
    const silentEs = L[e] === 'e' && e === n - 2 && L[n - 1] === 's' && !'sxzcgh'.includes(L[e - 1]);
    if (silentE || silentEd || silentEs) groups.pop();
  }
  const starts = [0];
  for (let g = 0; g + 1 < groups.length; g++) {
    let a = groups[g][1] + 1; const b = groups[g + 1][0] - 1;
    while (a <= b && L[a] === "'") a++;  // an apostrophe stays with the syllable before it
    if (a > b) { starts.push(groups[g + 1][0]); continue; }  // two vowel sounds side by side
    if (groups[g + 1][0] === ing) { starts.push(ing > a && L[ing - 1] === L[ing - 2] ? ing - 1 : ing); continue; }  // "walk-ing", "run-ning"
    let from = b;  // the start of the consonants that go with the next vowel
    for (let len = Math.min(3, b - a + 1); len >= 2; len--) if (ONSETS.has(L.slice(b - len + 1, b + 1))) { from = b - len + 1; break; }
    if (from === b && groups[g + 1][0] === n - 1 && L[n - 1] === 'e' && L[b] === 'l' && b - 1 >= a) from = b - 1;  // "lit-tle"
    if (b === a && 'x'.includes(L[a])) from = b + 1;
    starts.push(Math.min(from, groups[g + 1][0]));
  }
  return starts;
}
/* Backing vocals: text in (brackets) is shown small under the line it belongs to, like Apple Music, and lights up
   at its own time, word by word like the main line. A line that is only a bracket, right after a line, joins that line. */
function splitBackup(line, nextT) {
  const text = String(line.text || ''), toks = text.split(/\s+/).filter(Boolean);
  const main = [], subs = [];
  let run = null, depth = 0;
  toks.forEach((tok, k) => {
    if (!run && tok.startsWith('(')) run = { first: k, toks: [] };
    if (run) {
      run.toks.push(tok);
      depth += (tok.match(/\(/g) || []).length - (tok.match(/\)/g) || []).length;
      if (depth <= 0) { subs.push(run); run = null; depth = 0; }
    } else main.push(k);
  });
  if (run) { main.push(...run.toks.map((_, n) => run.first + n)); }  // never closed: just part of the line
  const real = Array.isArray(line.w) && line.w.length === toks.length && line.w.every(x => x != null);
  const raw = real ? line.w : estimateWords(toks, line.t, nextT);
  // when a word stops being sung: its real times say when it starts, so it ends after about as long as it takes to
  // sing it (a held note doesn't keep the fill creeping on); estimated times are all spread out, so those run on
  const unit = k => {
    const c = real && Array.isArray(line.c?.[k]) && line.c[k].length === letterCount(toks[k]) ? line.c[k] : null;
    const next = k + 1 < toks.length ? raw[k + 1] : Infinity;
    const e = !real ? Math.min(next, raw[k] + 1.5) : Math.min(next, c ? c[c.length - 1] + 0.14 : raw[k] + Math.min(1.2, 0.2 + 0.08 * letterCount(toks[k])));
    return { tok: toks[k], t: raw[k], c, e };
  };
  return {
    t: line.t, tokens: main.map(k => toks[k]), units: main.map(unit), est: !real,
    subs: subs.map(r => { const units = r.toks.map((_, n) => unit(r.first + n)); return { text: r.toks.join(' '), t: raw[r.first], e: units[units.length - 1].e, units }; }),
  };
}
/* A line without AI word times still gets the word-by-word fill: its words are spread evenly (longer words
   take longer) across the time the line is sung, which is the gap to the next line, at most 6 seconds. */
function estimateWords(toks, t, nextT) {
  const span = Math.max(0.8, Math.min(6, (nextT ?? t + 4) - t)) * 0.85;
  const weight = toks.map(tok => Math.max(2, tok.replace(/[^\p{L}\p{N}]/gu, '').length));
  const total = weight.reduce((a, b) => a + b, 0) || 1;
  let before = 0;
  return toks.map((_, k) => { const at = t + span * before / total; before += weight[k]; return +at.toFixed(2); });
}
const BACKUP_JOIN_SECONDS = 6; // a bracket-only line this soon after a line is that line's backing vocal
function groupLyrics(lines) {
  const groups = [];
  lines.forEach((line, i) => {
    const g = splitBackup(line, lines[i + 1]?.t);
    const prev = groups[groups.length - 1];
    if (!g.tokens.length && g.subs.length && prev?.tokens.length && line.t - prev.t < BACKUP_JOIN_SECONDS) prev.subs.push(...g.subs);
    else groups.push(g);
  });
  return groups;
}
/* The words of a line as spans the fill can walk through. A word with syllable times is split into one span per
   syllable (inside a wrapper that keeps the word together). */
function unitsHTML(units) {
  return units.map(u => {
    const starts = u.c ? syllableStarts(u.tok) : [0];
    if (starts.length < 2) return `<span class="w" data-t="${u.t}" data-e="${u.e}" data-x="${esc(u.tok)}">${esc(u.tok)}</span>`;
    const at = []; [...u.tok].forEach((ch, i) => { if (isLetter(ch)) at.push(i); });
    const cuts = starts.map((st, n) => n ? at[st] : 0).concat(u.tok.length);
    return `<span class="ww">${starts.map((st, n) => `<span class="w" data-t="${u.c[st]}" data-e="${n + 1 < starts.length ? u.c[starts[n + 1]] : u.e}" data-x="${esc(u.tok.slice(cuts[n], cuts[n + 1]))}">${esc(u.tok.slice(cuts[n], cuts[n + 1]))}</span>`).join('')}</span>`;
  }).join(' ');
}
function lyricLineHTML(g, i) {
  const words = wordsOn();
  const main = g.tokens.length ? `<span class="lmain">${words ? unitsHTML(g.units) : esc(g.tokens.join(' '))}</span>` : '';
  const subs = g.subs.map(x => `<span class="sub${words ? ' words' : ''}" data-t="${x.t}" data-e="${x.e}">${words ? unitsHTML(x.units) : esc(x.text)}</span>`).join('');
  return `<p data-i="${i}" data-t="${g.t}"${words ? ' class="words"' : ''}>${main + subs || '♪'}</p>`;
}
let wordRaf = 0;
/* Lights the words (or syllables) of one run of spans for the time `c`: the ones before are lit, the one being sung fills. */
function fillWords(spans, c) {
  let now = -1;
  for (let k = 0; k < spans.length; k++) { if (+spans[k].dataset.t <= c) now = k; else break; }
  spans.forEach((s, k) => { s.classList.toggle('sung', k < now); s.classList.toggle('now', k === now); });
  if (now < 0) return;
  const a = +spans[now].dataset.t, e = +spans[now].dataset.e;
  // the fill goes on until the word is done, then waits for the next one (held notes and gaps don't keep it creeping)
  spans[now].style.setProperty('--p', Math.max(0, Math.min(1, (c - a) / Math.max(0.12, e - a))).toFixed(3));
}
const SUB_LINGER = 0.6; // a backing vocal stays lit this long after its last word
let tailed = [];
/* Backing vocals under a line can be sung while the next line (or two) has already begun; those stay lit. */
function tickSubs(p, c, isCur) {
  const subs = p._subs || (p._subs = [...p.querySelectorAll('.sub')]);
  let live = false;
  subs.forEach(s => {
    const at = +s.dataset.t - 0.1, next = s.nextElementSibling ? +s.nextElementSibling.dataset.t - 0.1 : Infinity;
    const on = c >= at && c < Math.min(next, +s.dataset.e + SUB_LINGER);
    s.classList.toggle('now', on); s.classList.toggle('sung', c >= Math.min(next, +s.dataset.e + SUB_LINGER));
    if (on) live = true;
    if (s.classList.contains('words')) fillWords([...(s._w || (s._w = s.querySelectorAll('.w')))], c);
  });
  if (!isCur) p.classList.toggle('tail', live);
  return live;
}
function tickWords() {
  wordRaf = 0;
  const box = $('#lyr'), c = lyricTime();
  if (box && lyricLines.length) setLyricLine(c);
  const p = box?.children[lyricIdx];
  if (p) {
    tickSubs(p, c, true);
    if (p.classList.contains('words')) {
      const main = p.querySelector('.lmain');
      if (main) fillWords([...(main._w || (main._w = main.querySelectorAll('.w')))], c);
    }
  }
  const keep = [];
  for (let back = 1; back <= 3 && lyricIdx - back >= 0; back++) {
    const q = box.children[lyricIdx - back];
    if (q?.querySelector('.sub') && tickSubs(q, c, false)) keep.push(q);
  }
  tailed.forEach(q => { if (!keep.includes(q)) q.classList.remove('tail'); });
  tailed = keep;
  if (!audio.paused && S.np) wordRaf = requestAnimationFrame(tickWords);
}
/* AI sync is asked for one song at a time. The button is an icon: its colour and tooltip say
   where this song stands. */
function showAiSyncing(state) {
  $('#lyr')?.classList.toggle('syncing', state === 'pending');
}
function showAiButton(res) {
  const b = $('#ai-btn'); if (!b) return;
  showAiSyncing(res.ai);
  const state = res.ai, missing = res.status === 'none';
  b.hidden = !state;
  const needWords = state === 'used' && ((res.words === false && wordsOn()) || res.better === true); // synced by line only, or at a lower quality than chosen now: offer it again
  b.disabled = !(['ready', 'failed'].includes(state) || needWords) || res.source === 'ai-estimated';
  const labels = missing
    ? { ready: 'Find lyrics with AI', pending: 'Listening…', nothing: 'AI found no lyrics', failed: 'AI failed. Try again' }
    : { ready: 'AI sync', pending: 'Syncing…', used: needWords ? (res.better ? 'Re-sync with the new AI quality' : 'Add word timing (synced by line)') : res.words ? 'AI synced, word by word' : 'AI synced by line', kept: 'AI kept the original timing', failed: 'AI failed. Try again' };
  const found = { 'ai-found': 'Lyrics found by AI', 'ai-estimated': 'Lyrics found, timing estimated' }[res.source];
  b.title = found || labels[state] || '';
  b.setAttribute('aria-label', b.title);
  b.classList.toggle('busy', state === 'pending');
  b.classList.toggle('done', (state === 'used' && !needWords) || !!found);
  b.classList.toggle('words', state === 'used' && res.words === true); // a small "W" badge: timed word by word
  b.classList.toggle('failed', state === 'failed');
}
async function aiSync(t) {
  const before = lyricCache.get(t.id) || {};
  showAiButton({ ...before, ai: 'pending' });
  try { await api(`/api/tracks/${enc(t.id)}/aisync`, { method: 'POST' }); }
  catch (e) { toast(e.message); showAiButton({ ...before, ai: 'ready' }); return; }
  if (lyricFor === t.id) awaitAiTiming(t);
}

/* It runs in the background: swap the new timing in once this song is done. */
let aiTimer = 0;
function awaitAiTiming(t) {
  clearTimeout(aiTimer);
  aiTimer = setTimeout(async () => {
    if (lyricFor !== t.id) return;
    let res;
    try { res = await api(`/api/tracks/${enc(t.id)}/lyrics`); } catch { return; }
    if (res.ai === 'pending') { awaitAiTiming(t); return; }
    // the icon alone can't say how it went
    const said = { failed: 'AI failed. Press the star to try again', nothing: 'AI found no lyrics', kept: 'AI kept the original timing' }[res.ai];
    if (said) toast(said);
    else if (res.source === 'ai-estimated') toast('Lyrics found. The timing is an estimate');
    lyricCache.set(t.id, res);
    if (lyricFor === t.id) loadLyrics(t);
  }, 2000);
}
/* Scrolling the lyrics by hand pauses the auto-follow for a few seconds, so a new line doesn't snatch the view back. */
let lyricBrowsedAt = 0;
['wheel', 'touchmove'].forEach(ev => document.addEventListener(ev, e => { if (e.target.closest?.('#lyr')) { lyricBrowsedAt = Date.now(); const b = $('#lyr'); if (b?._ease) { cancelAnimationFrame(b._ease); b._ease = 0; } } }, { passive: true }));
document.addEventListener('click', e => { if (e.target.closest?.('#lyr p')) lyricBrowsedAt = 0; }, true); // picking a line goes back to following
const lyricBrowsing = () => Date.now() - lyricBrowsedAt < 6000;
/* When the current line is out of view (the user scrolled away), a button offers a way back. */
let jumpFrame = 0;
function syncJump() {
  if (jumpFrame) return;
  jumpFrame = requestAnimationFrame(() => {
    jumpFrame = 0;
    const box = $('#lyr'), btn = $('#lyr-jump'); if (!box || !btn) return;
    const cur = lyricLines.length && lyricIdx >= 0 ? box.children[lyricIdx] : null;
    const above = cur && cur.offsetTop + cur.offsetHeight < box.scrollTop + 24;
    const below = cur && cur.offsetTop > box.scrollTop + box.clientHeight - 24;
    btn.hidden = !(above || below);
    if (!btn.hidden) btn.textContent = above ? '↑ Back to current line' : '↓ Back to current line';
  });
}
function stopGlide(box) { // a wheel glide still running would drag the view back to where the wheel was heading
  const g = glide.get(box);
  if (g) g.to = box.scrollTop;
  if (g?.raf) { cancelAnimationFrame(g.raf); g.raf = 0; }
  if (box._ease) { cancelAnimationFrame(box._ease); box._ease = 0; }
  box.style.scrollBehavior = '';
}
/* The lyrics move to a new line with a slow ease in and out, not a jump. A long way (a seek) just goes there. */
function lyricScrollTo(box, to) {
  stopGlide(box);
  const from = box.scrollTop, dist = to - from;
  if (!smoothOn() || Math.abs(dist) < 2 || Math.abs(dist) > box.clientHeight * 1.2) { box.scrollTop = to; return; }  // (the Smooth scrolling setting decides, not the system animation setting)
  const dur = Math.min(900, 520 + Math.abs(dist) * 0.9), t0 = performance.now();
  box.style.scrollBehavior = 'auto';
  const step = now => {
    const k = Math.min(1, (now - t0) / dur), e = k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
    box.scrollTop = from + dist * e;
    if (k < 1) box._ease = requestAnimationFrame(step); else { box._ease = 0; box.style.scrollBehavior = ''; }
  };
  box._ease = requestAnimationFrame(step);
}
function jumpToLyric() {
  const box = $('#lyr'); if (!box) return;
  lyricBrowsedAt = 0; stopGlide(box);
  const cur = box.children[lyricIdx];
  box.scrollTop = cur ? cur.offsetTop - box.clientHeight / 2 + cur.clientHeight / 2 : 0;
  syncJump();
}
function highlightLyric() {
  if (!lyricLines.length) return;
  if (audio.paused) tickWords(); else if (!wordRaf) wordRaf = requestAnimationFrame(tickWords);
  setLyricLine(lyricTime());
}
/* Which line is current. The frame loop does this too, so a new line lands exactly when its words do (the
   player's own time event only comes a few times a second, which made lines arrive late). */
function setLyricLine(c) {
  if (!lyricLines.length) return;
  let lo = 0, hi = lyricLines.length - 1, i = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (lyricLines[m].t <= c + 0.15) { i = m; lo = m + 1; } else hi = m - 1; }
  if (i === lyricIdx) return;
  lyricIdx = i;
  const box = $('#lyr'); if (!box) return;
  [...box.children].forEach((p, j) => { p.classList.toggle('cur', j === i); p.classList.toggle('past', j < i); });
  const cur = box.children[i];
  if (cur && !lyricBrowsing()) lyricScrollTo(box, cur.offsetTop - box.clientHeight / 2 + cur.clientHeight / 2);
  syncJump();
}

/* -------------------------------------------------------------- rendering */

function regList(ids) { const k = 'l' + Object.keys(S.lists).length; S.lists[k] = ids; return k; }

function rowHTML(id, i, key, { album = true, removeFrom = null, n = i + 1, queueSec = null, added = false } = {}) {
    const t = trackOf(id); if (!t) return '';
    return `<div class="row ${P.cur?.id === id ? 'now' : ''}" data-id="${esc(id)}" data-list="${key}" data-i="${i}">
      <div class="num"><span class="n">${n}</span><span class="eq"><i></i><i></i><i></i></span><svg class="p" viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg><svg class="pa" viewBox="0 0 24 24"><path d="M6 4.5h4v15H6zM14 4.5h4v15h-4z"/></svg></div>
      <div class="title">${artHTML(t)}<div class="txt"><div class="tt">${esc(t.title)}</div><div class="ta">${artistLink(t)}</div></div></div>
      ${album ? `<div class="alb">${t.album ? `<a href="${albumHref(t)}">${esc(t.album)}</a>` : ''}</div>` : ''}
      ${added ? `<div class="added">${fmtDate(t.added)}</div>` : ''}
      ${heartBtn(id)}
      <div class="dur">${fmt(t.duration)}</div>
      ${queueSec
        ? `<button class="more qrm" data-act="queue-remove" data-sec="${queueSec}" data-i="${i}" title="Remove from queue" aria-label="Remove ${esc(t.title)} from the queue">${ICON.x}</button>`
        : `<button class="more" data-act="more" data-id="${esc(id)}" ${removeFrom ? `data-from="${esc(removeFrom)}"` : ''} aria-label="More options for ${esc(t.title)}">${ICON.more}</button>`}
    </div>`;
}
const webRowHTML = (i, n, key, idx = {}) => `<div class="row web-row ${P.cur?.id === 'pv:' + i.id ? 'now' : ''}" data-id="pv:${esc(i.id)}" data-web="${esc(i.id)}" data-list="${key}" data-i="${idx}">
      <div class="num"><span class="n">${n}</span><span class="eq"><i></i><i></i><i></i></span><svg class="p" viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg><svg class="pa" viewBox="0 0 24 24"><path d="M6 4.5h4v15H6zM14 4.5h4v15h-4z"/></svg></div>
      <div class="title"><div class="art" style="background-image:url('${esc(i.thumbnail)}')"></div><div class="txt"><div class="tt">${esc(i.title)}</div><div class="ta"><span class="newtag">NEW</span>${esc(i.artist)}${i.because ? ' · like ' + esc(i.because) : ''}</div></div></div>
      <div class="alb">${esc(i.album || 'New to your library')}</div><div></div><div class="dur">${fmt(i.duration)}</div>
      <button class="more" data-act="add-catalog" data-key="${esc(i.id)}" title="Add to library" aria-label="Add ${esc(i.title)} to library">${ICON.plus}</button></div>`;
/* A list of not-yet-owned songs: playable as previews, each with an Add button. */
function previewRows(items) {
  const ids = items.map(registerPv), key = regList(ids);
  return `<div class="tl">${tlHead(true)}${items.map((it, i) => webRowHTML(it, i + 1, key, i)).join('')}</div>`;
}
const tlHead = album => `<div class="tl-head"><div style="text-align:center">#</div><div>Title</div>${album ? '<div class="alb">Album</div>' : ''}<div></div><div style="text-align:right">Time</div><div></div></div>`;
/* Column header button for a sortable column; the active one shows an arrow, and clicking it again reverses. */
function sortTh(key, label) {
  const on = S.sort === key, dir = sortDirNow();
  return `<button class="th ${on ? 'on' : ''}" type="button" data-act="sort" data-sort="${key}" ${on ? `aria-sort="${dir === 'asc' ? 'ascending' : 'descending'}"` : ''}>${label}${on ? `<span class="arrow" aria-hidden="true">${dir === 'asc' ? '▲' : '▼'}</span>` : ''}</button>`;
}
function trackRows(ids, { album = true, removeFrom = null, sort = '', queueSec = null, songs = false } = {}) {
  const key = regList(ids);
  const rows = ids.map((id, i) => rowHTML(id, i, key, { album, removeFrom, queueSec, added: songs })).join('');
  // the Songs page has clickable column headers and a Date added column
  const head = songs
    ? `<div class="tl-head"><div style="text-align:center">#</div><div>${sortTh('title', 'Title')}</div>${album ? `<div class="alb">${sortTh('album', 'Album')}</div>` : ''}<div class="added">${sortTh('added', 'Date added')}</div><div></div><div class="dur" style="text-align:right">${sortTh('duration', 'Time')}</div>
      <button id="show-columns" data-act="show-columns" title="Show columns" aria-label="Show columns" aria-expanded="false" aria-controls="menu">
        <svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2" y="3.5" width="16" height="13" rx="2.5"/><path d="M7.3 4v12M12.7 4v12"/></svg>
      </button></div>`
    : `<div class="tl-head"><div style="text-align:center">#</div><div>Title</div>${album ? '<div class="alb">Album</div>' : ''}<div></div><div style="text-align:right">Time</div><div></div></div>`;
  return `<div class="tl ${album ? '' : 'no-album'} ${songs ? 'has-added' : ''}" ${sort ? `data-sort="${esc(sort)}"` : ''}>${head}${rows}</div>`;
}

function card({ kind, key, art, title, sub, round = false, href = '', playKey = '' }) {
  const attrs = href ? `href="${href}"` : '';
  return `<div class="card" data-kind="${kind}" data-key="${esc(key)}" data-href="${esc(href)}" tabindex="0" role="link" aria-label="${esc(title)}">
    <div class="artw">${art.replace('class="art ', `class="art ${round ? 'round ' : ''}`)}${playKey ? `<button class="go" data-act="play-card" data-play="${esc(playKey)}" aria-label="Play ${esc(title)}">${ICON.play}</button>` : ''}</div>
    <div class="t">${esc(title)}</div><div class="s">${esc(sub || '')}</div></div>`;
}
const trackCard = id => { const t = trackOf(id); return t ? card({ kind: 'track', key: id, art: artHTML(t), title: t.title, sub: artistText(t), playKey: 'track:' + id, href: '' }) : ''; };
const artistCard = k => {
  const T = taste(), ts = (T.byArtist.get(k) || []).slice().sort((a, b) => (b.plays || 0) - (a.plays || 0));
  return card({ kind: 'artist', key: k, art: artHTML(ts[0]), title: T.names.get(k) || k, sub: 'Artist', round: true, playKey: 'artist:' + k, href: `#/artist/${enc(T.names.get(k) || k)}` });
};
const playlistCard = pl => card({ kind: 'playlist', key: pl.id, art: playlistArt(pl), title: pl.name, sub: `${plural((pl.track_ids || []).length, 'song')}`, playKey: 'playlist:' + pl.id, href: `#/playlist/${pl.id}` });
const mixCard = m => card({ kind: 'mix', key: String(m.n), art: artHTML(trackOf(m.ids[0])), title: m.name, sub: m.artists.join(', ') + ' and more' + (mixNews(m).length ? ` · ${mixNews(m).length} new` : ''), playKey: 'mix:' + m.n, href: `#/mix/${m.n}` });
function playlistArt(pl, cls = '') {
  if (pl.cover) return `<div class="art ${cls}" style="background-image:url('${esc(pl.cover)}')"></div>`;
  return mosaicHTML(pl.track_ids || [], cls);
}

let shelfN = 0;
function shelf(title, sub, cards, id, cls = '') {
  if (!cards.length) return '';
  shelfN++;
  return `<section class="shelf ${cls}"><div class="shelf-head"><div><h2><i>${String(shelfN).padStart(2, '0')}</i>${esc(title)}</h2>${sub ? `<div class="sub">${esc(sub)}</div>` : ''}</div>${cls === 'picks' ? '' : cls.includes('scroll')
    ? `<div class="arrows"><button data-act="scroll-shelf" data-dir="-1" aria-label="Scroll left"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 4 6 8l4 4"/></svg></button><button data-act="scroll-shelf" data-dir="1" aria-label="Scroll right"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg></button></div>`
    : `<button data-act="toggle-shelf" aria-expanded="false">Show all</button>`}</div><div class="grid" ${id ? `id="${id}"` : ''}>${cards.join('')}</div></section>`;
}


function renderHome() {
  const view = $('#view');
  if (S.tracks.length < 5) { renderStart(); return; }
  const sh = shelves();
  const recent = sh.recent.length ? sh.recent : sh.added;
  const again = shelf(sh.recent.length ? 'Recently Played' : 'Recently Added', '', recent.map(trackCard), '', 'scroll');
  view.innerHTML = `<h1 class="big">Home</h1>
    ${shelf('Made for You', '', sh.mixes.map(mixCard), '', 'picks')}
    ${again}
    <div id="web-recs"></div>`;
  ensureMixNews();
  loadWebRecs();
}

/* ---- new music: Deezer related artists + genres through /api/discover ---- */
const normTitle = x => String(x || '').toLowerCase().replace(/[\(\[][^\)\]]*[\)\]]/g, '').replace(/\s-\s.*$/, '').replace(/[^a-z0-9]/g, '');
let ownedSet = { ver: -1, set: new Set() };
function owned(i) {
  if (ownedSet.ver !== S.ver) ownedSet = { ver: S.ver, set: new Set(S.tracks.map(t => normTitle(t.title))) };
  return i.in_library || ownedSet.set.has(normTitle(i.title));
}
async function dz(path) {
  const k = 'dz:' + path, hit = S.web.get(k);
  if (hit && Date.now() - hit.at < 15 * 60000) return hit.res;
  const res = await api('/api/discover/' + path);
  if (res.complete !== false) S.web.set(k, { at: Date.now(), res });
  return res;
}
const similarFor = (name, n = 6, per = 2) => dz(`similar?artist=${enc(name)}&n=${n}&per=${per}`).catch(() => null);
function roundRobin(lists, n) {
  const seen = new Set(), out = [];
  for (let i = 0; i < 12 && out.length < n; i++) for (const arr of lists) { const it = arr[i]; if (it && !seen.has(it.id) && out.length < n) { seen.add(it.id); out.push(it); } }
  return out;
}
/* Related artists -> songs you don't own, artists you don't know first, one artist at a time. */
function freshFrom(results, n) {
  const known = taste().byArtist, lists = [];
  for (const res of results) for (const a of res?.related || []) {
    const items = (a.tracks || []).filter(t => !owned(t));
    if (items.length) lists.push({ items, fresh: !known.has(a.name.toLowerCase()) });
  }
  lists.sort((a, b) => b.fresh - a.fresh);
  return stash(roundRobin(lists.map(l => l.items), n));
}
const mixKey = m => m.name + '|' + m.artists.join();
S.mixNews = lsGet('vinyl.mixNews', {});
let mixNewsBusy = false;
async function ensureMixNews() {
  if (mixNewsBusy) return; mixNewsBusy = true;
  let changed = false;
  try {
    for (const m of mixes()) {
      const key = mixKey(m); if (S.mixNews[key]) continue;
      const res = await Promise.all(m.artists.slice(0, 3).map(a => similarFor(a, 5, 2)));
      const items = freshFrom(res, 10);
      if (!items.length && res.some(r => !r || r.complete === false)) continue; // try again next time
      S.mixNews[key] = items;
      lsSet('vinyl.mixNews', S.mixNews);
      changed = true;
    }
  } finally { mixNewsBusy = false; }
  if (!changed) return;
  if (route.name === 'mix') renderRoute(true);
  else if (route.name === 'home') for (const m of mixes()) { // update the mix cards in place: no re-render
    const sub = $(`.card[data-kind="mix"][data-key="${m.n}"] .s`);
    if (sub && mixNews(m).length) sub.textContent = m.artists.join(', ') + ` and more · ${mixNews(m).length} new`;
  }
}
const mixNews = m => S.mixNews[mixKey(m)] || [];
/* Library songs with a new song slipped in after every third. */
function mixEntries(m) {
  const news = mixNews(m), out = []; let ni = 0;
  m.ids.forEach((id, i) => { out.push({ id }); if ((i + 1) % 3 === 0 && news[ni]) out.push({ web: news[ni++] }); });
  return out;
}
const mixIds = m => mixEntries(m).map(e => e.id || registerPv(e.web));

/* "New music for you" is computed once and kept for a while, so the shelf never reshuffles under you. */
let recsLoading = null;
const recsIds = r => r.items.filter(i => !owned(i)).map(i => i.id).join('|');
function recsShelf(r) {
  const items = r.items.filter(i => !owned(i));
  return items.length ? shelf('New Music', `From artists like ${r.seeds.join(', ')}. Click to download and play.`, items.map(webCard), '', 'scroll') : '';
}
async function loadWebRecs() {
  const box = $('#web-recs'); if (!box) return;
  if (S.recs?.items) stash(S.recs.items);
  const fresh = S.recs && Date.now() - S.recs.at < 20 * 60000;
  if (S.recs?.items?.length) { box.innerHTML = recsShelf(S.recs); box.dataset.ids = recsIds(S.recs); } // last time's picks, instantly
  else box.style.minHeight = '340px'; // hold the space so nothing jumps when it arrives
  if (fresh) { box.style.minHeight = ''; return; }
  if (!recsLoading) {
    recsLoading = (async () => {
      const T = taste(), seeds = T.top.slice(0, 3).map(k => T.names.get(k)).filter(Boolean);
      if (!seeds.length) return;
      const res = await Promise.all(seeds.map(a => similarFor(a, 6, 2)));
      const items = freshFrom(res, 12);
      if (items.length || !res.some(r => !r || r.complete === false)) { S.recs = { at: Date.now(), seeds, items }; lsSet('vinyl.recs', S.recs); }
    })().finally(() => { recsLoading = null; });
  }
  await recsLoading;
  const now = $('#web-recs'); if (!now) return;
  now.style.minHeight = '';
  // only redraw if the picks really changed, so a refresh in the background doesn't flicker
  if (S.recs?.items.length && ['home', 'add', 'discover'].includes(route.name) && now.dataset.ids !== recsIds(S.recs)) {
    now.innerHTML = recsShelf(S.recs); now.dataset.ids = recsIds(S.recs);
  }
}
const webCard = i => `<div class="card" data-kind="web" data-key="${esc(i.id)}"><div class="artw"><div class="art " style="background-image:url('${esc(i.thumbnail)}')"></div><button class="go" data-act="play-pv" data-key="${esc(i.id)}" aria-label="Play ${esc(i.title)}">${ICON.play}</button></div><div class="t">${esc(i.title)}</div><div class="s"><span class="tagnew">NEW</span> ${esc(i.artist)}${i.because ? ' · like ' + esc(i.because) : ''}</div><button class="add-btn" style="margin-top:8px;min-width:0;padding:4px 10px" data-act="add-catalog" data-key="${esc(i.id)}">+ Add</button></div>`;
const dzArtistCard = a => card({ kind: 'dz', key: a.id, art: `<div class="art " style="background-image:url('${esc(a.picture)}')"></div>`, title: a.name, sub: a.fans ? `${Math.round(a.fans / 1000).toLocaleString()}k fans` : 'Artist', round: true, href: `#/dz/${a.id}` });

async function playPv(key, el) {
  const grid = el?.closest('.grid'), keys = grid ? $$('.card[data-kind="web"]', grid).map(c => c.dataset.key) : [key];
  const ids = keys.map(k => S.webItems[k]).filter(Boolean).map(registerPv);
  setContext(ids, Math.max(0, keys.indexOf(key)), { label: 'New music' });
}
function replacePv(pid, real) {
  for (const arr of [P.order, P.ctx, P.userQ]) { const i = arr.indexOf(pid); if (i >= 0) arr[i] = real; }
}
const downloads = new Map();
/* Downloads a discovery song (once, even if asked twice); resolves to the library id or null. */
function downloadPv(t) {
  if (downloads.has(t.id)) return downloads.get(t.id);
  const it = t.item;
  const p = (async () => {
    if (!it) return null;
    const job = await startJob(`${it.title} — ${it.artist}`, { mode: 'catalog', catalog: it.catalog }, { quiet: true });
    if (job.status === 'done' && job.fileId && S.by.has(job.fileId)) { replacePv(t.id, job.fileId); return job.fileId; }
    return null;
  })().finally(() => downloads.delete(t.id));
  downloads.set(t.id, p);
  return p;
}
async function addPv(t) {
  toast(`Adding ${t.title}…`);
  const real = await downloadPv(t);
  if (real) { toast(`Added ${t.title}`, { icon: ICON.check }); renderRoute(true); }
}

function heroHTML({ kind, title, art, meta, round, note = '' }) {
  return `<div class="hero">${art.replace('class="art ', `class="art ${round ? 'round ' : ''}`)}<div><div class="kind">${esc(kind)}</div><h1 class="big">${esc(title)}</h1>${note}<div class="meta">${meta}</div></div></div>`;
}
function actionsHTML(playKey, { menu = '' } = {}) {
  const more = ['album', 'mix', 'artist', 'liked'].includes(playKey.split(':')[0])
    ? `<button class="ghost-btn" data-act="source-menu" data-play="${esc(playKey)}" title="More options" aria-label="More options">${ICON.more}</button>` : '';
  return `<div class="actions"><button class="go lg" data-act="play-card" data-play="${esc(playKey)}" aria-label="Play">${ICON.play}</button><button class="ghost-btn ${P.shuffle ? 'on' : ''}" data-act="shuffle-card" data-play="${esc(playKey)}" title="Shuffle play" aria-label="Shuffle play">${ICON.shuffle}</button>${more}${menu}</div>`;
}
const totalDur = ids => ids.reduce((s, id) => s + (trackOf(id)?.duration || 0), 0);

/* ---- albums: songs grouped by artist + album name (names come from catalog downloads and a background lookup) ---- */
const albumKey = t => akey(t) + '||' + t.album.toLowerCase();
const albumHref = t => `#/album/${enc(albumKey(t))}`;
function albums() {
  if (S.cache.albums?.ver === S.ver) return S.cache.albums.list;
  const m = new Map();
  for (const t of S.tracks) {
    if (!t.album) continue;
    const k = albumKey(t);
    (m.get(k) || m.set(k, { key: k, name: t.album, artist: primaryArtist(t.artist), tracks: [] }).get(k)).tracks.push(t);
  }
  const list = [...m.values()].sort((a, b) => a.name.localeCompare(b.name));
  S.cache.albums = { ver: S.ver, list };
  return list;
}
const albumArt = a => artHTML(a.tracks.find(t => t.cover) || a.tracks[0]);
const albumCard = a => card({ kind: 'album', key: a.key, art: albumArt(a), title: a.name, sub: `${a.artist} · ${plural(a.tracks.length, 'song')}`, playKey: 'album:' + a.key, href: `#/album/${enc(a.key)}` });

function sourceIds(key) {
  const [kind, ...rest] = key.split(':'), arg = rest.join(':');
  switch (kind) {
    case 'liked': return [...S.likes.entries()].sort((a, b) => b[1] - a[1]).map(([id]) => id);
    case 'playlist': return sortIds((S.playlists.find(p => p.id === arg)?.track_ids || []).filter(id => S.by.has(id)), plSortOf(arg));
    case 'mix': { const m = mixes().find(x => String(x.n) === arg); return m ? mixIds(m) : []; }
    case 'artist': return (taste().appears.get(arg) || []).slice().sort((a, b) => (b.plays || 0) - (a.plays || 0) || a.title.localeCompare(b.title)).map(t => t.id);
    case 'album': return (albums().find(a => a.key === arg)?.tracks || []).slice().sort((x, y) => x.title.localeCompare(y.title)).map(t => t.id);
    case 'track': return [arg];
    case 'all': return librarySorted();
    default: return [];
  }
}
function sourceLabel(key) {
  const [kind, ...rest] = key.split(':'), arg = rest.join(':');
  if (kind === 'liked') return 'Liked Songs';
  if (kind === 'all') return 'Your songs';
  if (kind === 'album') return albums().find(a => a.key === arg)?.name || 'Album';
  if (kind === 'playlist') return S.playlists.find(p => p.id === arg)?.name || 'Playlist';
  if (kind === 'mix') return mixes().find(m => String(m.n) === arg)?.name || 'Mix';
  if (kind === 'artist') return taste().names.get(arg) || 'Artist';
  if (kind === 'track') { const t = trackOf(arg); return t ? `${t.title} radio` : ''; }
  return 'Your library';
}
function playSource(key, { shuffle = false } = {}) {
  let ids = sourceIds(key);
  if (!ids.length) { toast('Nothing to play yet'); return; }
  setContext(ids, 0, { shuffle: shuffle || P.shuffle, label: sourceLabel(key) });
  if (key.startsWith('mix:')) { const m = mixes().find(x => String(x.n) === key.slice(4)); if (m) autoAddNews(mixNews(m).slice(0, 5), P.label); }
}

function renderLiked() {
  const ids = sourceIds('liked');
  $('#view').innerHTML = `${heroHTML({ kind: 'Playlist', title: 'Liked Songs', art: likedArt(''), meta: `<b>${plural(ids.length, 'song')}</b>${ids.length ? ` · ${fmtLong(totalDur(ids))}` : ''}` })}
    ${ids.length ? actionsHTML('liked') + trackRows(ids) : `<div class="empty"><b>Songs you like will appear here</b>Tap the heart on any song to save it.</div>`}`;
}
/* ---- app updates (the server asks GitHub for the latest release) ---- */
/* ---- release notes: a small, safe markdown renderer (everything is escaped first, then formatted) ---- */
function mdInline(t) {
  const keep = [], hold = html => `\u0000${keep.push(html) - 1}\u0000`;
  const link = (url, text) => hold(`<a class="md-link" href="#" data-url="${url}" title="${url}">${text}</a>`);
  t = t
    .replace(/`([^`]+)`/g, (_, c) => hold(`<code>${c}</code>`))
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, text, url) => link(url, text))
    .replace(/https?:\/\/github\.com\/[^\s/]+\/[^\s/]+\/(?:pull|issues)\/(\d+)/g, (url, n) => link(url, '#' + n)) // "in https://github.com/o/r/pull/12" -> "in #12"
    .replace(/https?:\/\/[^\s<]+[^\s<.,;:!?)]/g, url => link(url, url))
    .replace(/(\*\*|__)(?=\S)(.+?)(?<=\S)\1/g, '<b>$2</b>')
    .replace(/(^|[^\w*])\*(?=\S)(.+?)(?<=\S)\*(?!\w)/g, '$1<i>$2</i>')
    .replace(/(^|\W)_(?=\S)(.+?)(?<=\S)_(?!\w)/g, '$1<i>$2</i>')
    .replace(/~~(.+?)~~/g, '<s>$1</s>');
  return t.replace(/\u0000(\d+)\u0000/g, (_, i) => keep[+i]);
}
function mdToHtml(src) {
  const out = []; let list = null, para = [], code = null;
  const endPara = () => { if (para.length) { out.push(`<p>${mdInline(para.join(' '))}</p>`); para = []; } };
  const endList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const raw of String(src || '').replace(/\r/g, '').split('\n')) {
    if (code !== null) { if (/^\s*```/.test(raw)) { out.push(`<pre>${esc(code.join('\n'))}</pre>`); code = null; } else code.push(raw); continue; }
    if (/^\s*```/.test(raw)) { endPara(); endList(); code = []; continue; }
    const line = esc(raw), trimmed = line.trim();
    let m;
    if (!trimmed) { endPara(); endList(); continue; }
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) { endPara(); endList(); out.push('<hr>'); continue; }
    if ((m = trimmed.match(/^(#{1,6})\s+(.*?)\s*#*$/))) { endPara(); endList(); out.push(`<h5 class="md-h${Math.min(m[1].length, 3)}">${mdInline(m[2])}</h5>`); continue; }
    if ((m = line.match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/))) {
      endPara();
      const kind = /\d/.test(m[2]) ? 'ol' : 'ul';
      if (list !== kind) { endList(); out.push(`<${kind}>`); list = kind; }
      out.push(`<li${m[1].length >= 2 ? ' class="sub"' : ''}>${mdInline(m[3])}</li>`);
      continue;
    }
    if ((m = trimmed.match(/^&gt;\s?(.*)$/))) { endPara(); endList(); out.push(`<blockquote>${mdInline(m[1])}</blockquote>`); continue; }
    endList(); para.push(trimmed);
  }
  if (code !== null) out.push(`<pre>${esc(code.join('\n'))}</pre>`);
  endPara(); endList();
  return out.join('');
}
/* Release notes without GitHub's "Full Changelog: <link>" footer (which is all some releases have). */
const cleanNotes = notes => String(notes || '').split('\n').filter(l => !/^\W*full changelog/i.test(l.trim())).join('\n').trim();
/* There is one dialog box: the ones that open by themselves wait, so they never wipe what someone is doing in it. */
async function modalFree() { while (!$('#modal').hidden) await new Promise(r => setTimeout(r, 1000)); }
/* A dialog with release notes as formatted text, folded with "Show more" when they are long. */
function notesDialog({ title, sub = '', notes = '', ok = 'OK', cancel = '' }) {
  return new Promise(res => {
    const w = $('#modal');
    notes = cleanNotes(notes);
    w.innerHTML = `<div class="modal wide" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h3>${esc(title)}</h3>
      ${sub ? `<p>${esc(sub)}</p>` : ''}
      ${notes ? `<div class="md-notes"><div class="md fold">${mdToHtml(notes)}</div><button class="chip md-more" type="button" hidden>Show more</button></div>` : ''}
      <div class="btns">${cancel ? `<button class="chip" data-c="">${esc(cancel)}</button>` : ''}<button class="pill-btn" data-c="yes">${esc(ok)}</button></div></div>`;
    w.hidden = false;
    const body = $('.md', w), more = $('.md-more', w);
    if (body && body.scrollHeight > body.clientHeight + 4) { // only long notes get the button
      more.hidden = false;
      more.onclick = () => { const open = body.classList.toggle('open'); more.textContent = open ? 'Show less' : 'Show more'; };
    } else body?.classList.remove('fold');
    const done = v => { w.hidden = true; w.innerHTML = ''; modal.close = null; res(v); };
    modal.close = () => done(false);
    $$('[data-c]', w).forEach(b => { b.onclick = () => done(b.dataset.c === 'yes'); });
    w.onmousedown = e => { if (e.target === w) done(false); };
    $('[data-c="yes"]', w).focus();
  });
}
const updateDialog = info => notesDialog({ title: 'Update available', sub: `Vinyl ${info.latest} is ready. You have ${info.current}.`, notes: info.notes, ok: 'Install and restart', cancel: 'Not now' });

/* ---- 2: after an update, show once what changed in the version now running ---- */
const verParts = v => String(v || '').replace(/^v/i, '').split(/[.+-]/).map(n => parseInt(n, 10) || 0);
const verNewer = (a, b) => { const x = verParts(a), y = verParts(b); for (let i = 0; i < Math.max(x.length, y.length); i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; };
async function showWhatsNew() {
  let st; try { st = await api('/api/update/status'); } catch { return; }
  const last = lsGet('vinyl.lastVersion', null);
  lsSet('vinyl.lastVersion', st.current);
  if (!last || !verNewer(st.current, last)) return; // first start, or nothing new since last time
  let r; try { r = await api('/api/update/notes'); } catch { return; }
  if (!cleanNotes(r.notes)) return; // nothing worth a dialog
  await modalFree();
  await notesDialog({ title: `What's new in Vinyl ${st.current}`, notes: r.notes, ok: 'Got it' });
}
const openUrl = url => api('/api/open', { method: 'POST', body: { url } }).catch(e => toast(e.message));
let updateChecking = false;
async function checkForUpdate({ manual = false } = {}) {
  if (updateChecking) return null; // already looking: extra clicks don't start more checks, toasts or dialogs
  updateChecking = true;
  try { return await checkForUpdate_({ manual }); } finally { updateChecking = false; }
}
async function checkForUpdate_({ manual }) {
  let info;
  try { info = await api('/api/update'); }
  catch (e) { if (manual) toast(e.message); return null; }
  S.update = info;
  if (!info.available) { if (manual) toast(`You're up to date (Vinyl ${info.current})`); return info; }
  await modalFree();
  const yes = await updateDialog(info);
  if (yes) installUpdate();
  return info;
}
async function installUpdate() {
  const w = $('#modal');
  const show = (msg, pct, closable) => {
    w.hidden = false;
    w.innerHTML = `<div class="modal"><h3>Updating Vinyl</h3><p>${esc(msg)}</p>${closable ? '<div class="btns"><button class="pill-btn" data-x="close">Close</button></div>' : `<div class="bar"><i style="width:${pct}%"></i></div>`}</div>`;
    if (closable) $('[data-x]', w).onclick = () => { w.hidden = true; w.innerHTML = ''; };
  };
  show('Starting the download…', 0);
  try { await api('/api/update/install', { method: 'POST' }); } catch (e) { show(e.message, 0, true); return; }
  for (;;) {
    await new Promise(r => setTimeout(r, 500));
    let st;
    try { st = await api('/api/update/status'); } catch { show('Restarting Vinyl…', 100); return; } // the app has exited for the installer
    if (st.status === 'downloading') show(st.total ? `Downloading… ${Math.round(st.done / st.total * 100)}%` : 'Downloading…', st.total ? st.done / st.total * 100 : 5);
    else if (st.status === 'launching') show('Installing. Vinyl will reopen in a moment.', 100);
    else if (st.status === 'error') { show(st.error || 'The update failed.', 0, true); return; }
  }
}

/* ---- duplicates: find copies of the same song, pick the one to keep, remove the rest ---- */
let dups = null;
const dupCount = () => dups.groups.reduce((n, g) => n + g.files.length - 1, 0);
async function renderDuplicates() {
  const view = $('#view');
  view.innerHTML = `<a class="back-link" href="#/settings">← Settings</a><h1 class="big">Duplicates</h1><div class="note" style="margin-top:6px">Looking for duplicate songs…</div>`;
  let d;
  try { d = await api('/api/duplicates'); }
  catch (e) { if (route.name === 'duplicates') view.innerHTML = `<a class="back-link" href="#/settings">← Settings</a><h1 class="big">Duplicates</h1><div class="note" style="margin-top:6px">${esc(e.message)} <button class="chip" data-act="find-dups">Retry</button></div>`; return; }
  if (route.name !== 'duplicates') return;
  dups = { groups: d.groups, keep: new Map(d.groups.map(g => [g.id, (g.files.find(f => f.keep) || g.files[0]).id])) };
  drawDuplicates();
}
function drawDuplicates() {
  const view = $('#view'); if (!dups || route.name !== 'duplicates') return;
  const top = view.scrollTop, n = dupCount();
  const file = (g, f) => {
    const keep = dups.keep.get(g.id) === f.id;
    return `<label class="dup-file ${keep ? 'keep' : ''}"><input type="radio" name="dup${g.id}" value="${esc(f.id)}" data-dup="${g.id}" ${keep ? 'checked' : ''}>${f.cover ? `<img class="dup-art" src="${esc(f.cover)}" alt="" loading="lazy">` : '<div class="dup-art"></div>'}<div class="txt"><div class="t">${esc(f.title)}<span class="s"> · ${esc(f.artist || 'Unknown artist')}</span></div><div class="s">${fmt(f.duration)} · ${(f.size / 1048576).toFixed(1)} MB · ${plural(f.plays, 'play')} · ${plural(f.playlists, 'playlist')}</div><div class="s">${esc(f.id)}</div></div><span class="dup-tag">${keep ? 'Keep' : 'Remove'}</span></label>`;
  };
  view.innerHTML = `<a class="back-link" href="#/settings">← Settings</a><h1 class="big">Duplicates</h1>` + (dups.groups.length
    ? `<div class="note" style="margin-top:6px;max-width:640px">${plural(dups.groups.length, 'song')} with more than one copy. Pick the copy to keep in each group. Play counts, playlist spots and sources move to it.</div>
      <div class="actions" style="margin-top:14px"><button class="pill-btn" data-act="merge-dups">Remove ${n} extra ${n === 1 ? 'copy' : 'copies'}</button></div>
      ${dups.groups.map(g => `<div class="dup-group"><div class="dup-head">${esc(g.files[0].title)}<span>${g.reason === 'identical' ? 'Identical files' : 'Same song, different files'}</span></div>${g.files.map(f => file(g, f)).join('')}</div>`).join('')}`
    : `<div class="empty"><b>No duplicates found</b>Every song in your library looks unique.</div>`);
  view.scrollTop = top;
}
async function mergeDuplicates() {
  if (!dups) return;
  const n = dupCount(); if (!n) return;
  if (!await modal({ title: `Remove ${n} duplicate ${n === 1 ? 'file' : 'files'}?`, text: 'The copies you did not pick are deleted from your library. Their play counts and playlist spots move to the copy you keep. This cannot be undone.', ok: 'Remove', danger: true })) return;
  const groups = dups.groups.map(g => { const keep = dups.keep.get(g.id); return { keep, remove: g.files.filter(f => f.id !== keep).map(f => f.id) }; });
  const gone = new Set(groups.flatMap(g => g.remove));
  let r;
  try { r = await api('/api/duplicates/merge', { method: 'POST', body: { groups } }); }
  catch (e) { toast(e.message); return; }
  const wasCur = P.cur && gone.has(P.cur.id);
  if (wasCur) { audio.pause(); P.pos = Math.max(-1, P.order.indexOf(P.cur.id) - 1); }
  P.ctx = P.ctx.filter(x => !gone.has(x)); P.order = P.order.filter(x => !gone.has(x)); P.userQ = P.userQ.filter(x => !gone.has(x));
  await loadAll();
  if (wasCur) { P.cur = null; if (P.order.length || P.userQ.length) next(false); else { audio.removeAttribute('src'); renderBarTrack(); renderNP(); } }
  S.cache = {}; dups = null;
  toast(`Removed ${plural(r.removed, 'duplicate')}`);
  renderRoute(true);
}
document.addEventListener('change', async e => {
  const dup = e.target.closest?.('input[data-dup]');
  if (dup && dups) { dups.keep.set(+dup.dataset.dup, dup.value); drawDuplicates(); return; }
  const flag = e.target.closest?.('input[data-pref-flag]');
  if (flag) { lsSet('vinyl.' + flag.dataset.prefFlag, flag.checked); document.body.dataset.spincover = spinCover() ? 'on' : 'off'; if (flag.dataset.prefFlag === 'smooth') applySmooth(); if (flag.dataset.prefFlag === 'words' && P.cur && !P.cur.isPv && S.lyrics) loadLyrics(P.cur); return; }
  const pref = e.target.closest?.('select[data-pref]');
  if (pref) { lsSet('vinyl.' + pref.dataset.pref, pref.value); syncRecord(); return; }
  const did = e.target.closest?.('input[data-discord-id]');
  if (did) {
    const v = did.value.trim().replace(/\s+/g, '');
    if (v && !/^\d{15,25}$/.test(v)) { toast('That is not a Discord application ID (it is 17 to 19 digits).'); return; }
    try { S.settings = await api('/api/settings', { method: 'POST', body: { discord_app_id: v } }); } catch (err) { toast(err.message); return; }
    pushOverlay(); setTimeout(refreshDiscord, 800); return;
  }
  const el = e.target.closest?.('input[data-setting]'); if (!el) return;
  const key = el.dataset.setting, val = el.checked;
  try { S.settings = await api('/api/settings', { method: 'POST', body: { [key]: val } }); }
  catch (err) { el.checked = !val; toast(err.message); return; }
  if (key === 'lyrics_enabled') { lyricCache.clear(); if (S.lyrics && P.cur && !P.cur.isPv) loadLyrics(P.cur); }
  if (key === 'normalize_volume') applyVolume();
  if (key === 'discord_presence') { pushOverlay(); setTimeout(refreshDiscord, 800); }
  if (key === 'ai_sync') { lyricCache.clear(); if (S.lyrics && P.cur && !P.cur.isPv) loadLyrics(P.cur); refreshAiSync(); }
});

let settingsGroup = 'General';
function selectSettingsGroup(group) {
  settingsGroup = group;
  $$('.set-grid [data-group]').forEach(panel => { panel.hidden = panel.dataset.group !== group; });
  $$('.set-nav button').forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.val === group)));
}

const fadeNotes = {
  Fast: 'Compare volume at the start and end of each song.',
  Better: 'Sample longer passages to follow gradual fades.',
  Best: 'Also check for a shared beat before choosing the overlap.',
  Ultra: 'Check a longer passage with finer beat timing.'
};
function fadeSetting(title, note, key, values, current) {
  return `<div class="set-row"><div><b>${title}</b><div class="note">${note}</div></div><div class="seg" role="group" aria-label="${title}">${values.map(value =>
    `<button class="${value === current ? 'on' : ''}" aria-pressed="${value === current}" data-act="fade-setting" data-pref-key="${key}" data-val="${value}">${value}${key === 'fadeSeconds' ? ' s' : ''}</button>`
  ).join('')}</div></div>`;
}

function renderSettings() {
  $('#view').innerHTML = `<h1 class="big">Settings</h1>
    <div class="set-grid">
      <div class="set-nav" role="group" aria-label="Settings categories">
        ${['General', 'Lyrics', 'Library', 'Discord'].map(group => `<button data-act="settings-group" data-val="${group}">${group}</button>`).join('')}
      </div>
    <div data-group="General">
    <section class="set-card"><header><span class="set-ic">${SET_ICON.view}</span><h2>Appearance</h2></header>
      <div class="set-row"><div><b>Record style</b></div><div class="seg" role="group" aria-label="Record style"><button class="${record() === 'real' ? 'on' : ''}" data-act="set-pref" data-pref-key="record" data-val="real">Real vinyl</button><button class="${record() === 'ascii' ? 'on' : ''}" data-act="set-pref" data-pref-key="record" data-val="ascii">ASCII</button></div></div>
      <div class="set-row"><div><b>Spin the cover</b><div class="note">Rotate the artwork with the record in Real vinyl mode.</div></div><label class="switch"><input type="checkbox" data-pref-flag="spincover" aria-label="Spin the cover" ${spinCover() ? 'checked' : ''}><span></span></label></div>
      <div class="set-row"><div><b>Smooth scrolling</b><div class="note">Scroll smoothly through pages, songs and lyrics.</div></div><label class="switch"><input type="checkbox" data-pref-flag="smooth" aria-label="Smooth scrolling" ${smoothOn() ? 'checked' : ''}><span></span></label></div>
    </section>
    <section class="set-card"><header><span class="set-ic">${SET_ICON.sound}</span><h2>Playback</h2></header>
      ${fadeSetting('Crossfade', 'Overlap the end of one song with the next.', 'fadeMode', ['Off', 'Fixed', 'Smart'], fadeMode())}
      ${fadeMode() !== 'Off' ? fadeSetting(fadeMode() === 'Smart' ? 'Maximum overlap' : 'Overlap', 'Length of the transition between songs.', 'fadeSeconds', [3, 5, 8, 12], fadeSeconds()) : ''}
      ${fadeMode() === 'Smart' ? fadeSetting('Analysis quality', fadeNotes[fadeQuality()], 'fadeQuality', Object.keys(fadeNotes), fadeQuality()) : ''}
      <div class="set-row"><div><b>Volume levelling</b><div class="note">Turns loud songs down so everything plays at a similar volume.</div></div><label class="switch"><input type="checkbox" data-setting="normalize_volume" aria-label="Volume levelling" ${S.settings?.normalize_volume !== false ? 'checked' : ''}><span></span></label></div>
    </section>
    <section class="set-card"><header><span class="set-ic">${SET_ICON.update}</span><h2>Updates</h2></header>
      <div class="set-row"><div><b>Version</b><div class="note" id="upd-ver">Checking…</div></div><button class="pill-btn ghost" data-act="check-update">Check for updates</button></div>
    </section>
    </div>
    <div data-group="Lyrics">
    <section class="set-card"><header><span class="set-ic">${SET_ICON.np}</span><h2>Lyrics</h2></header>
      <div class="set-row"><div><b>Lyrics</b><div class="note">Look up lyrics for your songs and show them in Now Playing.</div></div><label class="switch"><input type="checkbox" data-setting="lyrics_enabled" aria-label="Lyrics" ${S.settings?.lyrics_enabled !== false ? 'checked' : ''}><span></span></label></div>
      <div class="set-row"><div><b>Lyrics timing</b><div class="note">Use + to show lyrics sooner or ? to show them later. Select the time to reset.</div></div><div class="stepper"><button class="chip" data-act="lyr-offset" data-val="-50" aria-label="Show lyrics later">−</button><button class="chip" id="lyr-offset-val" data-act="lyr-offset" data-val="0" title="Reset">${(+lsGet('vinyl.lyricOffset', 0) || 0) > 0 ? '+' : ''}${+lsGet('vinyl.lyricOffset', 0) || 0} ms</button><button class="chip" data-act="lyr-offset" data-val="50" aria-label="Show lyrics sooner">+</button></div></div>
      <div class="set-row"><div><b>Word-by-word lyrics</b><div class="note">Lights up each word as it is sung. Songs without AI word timing are lit evenly across each line.</div></div><label class="switch"><input type="checkbox" data-pref-flag="words" aria-label="Word-by-word lyrics" ${wordsOn() ? 'checked' : ''}><span></span></label></div>
    </section>
    <section class="set-card ai"><header><span class="set-ic">${SET_ICON.ai}</span><h2>On-device AI sync</h2></header>
      <div class="set-row" id="ai-row"><div><b>AI lyric sync</b><div class="note">Checking…</div></div></div>
      <div class="set-row" id="ai-quality-row" hidden></div>
      <div class="set-row" id="ai-retime-row" hidden></div>
      <div class="set-row" id="ai-words-row" hidden></div>
    </section>
    </div>
    <div data-group="Library">
    <div class="statline"><b>${S.tracks.length}</b> songs · <b>${S.playlists.length}</b> playlists · <b>${S.likes.size}</b> liked</div>
    <section class="set-card"><header><span class="set-ic">${SET_ICON.folder}</span><h2>Your library</h2></header>
      <div class="set-row"><div><b>Folders</b><div class="note">Your songs, and Vinyl's settings, playlists and history files.</div></div><div class="set-btns"><button class="pill-btn ghost" data-act="open-folder" data-which="library">Songs folder</button><button class="pill-btn ghost" data-act="open-folder" data-which="data">Data folder</button></div></div>
      <div class="set-row"><div><b>Find duplicate songs</b><div class="note">Finds copies of the same song and lets you remove the extras. Nothing is deleted until you confirm.</div></div><button class="pill-btn ghost" data-act="find-dups">Find</button></div>
      <div class="set-row"><div><b>Refresh data files</b><div class="note">Rewrites the saved JSON files (settings, playlists, lyrics and more) in the readable, indented format. Nothing is deleted.</div></div><button class="pill-btn ghost" data-act="refresh-json">Refresh</button></div>
    </section>
    <section class="set-card danger"><header><span class="set-ic">${SET_ICON.warn}</span><h2>Reset and delete</h2></header>
      <div class="set-row"><div><b>Reset recommendations</b><div class="note">Clears liked songs, listening history and play counts. Your songs and playlists stay.</div></div><button class="pill-btn ghost" data-act="reset-recs">Reset</button></div>
      <div class="set-row"><div><b>Delete all playlists</b><div class="note">Removes every playlist. Songs stay in the library.</div></div><button class="pill-btn ghost" data-act="delete-playlists">Delete</button></div>
      <div class="set-row"><div><b>Delete everything</b><div class="note">Deletes every song file, playlist, like and the listening history. This cannot be undone.</div></div><button class="pill-btn danger" data-act="delete-all">Delete everything</button></div>
    </section>
    </div>
    <div data-group="Discord">
    <section class="set-card"><header><span class="set-ic">${SET_ICON.discord}</span><h2>Discord status</h2></header>
      <div class="set-row"><div><b>Share listening activity</b><div class="note">Shows "Listening to" with the song, artist, album cover and a progress bar on your Discord profile. Anyone who can see your profile can see it. Needs the Discord app running on this computer.</div></div><label class="switch"><input type="checkbox" data-setting="discord_presence" aria-label="Discord status" ${S.settings?.discord_presence ? 'checked' : ''}><span></span></label></div>
      <div class="set-row"><div><b>Application ID</b><div class="note">Discord needs a free "application" to name the status. At discord.com/developers/applications choose New Application, name it Vinyl (that name appears in the status), then copy its Application ID here.</div><input class="field" id="discord-id" data-discord-id inputmode="numeric" autocomplete="off" spellcheck="false" placeholder="e.g. 1234567890123456789" value="${esc(S.settings?.discord_app_id || '')}"></div></div>
      <div class="set-row" id="discord-row"><div><b>Status</b><div class="note" id="discord-note">Checking…</div></div></div>
    </section>
    </div>
    </div>`;
  selectSettingsGroup(settingsGroup);
  refreshAiSync(); refreshDiscord();
  api('/api/update/status').then(st => { const el = $('#upd-ver'); if (el) el.textContent = `Vinyl ${st.current}${S.update ? (S.update.available ? ` · ${S.update.latest} is available` : ' · up to date') : ''}`; }).catch(() => { });
}
/* Discord status: whether the Discord app was reached, and what to fix when it wasn't. */
async function refreshDiscord() {
  const note = $('#discord-note'); if (!note) return;
  try {
    const d = await api('/api/discord');
    note.textContent = !d.enabled ? 'Off' : d.connected ? 'Connected. Your profile shows what is playing.' : d.error || 'Trying to reach Discord…';
  } catch { note.textContent = 'Unavailable'; }
}
/* The optional AI lyric timing add-on: offered, installing, or switched on and off. */
let aiLevels = [];
let aiSyncTimer = 0;
async function refreshAiSync() {
  clearTimeout(aiSyncTimer);
  let d;
  try { d = await api('/api/aisync'); } catch { return; }
  const row = $('#ai-row'); if (!row) return;
  const about = 'Adds a button to Now Playing that times a song’s lyrics, or looks for missing ones, on your graphics card. Best with English.';
  const note = d.installing ? `Setting up: ${d.step}… You can keep listening.`
    : d.error ? d.error
    : !d.installed ? `${about} Optional download, several GB if PyTorch isn't installed yet.${d.reason ? ' ' + d.reason : ''}`
    : d.enabled && d.remaining ? `Timing ${plural(d.remaining, 'song')} in the background.`
    : about;
  const working = d.installing || (d.enabled && d.remaining);
  const control = d.installing ? '<span class="ai-spin" aria-label="Working"></span>'
    : d.installed ? `${working ? '<span class="ai-spin" aria-label="Working"></span>' : ''}<label class="switch"><input type="checkbox" data-setting="ai_sync" aria-label="AI lyric sync" ${d.enabled ? 'checked' : ''}><span></span></label>`
    : d.reason ? '' : '<button class="pill-btn ghost" data-act="install-aisync">Download</button>';
  row.innerHTML = `<div><b>AI lyric sync</b><div class="note">${esc(note)}</div></div>${control}`;
  aiLevels = d.levels || [];
  const qr = $('#ai-quality-row');
  if (qr) {
    qr.hidden = !d.installed || !aiLevels.length;
    if (!qr.hidden) {
      const cur = aiLevels.find(l => l.id === d.quality) || aiLevels[0], rec = aiLevels.find(l => l.id === d.recommended) || aiLevels[0], hw = d.hardware || {};
      const pc = hw.gpu ? `${hw.gpu}, ${Math.round(hw.vram_mb / 1024)} GB video memory${hw.ram_gb ? `, ${hw.ram_gb} GB RAM` : ''}` : 'graphics card not detected';
      qr.innerHTML = `<div><b>AI quality</b><div class="note">${esc(cur.note)} Bigger models are more accurate but slower, and need more video memory.</div><div class="note">Your PC: ${esc(pc)}. Recommended: <b>${esc(rec.label)}</b> ★</div></div><div class="seg" role="group" aria-label="AI quality">${aiLevels.map(l => `<button class="${l.id === d.quality ? 'on' : ''}" data-act="ai-quality" data-val="${l.id}" ${d.installing ? 'disabled' : ''} title="${esc(l.id === d.quality ? 'In use' : l.downloaded ? 'Switch to ' + l.label : 'Download ' + l.download + ' to use ' + l.label)}">${esc(l.label)}${l.id === d.recommended ? ' ★' : ''}</button>`).join('')}</div>`;
    }
  }
  const rr = $('#ai-retime-row');
  if (rr) {
    rr.hidden = !(d.enabled && d.retime > 0);
    if (!rr.hidden) rr.innerHTML = `<div><b>Re-time with this quality</b><div class="note">${plural(d.retime, 'song')} ${d.retime === 1 ? 'was' : 'were'} timed at a lower quality. This times ${d.retime === 1 ? 'it' : 'them'} again in the background, one at a time.</div></div><button class="pill-btn ghost" data-act="ai-retime">Re-time ${d.retime === 1 ? 'it' : 'all'}</button>`;
  }
  const wr = $('#ai-words-row');
  if (wr) {
    wr.hidden = !(d.enabled && d.unworded > 0);
    if (!wr.hidden) wr.innerHTML = `<div><b>Add word timing</b><div class="note">${plural(d.unworded, 'song')} you synced earlier ${d.unworded === 1 ? 'has' : 'have'} line timing only. This times ${d.unworded === 1 ? 'it' : 'them'} again in the background, one at a time.</div></div><button class="pill-btn ghost" data-act="add-word-timing">Add to ${d.unworded === 1 ? 'it' : 'all'}</button>`;
  }
  if (d.installing || (d.enabled && d.remaining)) aiSyncTimer = setTimeout(refreshAiSync, 3000);
}
async function wipe(kind) {
  const cfg = {
    recs: { title: 'Reset recommendations?', text: 'Liked songs, listening history and play counts will be cleared.', ok: 'Reset' },
    playlists: { title: 'Delete all playlists?', text: 'Every playlist is removed. Your songs stay.', ok: 'Delete' },
    all: { title: 'Delete everything?', text: 'Every song file, playlist, like and your listening history will be permanently deleted. This cannot be undone.', ok: 'Delete everything' },
  }[kind];
  if (!await modal({ ...cfg, danger: true })) return;
  try {
    if (kind === 'recs') await api('/api/history', { method: 'DELETE' });
    else if (kind === 'playlists') await api('/api/playlists', { method: 'DELETE' });
    else { audio.pause(); audio.removeAttribute('src'); P.cur = null; P.ctx = []; P.order = []; P.userQ = []; P.pos = -1; await api('/api/tracks', { method: 'DELETE' }); await api('/api/playlists', { method: 'DELETE' }); await api('/api/history', { method: 'DELETE' }); renderBarTrack(); renderNP(); }
  } catch (e) { toast(e.message); return; }
  S.cache = {}; S.mixNews = {}; S.recs = null;
  await loadAll(); renderRoute(true); toast('Done');
}

function renderPlaylists() {
  $('#view').innerHTML = `<h1 class="big">Playlists</h1>
    <div class="actions" style="margin-top:18px"><button class="pill-btn" data-act="new-playlist">New playlist</button><button class="pill-btn ghost" data-act="artist-playlists">From artists</button></div>
    ${S.playlists.length ? `<div class="grid open">${S.playlists.map(playlistCard).join('')}</div>` : '<div class="empty"><b>No playlists yet</b>Create one, then add songs from the ••• menu on any song.</div>'}`;
}

function renderPlaylist(id) {
  const pl = S.playlists.find(p => p.id === id);
  if (!pl) { $('#view').innerHTML = `<div class="empty"><b>Playlist not found</b></div>`; return; }
  const ids = sourceIds('playlist:' + id);
  const menu = `<button class="ghost-btn" data-act="playlist-menu" data-id="${esc(id)}" aria-label="More options">${ICON.more}</button><button class="pill-btn ghost" data-act="add-songs" data-pl="${esc(id)}">+ Add songs</button>`;
  let recs = '';
  if (ids.length) {
    const seeds = new Map();
    for (const x of ids) { const k = akey(trackOf(x)); seeds.set(k, (seeds.get(k) || 0) + 1); }
    const r = spread(scoreTracks(new Map([...seeds].map(([k, n]) => [k, Math.min(1, n / 2)])), { exclude: new Set(ids), novelty: 0.1 }), 6);
    recs = r.length ? `<div class="sect-title">Recommended songs</div><div class="note" style="margin-bottom:8px">Based on what is in this playlist</div>${recRows(r.map(t => t.id), id)}` : '';
  }
  const cover = `<div class="cover-wrap">${playlistArt(pl)}<button class="cover-btn" data-act="pl-cover" data-id="${esc(id)}">${ICON.image}<span>Change cover</span></button></div>`;
  const by = plSortOf(id), custom = by === 'custom';
  const chips = ids.length > 1 ? `<div class="pl-sorts">${Object.entries({ custom: 'Custom order', added: 'Recently added', title: 'Title', artist: 'Artist', plays: 'Most played' }).map(([k, v]) => `<button class="chip ${by === k ? 'on' : ''}" data-act="pl-sort" data-pid="${esc(id)}" data-sort="${k}">${v}</button>`).join('')}${custom ? '' : '<span class="note">Switch to Custom order to drag songs around.</span>'}<input class="pl-find" type="search" placeholder="Find in playlist" aria-label="Find in playlist" autocomplete="off"></div>` : '';
  const created = pl.created ? ` · Created ${new Date(pl.created * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })}` : '';
  $('#view').innerHTML = `${heroHTML({ kind: 'Playlist', title: pl.name, art: cover, note: pl.description ? `<button class="hero-desc" type="button" data-act="pl-describe" data-id="${esc(id)}" title="Edit description">${esc(pl.description)}</button>` : '', meta: `<b>${plural(ids.length, 'song')}</b>${ids.length ? ` · ${fmtLong(totalDur(ids))}` : ''}${created}` })}
    ${ids.length ? actionsHTML('playlist:' + id, { menu }) + chips + trackRows(ids, custom ? { removeFrom: id, sort: 'playlist:' + id } : { removeFrom: id }) : `<div class="actions">${menu}</div><div class="empty"><b>This playlist is empty</b>Add songs from any song's ••• menu, or pick from the recommendations below.</div>`}`;
}
function recRows(ids, pid) {
  return ids.map(id => { const t = trackOf(id); return `<div class="wrow">${artHTML(t)}<div style="min-width:0"><div class="tt">${esc(t.title)}</div><div class="ta">${esc(artistText(t))}</div></div><button class="add-btn" data-act="add-to-pl" data-pid="${esc(pid)}" data-id="${esc(id)}">Add</button></div>`; }).join('');
}

function renderMix(n) {
  const m = mixes().find(x => String(x.n) === String(n));
  if (!m) { $('#view').innerHTML = `<div class="empty"><b>Mix not found</b>Play a few songs and it will be rebuilt.</div>`; return; }
  const entries = mixEntries(m), news = mixNews(m), ids = mixIds(m), key = regList(ids);
  const rows = entries.map((e, i) => e.web ? webRowHTML(e.web, i + 1, key, i) : rowHTML(e.id, i, key, { n: i + 1 })).join('');
  const addAll = news.length ? `<button class="pill-btn ghost" data-act="add-all-new" data-n="${m.n}">Add ${news.length} new songs</button>` : '';
  $('#view').innerHTML = `<div class="kicker">Made for you</div>${heroHTML({ kind: '', title: m.name, art: mosaicHTML(m.ids), meta: `<b>${esc(m.artists.join(', '))}</b> and more · ${plural(m.ids.length, 'song')}${news.length ? ` · <b>${news.length} new</b>` : ''}` })}${actionsHTML('mix:' + n, { menu: addAll })}
    <div class="tl">${tlHead(true)}${rows}</div>
    ${news.length ? '<div class="note" style="margin-top:14px">NEW songs come from artists related to this mix and play as 30 second previews. Playing the mix also adds the first five to your library in the background.</div>' : '<div class="note" style="margin-top:14px">Finding new songs from related artists…</div>'}`;
  ensureMixNews();
}

/* Adds new songs one at a time; each preview in the queue is swapped for the full song when it lands. */
async function autoAddNews(items, label) {
  for (const it of items) {
    if (label && P.label !== label) return;
    if (owned(it)) continue;
    const pv = S.pv.get('pv:' + it.id) || S.pv.get(registerPv(it));
    if (await downloadPv(pv)) toast(`Added to library: ${it.title}`);
  }
}

function renderAlbums() {
  const list = albums().slice().sort((a, b) => a.artist.localeCompare(b.artist) || a.name.localeCompare(b.name));
  const unnamed = S.tracks.filter(t => !t.album).length;
  $('#view').innerHTML = `<h1 class="big">Albums</h1>
    <div class="statline">${list.length ? `<b>${list.length}</b> albums` : 'No album names yet'}${unnamed ? ` · looking up names for ${plural(unnamed, 'song')} in the background` : ''}</div>
    ${list.length ? `<div class="grid open" style="margin-top:22px">${list.map(albumCard).join('')}</div>` : '<div class="empty"><b>Albums will appear here</b>Vinyl looks up album names for your songs in the background. Check back in a minute.</div>'}`;
}

function renderAlbum(key) {
  const a = albums().find(x => x.key === key);
  if (!a) { $('#view').innerHTML = `<div class="empty"><b>Album not found</b></div>`; return; }
  const ids = sourceIds('album:' + key);
  $('#view').innerHTML = `${heroHTML({ kind: 'Album', title: a.name, art: albumArt(a), meta: `<a href="#/artist/${enc(a.artist)}"><b>${esc(a.artist)}</b></a> · ${plural(ids.length, 'song')} · ${fmtLong(totalDur(ids))}` })}
    ${actionsHTML('album:' + key)}${trackRows(ids, { album: false })}<div id="album-more"></div>`;
  loadAlbumMore(a);
}
/* The rest of the album from the web catalog: shown as 30 second previews, and only downloaded if you ask. */
async function loadAlbumMore(a) {
  let res;
  try { res = await dz(`album?artist=${enc(a.artist)}&name=${enc(a.name)}`); } catch { return; }
  const box = $('#album-more');
  if (!box || route.name !== 'album' || route.arg !== a.key || !res?.found) return;
  const have = new Set(a.tracks.map(t => normTitle(t.title)));
  const items = stash((res.tracks || []).filter(t => !have.has(normTitle(t.title)) && !owned(t)));
  if (!items.length) return;
  S.albumMore = items;
  box.innerHTML = `<div class="sect-title">More from this album</div>
    <div class="note" style="margin:-4px 0 12px">${plural(items.length, 'song')} you don't have yet. They play as 30 second previews; nothing is downloaded unless you add it.</div>
    <div class="actions" style="margin-bottom:6px"><button class="pill-btn" data-act="add-album">Add all ${items.length} to library</button></div>
    ${previewRows(items)}`;
}

function renderArtist(name) {
  const k = name.toLowerCase(), T = taste(), ids = sourceIds('artist:' + k);
  if (!ids.length) { $('#view').innerHTML = `<div class="empty"><b>No songs by ${esc(name)}</b></div>`; return; }
  const plays = ids.reduce((s, id) => s + (trackOf(id).plays || 0), 0);
  $('#view').innerHTML = `${heroHTML({ kind: 'Artist', title: T.names.get(k) || name, art: artHTML(trackOf(ids[0])), round: true, meta: `<b>${plural(ids.length, 'song')}</b>${plays ? ` · ${plural(plays, 'play')}` : ''}` })}
    ${actionsHTML('artist:' + k)}
    ${artistSections(ids)}`;
  loadArtistProfile(T.names.get(k) || name, ids, $('#artist-popular'));
}

function artistSections(ids) {
  const library = ids.length ? `<h2 class="sect-title" style="margin-top:6px">In Library</h2>${trackRows(ids)}` : '';
  return `${library}<h2 class="sect-title">Popular</h2><div id="artist-popular"><div class="note">Loading popular songs…</div></div>`;
}

function missingArtistSongs(items, ids) {
  // Check current library data too, since catalog results can predate a download.
  const titleKey = title => title.normalize('NFKC').trim().toLowerCase();
  const local = new Set(ids.map(id => titleKey(trackOf(id).title)));
  return (items || []).filter(item => !item.in_library && !local.has(titleKey(item.title)));
}

function popularRows(items) {
  if (!items.length) return '<div class="note">No new popular songs available.</div>';
  const tracks = items.map(registerPv), key = regList(tracks);
  return items.map((item, i) => webRow(item, 'add-catalog', { id: tracks[i], key, index: i })).join('');
}
/* A photo, fan count and short bio from the web (Deezer + Wikipedia). Profiles are remembered for a week, so an
   artist you have opened (or just pointed at) shows up instantly. Nothing is shown if the artist isn't found. */
const PROFILE_DAYS = 7;
const profileKey = name => name.trim().toLowerCase();
function savedProfile(name) {
  const hit = lsGet('vinyl.profiles', {})[profileKey(name)];
  return hit && Date.now() - hit.at < PROFILE_DAYS * 864e5 ? hit.res : null;
}
function fetchProfile(name) {
  return dz(`profile?artist=${enc(name)}`).then(res => {
    if (res && res.complete !== false) {
      const all = lsGet('vinyl.profiles', {}), keys = Object.keys(all);
      if (keys.length > 150) keys.sort((x, y) => all[x].at - all[y].at).slice(0, 30).forEach(k => delete all[k]);
      all[profileKey(name)] = { at: Date.now(), res }; lsSet('vinyl.profiles', all);
    }
    return res;
  }).catch(() => null);
}
function applyProfile(name, res) {
  const hero = $('#view .hero');
  if (!res || !hero || $('h1', hero)?.textContent !== name || $('.bio', hero.parentElement)) return;
  const pic = res.picture || res.image;
  if (pic) { const art = $('.art', hero); art.innerHTML = ''; art.style.background = `center/cover url('${pic}')`; }
  if (res.fans) $('.meta', hero).insertAdjacentHTML('beforeend', ` · ${new Intl.NumberFormat(undefined, { notation: 'compact' }).format(res.fans)} fans`);
  if (res.bio) hero.insertAdjacentHTML('afterend', `<div class="bio"><p data-act="toggle-bio" title="Click to read more">${esc(res.bio)}</p>${res.bio_url ? `<a class="bio-src" data-url="${esc(res.bio_url)}" href="${esc(res.bio_url)}">From Wikipedia</a>` : ''}</div>`);
}
async function loadArtistProfile(name, ids, box) {
  const profile = savedProfile(name) || await fetchProfile(name);
  if (!box.isConnected) return;
  applyProfile(name, profile);
  if (profile?.id) {
    try {
      const res = await dz(`artist?id=${enc(profile.id)}`);
      if (box.isConnected) box.innerHTML = popularRows(missingArtistSongs(res.tracks, ids));
      return;
    } catch { /* Keep the local library usable offline. */ }
  }
  box.innerHTML = '<div class="note">Popular songs are unavailable for this artist.</div>';
}
/* Pointing at an artist's name or card starts the lookup, so it is usually ready by the time you click. */
let profileHover = 0;
document.addEventListener('mouseover', e => {
  const el = e.target.closest?.('a[href^="#/artist/"]'); if (!el) return;
  const name = decodeURIComponent(el.getAttribute('href').slice('#/artist/'.length));
  if (!name || savedProfile(name)) return;
  clearTimeout(profileHover); profileHover = setTimeout(() => fetchProfile(name), 150);
});

const DEFAULT_DIR = { added: 'desc', title: 'asc', artist: 'asc', plays: 'desc', album: 'asc', duration: 'asc' }; // what the first click on each column gives
const sortDirNow = () => S.sortDir || DEFAULT_DIR[S.sort] || 'desc';
function setSort(key) { // a new column starts in its natural direction; the active one reverses
  if (S.sort === key) S.sortDir = sortDirNow() === 'asc' ? 'desc' : 'asc'; else { S.sort = key; S.sortDir = DEFAULT_DIR[key] || 'desc'; }
  lsSet('vinyl.sort', S.sort); lsSet('vinyl.sortDir', S.sortDir);
  followSort(librarySorted()); renderRoute(true);
}
const fmtDate = secs => secs ? new Date(secs * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : '';
const SORT_BY = { album: (a, b) => (a.album || '').localeCompare(b.album || '') || a.title.localeCompare(b.title), duration: (a, b) => (a.duration || 0) - (b.duration || 0), added: (a, b) => b.added - a.added, title: (a, b) => a.title.localeCompare(b.title), artist: (a, b) => (a.artist || '').localeCompare(b.artist || '') || a.title.localeCompare(b.title), plays: (a, b) => (b.plays || 0) - (a.plays || 0) };
const sortIds = (ids, by) => SORT_BY[by] ? ids.map(trackOf).filter(Boolean).sort(SORT_BY[by]).map(t => t.id) : ids;
const plSortOf = pid => lsGet('vinyl.plSort', {})[pid] || 'custom';
/* The Songs page's list in the order it is showing. */
function librarySorted() {
  const ts = S.tracks.slice().sort(SORT_BY[S.sort] || SORT_BY.added);
  if (sortDirNow() !== (DEFAULT_DIR[S.sort] || 'desc')) ts.reverse();
  return ts.map(t => t.id);
}
/* Re-sorting the list that is playing: carry on from the current song in the new order. */
function followSort(ids) {
  const now = new Set(ids);
  if (!P.cur || P.label !== sourceLabelForRoute() || !P.ctx.every(id => now.has(id))) return;
  const at = P.order[P.pos] || P.cur.id;
  P.ctx = ids.slice();
  if (!P.shuffle) { P.order = ids.slice(); P.pos = P.order.indexOf(at); }
  saveStateSoon();
}
const songColumns = { artwork: 'Artwork', artist: 'Artist', album: 'Album', added: 'Date added', time: 'Time' };
const savedColumns = lsGet('vinyl.hiddenColumns', []);
const hiddenColumns = new Set(Array.isArray(savedColumns) ? savedColumns : []);

function applySongColumns() {
  const list = $('.tl.has-added');
  if (!list) return;
  for (const key of Object.keys(songColumns)) list.classList.toggle('hide-' + key, hiddenColumns.has(key));
}

function showSongColumns(x, y) {
  const trigger = $('#show-columns');
  const items = Object.entries(songColumns).map(([key, label]) => ({
    label, icon: ICON.check, keep: true,
    run() {
      if (hiddenColumns.has(key)) hiddenColumns.delete(key);
      else hiddenColumns.add(key);
      lsSet('vinyl.hiddenColumns', [...hiddenColumns]);
      applySongColumns();
      updateChecks();
    },
  }));
  function updateChecks() {
    Object.keys(songColumns).forEach((key, i) => {
      const button = menu.querySelector(`[data-mi="${i}"]`);
      button.setAttribute('aria-pressed', String(!hiddenColumns.has(key)));
    });
  }
  items.push({ sep: true }, { label: 'Restore defaults', run() {
    hiddenColumns.clear();
    lsSet('vinyl.hiddenColumns', []);
    applySongColumns();
    trigger.focus();
  } });
  openMenu(x, y, items);
  trigger.setAttribute('aria-expanded', 'true');
  updateChecks();
}

function renderLibrary_() {
  const sorts = { added: 'Recently added', title: 'Title', artist: 'Artist', plays: 'Most played' };
  const ids = librarySorted();
  $('#view').innerHTML = `<h1 class="big">Your songs</h1><div class="meta note" style="margin-top:6px">${plural(ids.length, 'song')} · ${fmtLong(totalDur(ids))}</div>
    <div class="actions" style="margin-top:10px"><button class="go lg" data-act="play-ids" data-key="all" aria-label="Play all">${ICON.play}</button>
    ${Object.entries(sorts).map(([k, v]) => `<button class="chip ${S.sort === k ? 'on' : ''}" data-act="sort" data-sort="${k}">${v}</button>`).join('')}</div>
    ${ids.length ? trackRows(ids, { songs: true }) : `<div class="empty"><b>No songs yet</b><div class="drop" style="justify-content:center"><button class="pill-btn" data-act="add-songs">Add songs from this computer</button><button class="pill-btn ghost" data-act="goto-add">Add from a link</button></div></div>`}`;
  applySongColumns();
}

/* Search text: case, accents and punctuation don't matter ("beyonce" finds "Beyoncé", "black panther"
   finds "_Black Panther_", "dont" finds "Don't"). Stylised letters match too: "fein" finds "FE!N", "mister" finds "MI$TER". */
const FOLD = { 'ø': 'o', 'æ': 'ae', 'œ': 'oe', 'ß': 'ss', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i' };
const foldText = (x, leet) => {
  let t = String(x || '').toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[øæœßłđðþı]/g, c => FOLD[c]);
  if (leet) t = t.replace(/!/g, 'i').replace(/\$/g, 's').replace(/@/g, 'a');
  return t.replace(/&/g, ' and ').replace(/['’‘`.]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
};
const searchText = x => { const a = foldText(x), b = foldText(x, true); return a === b ? a : a + ' | ' + b; };
const searchWords = q => foldText(q).split(' ').filter(Boolean);
const matchesAll = (text, words) => words.every(w => text.includes(w));
let searchIdx = { ver: -1, map: new Map() };
function trackSearchText(t) { // built once per library version, not on every keystroke
  if (searchIdx.ver !== S.ver) searchIdx = { ver: S.ver, map: new Map() };
  let h = searchIdx.map.get(t.id);
  if (h === undefined) { h = searchText(`${t.title} ${t.artist} ${t.album || ''}`); searchIdx.map.set(t.id, h); }
  return h;
}
const SEARCH_SHOWN = 30;

function renderSearch() {
  const q = S.q.trim(), view = $('#view');
  if (!q) {
    const T = taste(), cols = ['#e8115b', '#1e3264', '#8d67ab', '#e13300', '#148a08', '#dc148c', '#477d95', '#af2896', '#503750', '#006450'];
    view.innerHTML = `<h1 class="big">Search</h1><div class="note" style="margin-top:6px">Find songs, artists and playlists in your library, or add new music from the catalog.</div>
      ${T.top.length || S.tracks.length ? `<div class="sect-title">Browse your artists</div><div class="browse">${[...T.byArtist.keys()].slice(0, 24).map((k, i) => `<a class="tile" style="background:${cols[hash32(k) % cols.length]}" href="#/artist/${enc(T.names.get(k))}">${esc(T.names.get(k))}${artHTML((T.byArtist.get(k) || [])[0])}</a>`).join('')}</div>` : ''}`;
    return;
  }
  const nq = foldText(q), words = searchWords(q);
  if (S.searchAllFor !== q) S.searchAll = false; // "Show all" is per query
  const hit = t => matchesAll(trackSearchText(t), words);
  const songs = S.tracks.filter(hit).sort((a, b) => (b.plays || 0) - (a.plays || 0));
  const T = taste(), artists = [...T.byArtist.keys()].filter(k => matchesAll(searchText(T.names.get(k)), words));
  const pls = S.playlists.filter(p => matchesAll(searchText(p.name), words));
  let top = '';
  if (artists.length && (foldText(T.names.get(artists[0])).startsWith(nq) || !songs.length)) {
    const k = artists[0], t0 = T.byArtist.get(k)[0];
    top = `<div class="tr-card" data-href="#/artist/${enc(T.names.get(k))}" tabindex="0" role="link">${artHTML(t0, 'round')}<div class="t">${esc(T.names.get(k))}</div><div class="s">Artist</div><button class="go" data-act="play-card" data-play="artist:${esc(k)}" aria-label="Play">${ICON.play}</button></div>`;
  } else if (songs.length) {
    const t = songs[0];
    top = `<div class="tr-card" data-id="${esc(t.id)}" data-act="play-one" tabindex="0">${artHTML(t)}<div class="t">${esc(t.title)}</div><div class="s">${esc(artistText(t))}<span class="tag">Song</span></div><button class="go" data-act="play-one" data-id="${esc(t.id)}" aria-label="Play">${ICON.play}</button></div>`;
  }
  view.innerHTML = `${songs.length || artists.length || pls.length ? `<div class="top-result"><div><div class="sect-title" style="margin-top:6px">Top result</div>${top}</div>
      <div><div class="sect-title" style="margin-top:6px">Songs</div>${songs.length ? trackRows(songs.slice(0, 5).map(t => t.id), { album: false }).replace('<div class="tl-head">', '<div class="tl-head" hidden>') : '<div class="note">No matching songs in your library.</div>'}</div></div>` : `<div class="empty"><b>Nothing in your library for "${esc(q)}"</b>Try the catalog results below.</div>`}
    ${songs.length > 5 ? `<div class="sect-title">More songs</div>` + trackRows(songs.slice(5, S.searchAll ? songs.length : SEARCH_SHOWN).map(t => t.id)) : ''}
    ${!S.searchAll && songs.length > SEARCH_SHOWN ? `<div class="web-more"><button class="chip" data-act="search-all">Show all ${plural(songs.length, 'song')}</button></div>` : ''}
    ${artists.length ? shelf('Artists', '', artists.slice(0, 12).map(artistCard)) : ''}
    ${(() => { const als = albums().filter(a => matchesAll(searchText(`${a.name} ${a.artist}`), words)); return als.length ? shelf('Albums', '', als.slice(0, 12).map(albumCard)) : ''; })()}
    ${pls.length ? shelf('Playlists', '', pls.map(playlistCard)) : ''}
    <div id="web-search"></div>`;
  clearTimeout(renderSearch.t);
  if (web.q === q && (web.cat !== null || web.catErr)) drawWeb(); // same query redrawn ("Show all"): keep the catalog results
  else renderSearch.t = setTimeout(() => webSearch(q), 450);
}
/* "From the catalog" (Apple's catalog) plus a YouTube search for things the catalog doesn't have (remixes, edits, new uploads). */
const WEB_SHOWN = 8;
let web = { q: '', cat: null, catErr: '', yt: null, ytErr: '', more: false };
const webRow = (i, act, list = null) => {
  const attrs = list ? `data-id="${esc(list.id)}" data-list="${list.key}" data-i="${list.index}"` : '';
  const classes = list ? `row web-row ${P.cur?.id === list.id ? 'now' : ''}` : '';
  return `<div class="wrow ${classes}" ${attrs}><div class="art" style="background-image:url('${esc(i.thumbnail)}')"></div><div style="min-width:0"><div class="tt">${esc(i.title)}</div><div class="ta">${esc(i.artist)}${i.album ? ' · ' + esc(i.album) : ''}${act === 'add-yt' && i.duration ? ' · ' + fmt(i.duration) : ''}</div></div><button class="add-btn ${i.in_library ? 'done' : ''}" data-act="${act}" data-key="${esc(i.id)}" ${i.in_library ? 'disabled' : ''}>${i.in_library ? 'In library' : 'Add'}</button></div>`;
};
function drawWeb() {
  const box = $('#web-search'); if (!box || S.q.trim() !== web.q) return;
  const cat = web.cat, yt = web.yt;
  let html = `<div class="sect-title">From the catalog</div>`;
  if (cat === null && !web.catErr) html += `<div class="note">Searching…</div>`;
  else if (web.catErr) html += `<div class="note">${esc(web.catErr)} <button class="chip" data-act="web-retry">Retry</button></div>`;
  else {
    const list = web.more ? cat : cat.slice(0, WEB_SHOWN);
    html += `<div class="web">${list.map(i => webRow(i, 'add-catalog')).join('') || '<div class="note">No catalog results.</div>'}</div>`;
    if (!web.more && cat.length > WEB_SHOWN) html += `<div class="web-more"><button class="chip" data-act="web-more">Show ${cat.length - WEB_SHOWN} more</button></div>`;
  }
  if (yt === 'loading') html += `<div class="sect-title">From YouTube</div><div class="note">Searching YouTube…</div>`;
  else if (Array.isArray(yt)) html += `<div class="sect-title">From YouTube</div><div class="web">${yt.map(i => webRow(i, 'add-yt')).join('') || '<div class="note">No YouTube results.</div>'}</div>`;
  else if (web.ytErr) html += `<div class="sect-title">From YouTube</div><div class="note">${esc(web.ytErr)} <button class="chip" data-act="web-yt">Retry</button></div>`;
  else if (cat !== null || web.catErr) html += `<div class="web-more">${cat && cat.length < 3 ? '<div class="note" style="margin-bottom:8px">Not many catalog results. Remixes, edits and new uploads are usually on YouTube.</div>' : ''}<button class="chip" data-act="web-yt">Search YouTube</button></div>`;
  box.innerHTML = html;
}
async function webYouTube() {
  const q = web.q; if (web.yt === 'loading') return;
  web.yt = 'loading'; web.ytErr = ''; drawWeb();
  let results;
  try { results = (await api(`/api/search?source=youtube&q=${enc(q)}`)).results; }
  catch (e) { if (web.q === q) { web.yt = null; web.ytErr = e.message; drawWeb(); } return; }
  if (web.q !== q) return;
  results.forEach(i => { S.webItems[i.id] = i; });
  web.yt = results; drawWeb();
}
async function webSearch(q) {
  if (!$('#web-search') || S.q.trim() !== q) return;
  web = { q, cat: null, catErr: '', yt: null, ytErr: '', more: false };
  drawWeb();
  let results;
  try { results = (await api(`/api/search?q=${enc(q)}`)).results; }
  catch (e) { if (web.q === q) { web.catErr = e.message; drawWeb(); } return; }
  if (web.q !== q) return;
  S.webItems = { ...S.webItems, ...Object.fromEntries(results.map(i => [i.id, i])) };
  web.cat = results; drawWeb();
  if (results.length < 3 && !web.catErr) webYouTube();
}

function renderAdd() {
  $('#view').innerHTML = `<h1 class="big">Add music</h1>
    <div class="note" style="margin-top:6px;max-width:560px">Paste a YouTube or Spotify link for a song or a whole playlist, or search the catalog from the search bar and press Add.</div>
    <div class="drop"><input class="field" id="add-url" placeholder="https://…" aria-label="Link" style="flex:1;min-width:240px">
      <button class="pill-btn" data-act="add-url" data-mode="track">Add song</button><button class="pill-btn ghost" data-act="add-url" data-mode="playlist">Add playlist</button></div>
    <div id="deps-banner"></div>
    <div class="jobs" id="jobs"></div><div id="web-recs"></div>`;
  renderJobs(); loadWebRecs(); refreshDeps();
}

/* yt-dlp / ffmpeg: show whether they are installed, and install them with winget if not. */
let depsTimer = 0;
async function refreshDeps() {
  let d;
  try { d = await api('/api/deps'); } catch { return; }
  const missing = [!d.yt_dlp && 'yt-dlp', !d.ffmpeg && 'ffmpeg'].filter(Boolean);
  const banner = $('#deps-banner');
  const text = d.installing ? 'Installing… this can take a minute.'
    : missing.length ? `Missing: ${missing.join(' and ')}.${d.error ? ' ' + d.error : ''}${d.winget ? '' : ' winget was not found, so install them by hand.'}`
    : 'yt-dlp and ffmpeg are installed.';
  if (banner) {
    banner.innerHTML = missing.length ? `<div class="start"><h2>Vinyl needs ${missing.join(' and ')} to add music</h2><p>${esc(text)}</p>${d.winget && !d.installing ? '<div class="drop"><button class="pill-btn" data-act="install-deps">Install now</button></div>' : ''}</div>` : '';
  }
  clearTimeout(depsTimer);
  if (d.installing) depsTimer = setTimeout(refreshDeps, 2000);
  else if (S.depsWas && !missing.length) toast('Download tools are ready');
  S.depsWas = d.installing;
}
function renderJobs() {
  const box = $('#jobs'); if (!box) return;
  box.innerHTML = S.jobs.slice().reverse().map(j => `<div class="job ${j.status === 'error' ? 'err' : ''}"><div>${esc(j.label)} — ${j.status === 'done' ? esc(j.summary || 'added') : j.status === 'error' ? esc(j.error || 'failed') : esc(j.detail || j.percent || 'downloading…')}</div>${j.status === 'downloading' ? `<div class="pb"><i style="width:${Math.round((j.progress ?? j.fraction ?? 0) * 100)}%"></i></div>` : ''}</div>`).join('');
}

/* Reload the library while a big import is still running, so songs show up one by one. */
let lastLiveRefresh = 0;
function refreshWhileImporting() {
  if (Date.now() - lastLiveRefresh < 2500) return;
  lastLiveRefresh = Date.now();
  loadAll().then(() => {
    renderLibrary();
    if (['home', 'library', 'liked', 'playlist', 'playlists', 'artist'].includes(route.name)) renderRoute(true);
  }).catch(() => { });
}
async function addWithButton(button, label, body) {
  const original = button.innerHTML;
  const textButton = button.classList.contains('add-btn');
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  if (textButton) {
    button.innerHTML = 'Adding…<span class="add-outline" aria-hidden="true"></span>';
  }
  let added = false;
  try {
    const job = await startJob(label, body, { retry: () => addWithButton(button, label, body) });
    added = job.status === 'done';
  } finally {
    button.removeAttribute('aria-busy');
    button.disabled = added;
    button.innerHTML = added ? (textButton ? 'In library' : ICON.check) : original;
    button.classList.toggle('done', added);
  }
}

async function startJob(label, body, { quiet = false, retry } = {}) {
  const job = { label, status: 'downloading', fraction: 0 };
  S.jobs.push(job); renderJobs();
  try {
    const { job_id } = await api('/api/download', { method: 'POST', body });
    for (;;) {
      await new Promise(r => setTimeout(r, 1000));
      const j = await api(`/api/download/${job_id}`);
      const nAdded = j.added?.length || 0, nSkipped = j.skipped?.length || 0, nFailed = j.failed?.length || 0;
      const done = nAdded + nSkipped + nFailed, total = j.total || 0;
      Object.assign(job, { status: j.status, percent: j.percent, fraction: j.fraction, error: j.error, fileId: j.id });
      if (total) { // a playlist import: the bar moves with every finished song
        job.progress = Math.min(1, (done + (j.status === 'downloading' ? (j.fraction || 0) : 0)) / total);
        job.detail = `${done} of ${total}${j.current_title && j.status === 'downloading' ? ' · ' + j.current_title : ''}`;
        job.summary = `${nAdded} added${nSkipped ? `, ${nSkipped} already in your library` : ''}${nFailed ? `, ${nFailed} failed` : ''}`;
        if (nAdded !== (job.lastAdded || 0)) { job.lastAdded = nAdded; refreshWhileImporting(); }
      }
      renderJobs();
      if (j.status !== 'downloading') break;
    }
  } catch (e) { job.status = 'error'; job.error = e.message; }
  renderJobs();
  if (job.status === 'done') { if (!quiet) toast(`Added ${label}`, { icon: ICON.check }); await loadAll(); renderLibrary(); if (['home', 'library', 'liked', 'artist', 'dz'].includes(route.name)) renderRoute(true); }
  else toast(`Couldn't add ${label}`, { retry: retry || (() => startJob(label, body, { quiet })) });
  return job;
}

function renderQueue() {
  const cur = P.cur, ctxNext = P.order.slice(P.pos + 1, P.pos + 41);
  $('#view').innerHTML = `<h1 class="big">Queue</h1>
    ${cur ? `<div class="sect-title">Now playing</div>${trackRows([cur.id], { album: false })}` : '<div class="empty"><b>Nothing is playing</b></div>'}
    ${P.userQ.length ? `<div class="sect-title" style="display:flex;justify-content:space-between;align-items:center">Next in queue <button class="chip" data-act="clear-queue">Clear queue</button></div><div class="note" style="margin:-4px 0 6px">Drag a song to reorder, or press × to remove it.</div>${trackRows(P.userQ, { album: false, sort: 'queue-user', queueSec: 'user' })}` : ''}
    ${ctxNext.length ? `<div class="sect-title">Next from ${esc(P.label || 'your library')}</div>${P.userQ.length ? '' : '<div class="note" style="margin:-4px 0 6px">Drag a song to reorder, or press × to remove it.</div>'}${trackRows(ctxNext, { album: false, sort: 'queue-ctx', queueSec: 'ctx' })}` : ''}`;
}

function queueChanged() { renderRoute(true); renderNP(); saveStateSoon(); }
function queueRemove(sec, i) {
  if (sec === 'user') P.userQ.splice(i, 1);
  else {
    const at = P.pos + 1 + i, id = P.order[at];
    P.order.splice(at, 1);
    const j = P.ctx.indexOf(id); if (j >= 0 && !P.shuffle) P.ctx.splice(j, 1);
  }
  queueChanged();
}
function queueJump(sec, i) {
  if (sec === 'user') { const [id] = P.userQ.splice(i, 1); if (id) loadTrack(id, true); }
  else { P.pos = P.pos + 1 + i; loadTrack(P.order[P.pos], true); }
  if (route.name === 'queue') renderRoute(true);
}
const moveItem = (arr, from, to) => { const [x] = arr.splice(from, 1); arr.splice(to, 0, x); };

/* ---- drag to reorder: queue sections, playlist songs and the playlists in the sidebar ---- */
const SORT_ITEMS = ':scope > .row, :scope > .lib-item';
async function onSort(kind, from, to) {
  if (kind === 'queue-user') { moveItem(P.userQ, from, to); queueChanged(); }
  else if (kind === 'queue-ctx') {
    const base = P.pos + 1; moveItem(P.order, base + from, base + to);
    if (!P.shuffle) P.ctx = P.order.slice();
    queueChanged();
  } else if (kind.startsWith('playlist:')) {
    const pid = kind.slice(9), pl = S.playlists.find(p => p.id === pid); if (!pl) return;
    const ids = (pl.track_ids || []).filter(id => S.by.has(id)); moveItem(ids, from, to);
    pl.track_ids = ids; S.ver++; followSort(ids); renderRoute(true); renderLibrary();
    try { await api(`/api/playlists/${pid}/order`, { method: 'PUT', body: { track_ids: ids } }); }
    catch { toast("Couldn't save the new order"); await refreshPlaylists(); renderRoute(true); }
  } else if (kind === 'playlists') {
    const ids = S.playlists.map(p => p.id); moveItem(ids, from, to);
    S.playlists = pinSort(ids.map(id => S.playlists.find(p => p.id === id))); S.ver++; renderLibrary();
    const ordered = S.playlists.map(p => p.id);
    try { await api('/api/playlists/order', { method: 'PUT', body: { ids: ordered } }); }
    catch { toast("Couldn't save the new order"); await refreshPlaylists(); }
  }
}
/* ---- carrying songs: drop them on a playlist in the sidebar, on Liked Songs, on Queue or on "+" ---- */
const DROP_TARGETS = '.lib-item[data-pl], .nav-link[data-nav="liked"], .nav-link[data-nav="queue"], [data-act="new-playlist"]';
const dropTargetAt = (x, y) => document.elementFromPoint(x, y)?.closest(DROP_TARGETS) || null;
async function likeMany(ids) {
  const todo = ids.filter(id => !isLiked(id));
  if (!todo.length) { toast('Already in Liked Songs'); return; }
  todo.forEach(id => S.likes.set(id, Date.now() / 1000));
  S.ver++; syncHearts(); renderLibrary();
  try {
    await Promise.all(todo.map(id => api(`/api/likes/${enc(id)}`, { method: 'PUT' })));
    toast(todo.length > 1 ? `${todo.length} songs added to Liked Songs` : 'Added to Liked Songs');
  } catch { todo.forEach(id => S.likes.delete(id)); syncHearts(); toast("Couldn't update Liked Songs", { retry: () => likeMany(ids) }); }
  if (route.name === 'liked') renderRoute(true);
}
async function dropSongs(target, ids) {
  if (target.matches('.lib-item[data-pl]')) await addToPlaylist(target.dataset.pl, ids);
  else if (target.matches('[data-nav="liked"]')) await likeMany(ids);
  else if (target.matches('[data-nav="queue"]')) queueEnd(ids);
  else if (target.matches('[data-act="new-playlist"]')) { const pl = await newPlaylist(); if (pl) await addToPlaylist(pl.id, ids); }
}

/* One drag system for the lists: rows in a sortable list reorder (line shows where), and any song row
   (selected rows travel together) can be carried to a drop target in the sidebar. */
(function enableDrag() {
  let drag = null, timer = 0, lastX = 0, lastY = 0, hover = null;
  const edge = 56; // px from the edge of the scroll area where dragging starts to scroll it
  const clearHover = () => { hover?.classList.remove('drop-target'); hover = null; };
  const stop = () => {
    clearInterval(timer); clearHover(); document.body.classList.remove('dragging-rows');
    drag?.line?.remove(); drag?.ghost?.remove(); drag?.item.classList.remove('dragging');
  };
  document.addEventListener('mousedown', e => {
    if (e.button !== 0 || e.target.closest('button:not(.lib-item),a,input,select,textarea')) return;
    const item = e.target.closest('[data-sort] > .row, [data-sort] > .lib-item, .tl > .row');
    if (!item || item.classList.contains('web-row')) return;
    const kind = item.parentElement.dataset.sort || null;
    const carry = item.matches('.row') && !!item.dataset.id && !item.dataset.id.startsWith('pv:');
    drag = { item, box: item.parentElement, kind, carry, startX: e.clientX, startY: e.clientY, started: false };
    drag.from = kind ? [...drag.box.querySelectorAll(SORT_ITEMS)].indexOf(item) : -1;
  });
  document.addEventListener('mousemove', e => {
    if (!drag) return;
    lastX = e.clientX; lastY = e.clientY;
    if (!drag.started) {
      if (Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) < 6) return;
      drag.started = true; drag.item.classList.add('dragging'); document.body.classList.add('dragging-rows');
      if (drag.kind) {
        drag.line = document.createElement('div'); drag.line.className = 'drop-line'; document.body.append(drag.line);
        drag.scroller = drag.box.closest('.view, .lib-list');
      }
      if (drag.carry) { // which songs travel: the selected rows, if this row is one of them
        const sel = [...document.querySelectorAll('.row.sel')].filter(r => r.dataset.id && !r.dataset.id.startsWith('pv:'));
        drag.ids = sel.includes(drag.item) && sel.length > 1 ? [...new Set(sel.map(r => r.dataset.id))] : [drag.item.dataset.id];
        drag.ghost = document.createElement('div'); drag.ghost.className = 'drag-ghost';
        drag.ghost.textContent = drag.ids.length > 1 ? `${drag.ids.length} songs` : (trackOf(drag.ids[0])?.title || 'Song');
        document.body.append(drag.ghost);
      }
      timer = setInterval(tick, 30);
    }
    move();
  });
  function tick() { // keep scrolling while the pointer rests near an edge
    const r = drag?.scroller?.getBoundingClientRect();
    if (r) { if (lastY < r.top + edge) drag.scroller.scrollTop -= 14; else if (lastY > r.bottom - edge) drag.scroller.scrollTop += 14; }
    if (drag) move();
  }
  function move() {
    if (drag.ghost) Object.assign(drag.ghost.style, { left: lastX + 14 + 'px', top: lastY + 10 + 'px' });
    const target = drag.carry ? dropTargetAt(lastX, lastY) : null;
    if (target !== hover) { clearHover(); if (target) { target.classList.add('drop-target'); hover = target; } }
    drag.target = target;
    if (drag.line) { drag.line.style.display = target ? 'none' : ''; if (!target) place(lastY); }
  }
  function place(y) {
    const items = [...drag.box.querySelectorAll(SORT_ITEMS)];
    let to = items.length;
    for (let i = 0; i < items.length; i++) { const r = items[i].getBoundingClientRect(); if (y < r.top + r.height / 2) { to = i; break; } }
    drag.to = to;
    const ref = items[Math.min(to, items.length - 1)].getBoundingClientRect(), box = drag.box.getBoundingClientRect();
    Object.assign(drag.line.style, { left: box.left + 'px', width: box.width + 'px', top: (to < items.length ? ref.top : ref.bottom) - 1 + 'px' });
  }
  document.addEventListener('mouseup', () => {
    if (!drag) return;
    const d = drag; stop(); drag = null;
    if (!d.started) return;
    const swallow = ev => { ev.stopPropagation(); ev.preventDefault(); };
    window.addEventListener('click', swallow, { capture: true, once: true }); // the drop must not also count as a click
    setTimeout(() => window.removeEventListener('click', swallow, true), 0);
    if (d.target && d.carry) { dropSongs(d.target, d.ids); return; }
    if (!d.kind) return;
    let to = d.to; if (to > d.from) to--;
    if (to !== d.from) onSort(d.kind, d.from, to);
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && drag?.started) { stop(); drag = null; } });
  addEventListener('blur', () => { if (drag) { stop(); drag = null; } });
})();

/* ---- adding songs from this computer ---- */
const AUDIO_RE = /\.(mp3|wav|m4a|flac|ogg|opus|aac)$/i;
function pickSongs(playlistId) {
  const input = document.createElement('input');
  input.type = 'file'; input.multiple = true; input.accept = '.mp3,.wav,.m4a,.flac,.ogg,.opus,.aac,audio/*';
  input.onchange = () => uploadSongs([...input.files], { playlistId });
  input.click();
}
/* Files and whole folders from a drop. The entries must be taken before the first await. */
async function filesFromDrop(dt) {
  const out = [];
  const entries = [...(dt.items || [])].map(i => i.webkitGetAsEntry?.()).filter(Boolean);
  const files = [...(dt.files || [])];
  const walk = async entry => {
    if (entry.isFile) await new Promise(res => entry.file(f => { out.push(f); res(); }, res));
    else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise(res => reader.readEntries(res, () => res([])));
        if (!batch.length) break;
        for (const e of batch) await walk(e);
      }
    }
  };
  if (entries.length) for (const e of entries) await walk(e); else out.push(...files);
  return out;
}
let uploadChain = Promise.resolve();
const uploadSongs = (files, opts) => (uploadChain = uploadChain.then(() => doUpload(files, opts)).catch(() => { }));
async function refreshAfterUpload() {
  await loadAll(); renderLibrary();
  if (['home', 'library', 'albums', 'album', 'liked', 'playlist'].includes(route.name)) renderRoute(true);
}
async function doUpload(files, { playlistId = null } = {}) {
  files = files.filter(f => AUDIO_RE.test(f.name));
  if (!files.length) { toast('Drop audio files: MP3, M4A, FLAC, WAV, OGG, OPUS or AAC'); return; }
  let tray = $('#uptray');
  if (!tray) { tray = document.createElement('div'); tray.id = 'uptray'; tray.className = 'uptray'; document.body.append(tray); }
  const show = (i, name) => { tray.innerHTML = `<div class="t">Adding songs · ${i + 1} of ${files.length}</div><div class="s">${esc(name)}</div><div class="pb"><i style="width:${Math.round(i / files.length * 100)}%"></i></div>`; };
  let added = 0, dupes = 0, failed = 0; const ids = [];
  for (let i = 0; i < files.length; i++) {
    show(i, files[i].name);
    try {
      const r = await fetch('/api/upload?name=' + enc(files[i].name), { method: 'POST', body: files[i] });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || r.statusText);
      ids.push(j.id); if (j.duplicate) dupes++; else added++;
    } catch { failed++; }
    if ((i + 1) % 4 === 0 && i + 1 < files.length) await refreshAfterUpload(); // songs appear as they land
  }
  tray.remove();
  await refreshAfterUpload();
  if (playlistId && ids.length) await addToPlaylist(playlistId, ids);
  toast([added ? `Added ${plural(added, 'song')}` : '', dupes ? `${dupes} already in your library` : '', failed ? `${failed} failed` : ''].filter(Boolean).join(' · ') || 'Nothing added');
}
/* Drop files or folders anywhere in the window. Dropping on a playlist in the sidebar (or while looking
   at a playlist) puts the songs in that playlist too. */
(function enableFileDrop() {
  let depth = 0;
  const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
  const zone = $('#dropzone');
  const playlistUnder = e => document.elementFromPoint(e.clientX, e.clientY)?.closest('.lib-item[data-pl]');
  const reset = () => { depth = 0; zone.hidden = true; $$('.lib-item.drop-target').forEach(x => x.classList.remove('drop-target')); };
  addEventListener('dragenter', e => {
    if (!hasFiles(e)) return;
    e.preventDefault(); depth++;
    const pl = route.name === 'playlist' ? S.playlists.find(p => p.id === route.arg) : null;
    $('b', zone).textContent = pl ? `Drop songs to add them to "${pl.name}"` : 'Drop songs or folders to add them to your library';
    zone.hidden = false;
  });
  addEventListener('dragover', e => {
    if (!hasFiles(e)) return;
    e.preventDefault(); e.dataTransfer.dropEffect = 'copy';
    const t = playlistUnder(e);
    $$('.lib-item.drop-target').forEach(x => { if (x !== t) x.classList.remove('drop-target'); });
    t?.classList.add('drop-target');
  });
  addEventListener('dragleave', e => { if (hasFiles(e) && --depth <= 0) reset(); });
  addEventListener('drop', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    const playlistId = playlistUnder(e)?.dataset.pl || (route.name === 'playlist' ? route.arg : null);
    const taking = filesFromDrop(e.dataTransfer); // called now: the drop's entries stop working after this event
    reset();
    taking.then(files => uploadSongs(files, { playlistId }));
  });
})();

/* ------------------------------------------------------- discover / genres */

let genreCache = null;
async function genres() { if (!genreCache) genreCache = (await dz('genres')).genres; return genreCache; }
const genreTile = (g, pick) => `<div class="gtile ${S.picked.has(String(g.id)) ? 'picked' : ''}" style="background-image:url('${esc(g.picture)}')" ${pick ? `data-act="pick-genre" data-id="${g.id}"` : `data-href="#/genre/${g.id}"`} tabindex="0" role="button" aria-label="${esc(g.name)}"><a class="gp" href="#/genre/${g.id}">${pick ? 'Preview' : 'Open'}</a><div class="gn">${esc(g.name)}</div></div>`;

function renderStart() {
  $('#view').innerHTML = `<div class="kicker">Welcome to Vinyl</div><h1 class="big">Start your crate</h1>
    <div class="start"><h2>Pick what you are into</h2>
      <p>Choose a few genres and Vinyl downloads the biggest songs from each, so there is something to play, then learns from what you play and like. Hit PREVIEW on a tile to listen first.</p>
      <div class="browse" id="genre-pick"><div class="note">Loading genres…</div></div>
      <div class="drop"><button class="pill-btn" data-act="build-library">Build my library</button><span class="note" id="pick-count">${S.picked.size} picked</span><a class="pill-btn ghost" href="#/add">Paste a link instead</a></div>
      <div class="jobs" id="jobs"></div>
    </div>`;
  genres().then(gs => { const box = $('#genre-pick'); if (box) box.innerHTML = gs.map(g => genreTile(g, true)).join(''); renderJobs(); })
    .catch(e => { const box = $('#genre-pick'); if (box) box.innerHTML = `<div class="note">${esc(e.message)}</div>`; });
}

async function buildLibrary() {
  if (!S.picked.size) { toast('Pick at least one genre'); return; }
  toast('Finding songs…');
  const lists = [];
  for (const id of S.picked) { try { lists.push(((await dz(`genre?id=${id}`)).tracks || []).filter(t => !owned(t))); } catch { /* skip */ } }
  const items = stash(roundRobin(lists, Math.min(24, S.picked.size * 4)));
  if (!items.length) { toast("Couldn't reach the catalog"); return; }
  toast(`Adding ${items.length} songs…`);
  S.picked = new Set();
  for (const it of items) await startJob(`${it.title} — ${it.artist}`, { mode: 'catalog', catalog: it.catalog }, { quiet: true });
  toast('Your crate is ready');
  renderRoute(true);
}

function renderDiscover() {
  const T = taste(), seeds = T.top.slice(0, 2).map(k => T.names.get(k));
  $('#view').innerHTML = `<div class="kicker">Explore</div><h1 class="big">Discover</h1>
    <div class="statline">Hear previews, then add what you like</div>
    <div id="web-recs"></div>
    ${seeds.map((_, i) => `<div id="dz-like-${i}"></div>`).join('')}
    <section class="shelf"><div class="shelf-head"><div><h2>Genres</h2><div class="sub">Open one for its chart and top artists</div></div></div><div class="browse" id="genre-all"><div class="note">Loading…</div></div></section>`;
  if (seeds.length) loadWebRecs();
  seeds.forEach((name, i) => similarFor(name, 10, 1).then(res => {
    const box = $(`#dz-like-${i}`); if (!box || route.name !== 'discover') return;
    const fresh = (res?.related || []).filter(a => !T.byArtist.has(a.name.toLowerCase()));
    if (fresh.length) box.innerHTML = shelf(`Artists like ${name}`, 'Not in your library yet', fresh.map(dzArtistCard));
  }));
  genres().then(gs => { const box = $('#genre-all'); if (box && route.name === 'discover') box.innerHTML = gs.map(g => genreTile(g, false)).join(''); })
    .catch(e => { const box = $('#genre-all'); if (box) box.innerHTML = `<div class="note">${esc(e.message)}</div>`; });
}

async function renderGenre(id) {
  const view = $('#view'); view.innerHTML = '<div class="note">Loading…</div>';
  let res, name = 'Genre';
  try { res = await dz(`genre?id=${enc(id)}`); name = (await genres()).find(g => String(g.id) === String(id))?.name || name; }
  catch (e) { view.innerHTML = `<div class="empty"><b>Offline</b>${esc(e.message)}</div>`; return; }
  if (route.name !== 'genre') return;
  const items = stash((res.tracks || []).filter(t => !owned(t)));
  S.view = { items };
  view.innerHTML = `<div class="kicker">Genre</div><h1 class="big">${esc(name)}</h1><div class="statline"><b>${items.length}</b> chart songs you don't have yet</div>
    <div class="actions" style="margin-top:18px"><button class="pill-btn" data-act="add-top">Add the top 10</button></div>
    ${items.length ? previewRows(items) : '<div class="empty"><b>You have the whole chart</b></div>'}
    ${res.artists?.length ? shelf('Popular artists', '', res.artists.map(dzArtistCard)) : ''}`;
  const first = $('.row', view); // the first play button should start the previews as one queue
  if (first) first.dataset.label = name;
}

async function renderDz(id) {
  const view = $('#view'); view.innerHTML = '<div class="note">Loading…</div>';
  const loading = view.firstElementChild;
  let res;
  try { res = await dz(`artist?id=${enc(id)}`); } catch (e) {
    if (loading.isConnected) view.innerHTML = `<div class="empty"><b>Offline</b>${esc(e.message)}</div>`;
    return;
  }
  if (!loading.isConnected) return;
  const a = res.artist, ids = sourceIds('artist:' + a.name.toLowerCase());
  const have = ids.length > 0;
  const items = missingArtistSongs(res.tracks, ids);
  S.view = { items };
  view.innerHTML = `<div class="kicker">Artist${have ? ' · in your library' : ' · new to you'}</div>
    <div class="hero"><div class="art round" style="background-image:url('${esc(a.picture)}')"></div><div><h1 class="big">${esc(a.name)}</h1><div class="meta"><b>${a.fans ? Math.round(a.fans / 1000).toLocaleString() + 'k fans' : ''}</b></div></div></div>
    <div class="actions">${have ? `<a class="pill-btn ghost" href="#/artist/${enc(a.name)}">Your songs</a>` : ''}${items.length ? '<button class="pill-btn" data-act="add-top">Add top songs</button>' : ''}</div>
    ${artistSections(ids)}
    ${(res.related || []).length ? shelf('Similar artists', '', res.related.map(dzArtistCard)) : ''}`;
  $('#artist-popular').innerHTML = popularRows(items);
}

/* ----------------------------------------------------------------- library */

function renderLibrary() {
  const el = $('#lib-list'); if (!el) return;
  el.innerHTML = S.playlists.map(pl => `<button class="lib-item ${route.name === 'playlist' && route.arg === pl.id ? 'on' : ''}" data-href="#/playlist/${pl.id}" data-pl="${esc(pl.id)}">${playlistArt(pl)}<div class="txt"><div class="t">${esc(pl.name)}</div></div>${pl.pinned ? `<span class="pin" title="Pinned">${ICON.pin}</span>` : ''}</button>`).join('')
    || '<p class="side-empty">No playlists yet</p>';
}

/* ------------------------------------------------------------ menus + modal */

const menu = $('#menu');
function closeMenu() {
  if (menu.hidden) return;
  const trigger = $('#show-columns[aria-expanded=true]');
  if (trigger && menu.contains(document.activeElement)) trigger.focus({ preventScroll: true });
  trigger?.setAttribute('aria-expanded', 'false');
  menu.hidden = true; menu.innerHTML = '';
}
function openMenu(x, y, items) {
  closeMenu();
  menu.innerHTML = items.map((it, i) => it.sep ? '<div class="msep"></div>' : it.head ? `<div class="mhead">${esc(it.head)}</div>` : `<button class="mi ${it.danger ? 'danger' : ''}" data-mi="${i}">${it.icon || ''}${esc(it.label)}</button>`).join('');
  menu.hidden = false;
  const w = menu.offsetWidth, h = menu.offsetHeight;
  menu.style.left = Math.max(8, Math.min(x, innerWidth - w - 8)) + 'px';
  menu.style.top = Math.max(8, Math.min(y, innerHeight - h - 8)) + 'px';
  menu._items = items;
  menu.querySelector('.mi')?.focus();
}
menu.addEventListener('click', e => {
  const b = e.target.closest('[data-mi]'); if (!b) return;
  const it = menu._items[+b.dataset.mi]; const keep = it.keep;
  if (!keep) closeMenu();
  it.run?.();
});
document.addEventListener('mousedown', e => { if (!menu.hidden && !menu.contains(e.target) && !e.target.closest('#show-columns[aria-expanded=true]')) closeMenu(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeMenu(); closeModal(); if (S.np && menu.hidden && $('#modal').hidden) { S.np = false; applyNPState(); } } });
$('#view').addEventListener('scroll', () => closeMenu());

function trackMenu(id, x, y, fromPl) {
  const t = trackOf(id); if (!t) return;
  if (t.isPv) {
    openMenu(x, y, [{ label: 'Add to library', icon: ICON.plus, run: () => addPv(t) }, { label: 'Play next', icon: ICON.play, run: () => queueNext([id]) }, { label: 'Add to queue', icon: ICON.queue, run: () => queueEnd([id]) }]);
    return;
  }
  const items = [
    { label: isLiked(id) ? 'Remove from Liked Songs' : 'Save to Liked Songs', icon: ICON.heart, run: () => toggleLike(id) },
    { label: 'Add to playlist', icon: ICON.plus, keep: true, run: () => playlistPicker([id], x, y) },
    { sep: 1 },
    { label: 'Play next', icon: ICON.play, run: () => queueNext([id]) },
    { label: 'Add to queue', icon: ICON.queue, run: () => queueEnd([id]) },
    { label: 'Go to artist', icon: ICON.user, run: () => go(`#/artist/${enc(primaryArtist(t.artist))}`) },
  ];
  items.push({ label: 'Copy song info', icon: ICON.copy, run: () => copyText(t.artist ? `${t.artist} - ${t.title}` : t.title, 'Copied song info') });
  if (S.settings?.lyrics_enabled !== false) items.push({ label: 'Refresh lyrics', icon: ICON.list, run: () => refreshLyrics(t) });
  if (fromPl) items.push({ sep: 1 }, { label: 'Remove from this playlist', icon: ICON.trash, run: () => removeFromPlaylist(fromPl, id) });
  items.push({ sep: 1 }, { label: 'Delete from library…', icon: ICON.trash, danger: true, run: () => deleteTrack(t) });
  openMenu(x, y, items);
}
/* Looks a song's lyrics up again, replacing the saved copy (for wrong or missing lyrics). */
async function refreshLyrics(t) {
  let res;
  try { res = await api(`/api/tracks/${enc(t.id)}/lyrics?refresh=1`); }
  catch (e) { toast(e.message, { retry: () => refreshLyrics(t) }); return; }
  lyricCache.set(t.id, res);
  if (P.cur?.id === t.id) loadLyrics(t); // showing this song: redraw from the new copy
  toast({ found: 'Lyrics updated', none: 'No lyrics found for this song', instrumental: 'Marked as instrumental', disabled: 'Lyrics are turned off in Settings', error: "Couldn't reach the lyrics service" }[res.status] || 'Lyrics updated',
    res.status === 'error' ? { retry: () => refreshLyrics(t) } : {});
}
async function copyText(text, done = 'Copied') {
  try { await navigator.clipboard.writeText(text); }
  catch { // older WebView or no permission: the textarea fallback
    const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.append(ta); ta.select(); const ok = document.execCommand('copy'); ta.remove();
    if (!ok) { toast("Couldn't copy"); return; }
  }
  toast(done, { icon: ICON.check });
}
function playlistPicker(ids, x, y) {
  const items = [{ head: 'Add to playlist' }, { label: 'New playlist', icon: ICON.plus, run: async () => { const pl = await newPlaylist(); if (pl) await addToPlaylist(pl.id, ids); } }];
  for (const pl of S.playlists) {
    const all = ids.every(id => (pl.track_ids || []).includes(id));
    items.push({ label: pl.name + (all ? ' (added)' : ''), icon: all ? ICON.check : '', run: () => addToPlaylist(pl.id, ids) });
  }
  openMenu(x, y, items);
}
function pickPlaylistCover(pid) {
  const input = document.createElement('input');
  input.type = 'file'; input.accept = 'image/*';
  input.onchange = async () => {
    const f = input.files?.[0]; if (!f) return;
    try { await editCover(pid, await createImageBitmap(f), { isNew: true }); }
    catch { toast("Couldn't use that picture"); }
  };
  input.click();
}
/* Reposition or resize the cover a playlist already has (from the original upload when there is one). */
async function adjustPlaylistCover(pid) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl?.cover) return;
  try {
    const res = await fetch(pl.cover_original || pl.cover); if (!res.ok) throw new Error(res.statusText);
    await editCover(pid, await createImageBitmap(await res.blob()), { isNew: !pl.cover_original, saved: pl.cover_original ? lsGet('vinyl.coverCrop', {})[pid] : null });
  } catch { toast("Couldn't open that cover"); }
}

/* Where the picture sits in the square: z is its size relative to just filling it (1), ox/oy move its centre
   (in square widths). The same numbers draw the on-screen preview and the saved 600 px cover. */
function drawCover(ctx, size, img, { z, ox, oy }) {
  const scale = size / Math.min(img.width, img.height) * z, w = img.width * scale, h = img.height * scale;
  ctx.fillStyle = '#1b1b1e'; ctx.fillRect(0, 0, size, size);
  if (w < size - 0.5 || h < size - 0.5) { // shrunk below the square: a soft copy of the picture fills the gaps
    const bg = size / Math.min(img.width, img.height) * 1.2;
    ctx.save(); ctx.filter = `blur(${Math.round(size * 0.05)}px) brightness(.6)`;
    ctx.drawImage(img, (size - img.width * bg) / 2, (size - img.height * bg) / 2, img.width * bg, img.height * bg);
    ctx.restore();
  }
  ctx.drawImage(img, (size - w) / 2 + ox * size, (size - h) / 2 + oy * size, w, h);
}
function editCover(pid, img, { isNew, saved = null }) {
  return new Promise(res => {
    const w = $('#modal');
    const fit = Math.min(img.width, img.height) / Math.max(img.width, img.height), MIN = Math.min(fit, 0.5), MAX = 5;
    let v = { z: 1, ox: 0, oy: 0, ...(saved || {}) };
    w.innerHTML = `<div class="modal crop" role="dialog" aria-modal="true" aria-label="Adjust cover"><h3>Adjust cover</h3>
      <p>Drag to move. Use the slider or the mouse wheel to resize.</p>
      <canvas width="640" height="640" tabindex="0" aria-label="Cover preview: arrow keys move, plus and minus resize"></canvas>
      <div class="crop-zoom"><span aria-hidden="true">−</span><input type="range" min="0" max="1000" aria-label="Size"><span aria-hidden="true">+</span></div>
      <div class="crop-quick"><button class="chip" type="button" data-z="fill">Fill the square</button><button class="chip" type="button" data-z="fit">Show the whole picture</button></div>
      <div class="btns"><button class="chip" type="button" data-c="">Cancel</button><button class="pill-btn" type="button" data-c="yes">Save cover</button></div></div>`;
    w.hidden = false;
    const canvas = $('canvas', w), ctx = canvas.getContext('2d'), slider = $('input[type=range]', w);
    const draw = () => {
      v.z = Math.max(MIN, Math.min(MAX, v.z));
      // the picture can't be dragged further than its own edge (or, when smaller than the square, outside it)
      const scale = v.z / Math.min(img.width, img.height), lx = Math.abs(img.width * scale - 1) / 2, ly = Math.abs(img.height * scale - 1) / 2;
      v.ox = Math.max(-lx, Math.min(lx, v.ox)); v.oy = Math.max(-ly, Math.min(ly, v.oy));
      drawCover(ctx, canvas.width, img, v);
      slider.value = Math.round(Math.log(v.z / MIN) / Math.log(MAX / MIN) * 1000);
      slider.style.setProperty('--p', slider.value / 10 + '%');
    };
    const zoomTo = (z, px = 0, py = 0) => { // px/py: the point to keep still, from the centre, in square widths
      const next = Math.max(MIN, Math.min(MAX, z)), k = next / v.z;
      v = { z: next, ox: px - (px - v.ox) * k, oy: py - (py - v.oy) * k }; draw();
    };
    slider.oninput = () => zoomTo(MIN * (MAX / MIN) ** (slider.value / 1000));
    canvas.onwheel = e => {
      e.preventDefault();
      const r = canvas.getBoundingClientRect();
      zoomTo(v.z * Math.exp(-e.deltaY * 0.0015), (e.clientX - r.left) / r.width - 0.5, (e.clientY - r.top) / r.height - 0.5);
    };
    let from = null;
    canvas.onpointerdown = e => { from = { x: e.clientX, y: e.clientY }; canvas.setPointerCapture(e.pointerId); canvas.classList.add('drag'); };
    canvas.onpointermove = e => {
      if (!from) return;
      const size = canvas.getBoundingClientRect().width;
      v.ox += (e.clientX - from.x) / size; v.oy += (e.clientY - from.y) / size; from = { x: e.clientX, y: e.clientY }; draw();
    };
    canvas.onpointerup = canvas.onpointercancel = () => { from = null; canvas.classList.remove('drag'); };
    canvas.onkeydown = e => {
      const step = e.shiftKey ? 0.1 : 0.02;
      if (e.key === 'ArrowLeft') v.ox -= step; else if (e.key === 'ArrowRight') v.ox += step;
      else if (e.key === 'ArrowUp') v.oy -= step; else if (e.key === 'ArrowDown') v.oy += step;
      else if (e.key === '+' || e.key === '=') v.z *= 1.08; else if (e.key === '-') v.z /= 1.08; else return;
      e.preventDefault(); e.stopPropagation(); draw(); // not the player's seek shortcuts
    };
    $$('[data-z]', w).forEach(b => { b.onclick = () => { v = { z: b.dataset.z === 'fit' ? fit : 1, ox: 0, oy: 0 }; draw(); }; });
    const done = () => { w.hidden = true; w.innerHTML = ''; modal.close = null; res(); };
    modal.close = done;
    $('[data-c=""]', w).onclick = done;
    $('[data-c="yes"]', w).onclick = async e => {
      e.target.disabled = true;
      await saveCover(pid, img, v, isNew);
      done();
    };
    w.onmousedown = null; // a drag that ends outside the box must not throw the work away
    draw(); canvas.focus();
  });
}
async function saveCover(pid, img, v, isNew) {
  const jpeg = (width, height, paint, quality) => {
    const c = document.createElement('canvas'); c.width = width; c.height = height;
    paint(c.getContext('2d'));
    return new Promise(res => c.toBlob(res, 'image/jpeg', quality));
  };
  const send = async (path, blob) => {
    const r = await fetch(`/api/playlists/${pid}/${path}`, { method: 'POST', body: blob, headers: { 'Content-Type': 'image/jpeg' } });
    if (!r.ok) throw new Error(r.statusText);
  };
  try {
    if (isNew) { // keep the whole picture (no larger than 1600 px) for later adjustments
      const k = Math.min(1, 1600 / Math.max(img.width, img.height)), ow = Math.round(img.width * k), oh = Math.round(img.height * k);
      await send('cover/original', await jpeg(ow, oh, x => { x.fillStyle = '#1b1b1e'; x.fillRect(0, 0, ow, oh); x.drawImage(img, 0, 0, ow, oh); }, 0.9));
    }
    await send('cover', await jpeg(600, 600, x => drawCover(x, 600, img, v), 0.88));
    const all = lsGet('vinyl.coverCrop', {}); all[pid] = v; lsSet('vinyl.coverCrop', all);
    await refreshPlaylists(); renderRoute(true); toast('Cover updated');
  } catch { toast("Couldn't save the cover", { retry: () => saveCover(pid, img, v, isNew) }); }
}
async function removePlaylistCover(pid) {
  try { await api(`/api/playlists/${pid}/cover`, { method: 'DELETE' }); } catch { toast("Couldn't remove the cover"); return; }
  await refreshPlaylists(); renderRoute(true);
}
/* Play / Play next / Add to queue for an album, mix, artist, playlist or Liked Songs. */
function sourceMenu(key, x, y) {
  const ids = sourceIds(key); if (!ids.length) { toast('Nothing in there yet'); return; }
  openMenu(x, y, [
    { label: 'Play', icon: ICON.play, run: () => playSource(key) },
    { label: 'Play next', icon: ICON.play, run: () => queueNext(ids) },
    { label: 'Add to queue', icon: ICON.queue, run: () => queueEnd(ids) },
  ]);
}

async function togglePin(pid) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) return;
  try { await api(`/api/playlists/${pid}`, { method: 'PATCH', body: { pinned: !pl.pinned } }); }
  catch (e) { toast(e.message); return; }
  await refreshPlaylists(); if (route.name === 'playlists') renderRoute(true);
  toast(pl.pinned ? 'Unpinned' : 'Pinned to the top');
}
function playlistMenu(pid, x, y) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) return;
  openMenu(x, y, [
    { label: 'Play', icon: ICON.play, run: () => playSource('playlist:' + pid) },
    { label: 'Play next', icon: ICON.play, run: () => queueNext(sourceIds('playlist:' + pid)) },
    { label: 'Add to queue', icon: ICON.queue, run: () => queueEnd(sourceIds('playlist:' + pid)) },
    { sep: 1 },
    { label: pl.pinned ? 'Unpin' : 'Pin to top', icon: ICON.pin, run: () => togglePin(pid) },
    { label: 'Change cover…', icon: ICON.image, run: () => pickPlaylistCover(pid) },
    ...(pl.cover ? [{ label: 'Adjust cover…', icon: ICON.image, run: () => adjustPlaylistCover(pid) }] : []),
    ...(pl.cover ? [{ label: 'Remove cover', icon: ICON.trash, run: () => removePlaylistCover(pid) }] : []),
    { label: 'Rename', icon: ICON.edit, run: () => renamePlaylist(pid) },
    { label: pl.description ? 'Edit description' : 'Add description', icon: ICON.list, run: () => describePlaylist(pid) },
    { label: 'Delete playlist', icon: ICON.trash, danger: true, run: () => deletePlaylist(pid) },
  ]);
}

function modal({ title, text = '', input = null, multiline = false, maxlength = 120, ok = 'OK', cancel = 'Cancel', danger = false }) {
  return new Promise(res => {
    const w = $('#modal');
    w.innerHTML = `<form class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h3>${esc(title)}</h3>${text ? `<p>${esc(text)}</p>` : ''}${input === null ? '' : multiline ? `<textarea class="field" name="v" rows="4" maxlength="${maxlength}" aria-label="${esc(title)}">${esc(input)}</textarea>` : `<input class="field" name="v" value="${esc(input)}" maxlength="${maxlength}" autocomplete="off" aria-label="${esc(title)}">`}<div class="btns"><button type="button" class="chip" data-x="cancel">${esc(cancel)}</button><button class="pill-btn ${danger ? 'danger' : ''}">${esc(ok)}</button></div></form>`;
    w.hidden = false;
    const f = $('form', w), inp = $('input,textarea', w);
    (inp || $('.pill-btn', w)).focus(); inp?.select();
    // Enter saves a multi-line box too; Shift+Enter starts a new line
    if (multiline && inp) inp.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); f.requestSubmit(); } };
    const done = v => { w.hidden = true; w.innerHTML = ''; modal.close = null; res(v); };
    modal.close = () => done(null);
    f.onsubmit = e => { e.preventDefault(); done(inp ? inp.value.trim() : true); };
    $('[data-x]', w).onclick = () => done(null);
    w.onmousedown = e => { if (e.target === w) done(null); };
  });
}
function closeModal() { modal.close?.(); }

/* Importing a playlist link: keep it as a playlist, or just add its songs to the library. */
function askPlaylistChoice() {
  return new Promise(res => {
    const w = $('#modal');
    w.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-label="Import playlist"><h3>Import this playlist?</h3><p>Save it as a playlist in Vinyl, or only add its songs to your library.</p>
      <div class="btns stack"><button class="pill-btn" data-c="playlist">Save as a playlist</button><button class="pill-btn ghost" data-c="songs">Just add the songs</button><button class="chip" data-c="">Cancel</button></div></div>`;
    w.hidden = false;
    const done = v => { w.hidden = true; w.innerHTML = ''; modal.close = null; res(v); };
    modal.close = () => done(null);
    $$('[data-c]', w).forEach(b => { b.onclick = () => done(b.dataset.c || null); });
    w.onmousedown = e => { if (e.target === w) done(null); };
    $('[data-c="playlist"]', w).focus();
  });
}

/* One playlist per artist: pick which artists (2+ songs, no playlist of that name yet) to turn into playlists. */
function artistGroups() {
  const have = new Set(S.playlists.map(p => p.name.trim().toLowerCase()));
  const by = new Map();
  for (const t of S.tracks) {
    const name = primaryArtist(t.artist);
    if (/^(unknown|various)/i.test(name)) continue;
    const g = by.get(name.toLowerCase()) || { name, ids: [] };
    g.ids.push(t.id); by.set(name.toLowerCase(), g);
  }
  return [...by.values()].filter(g => g.ids.length >= 2 && !have.has(g.name.toLowerCase())).sort((a, b) => b.ids.length - a.ids.length || a.name.localeCompare(b.name));
}
function askArtistPlaylists(groups) {
  return new Promise(res => {
    const w = $('#modal');
    w.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-label="Playlists from artists"><h3>Playlists from artists</h3><p>Make a playlist for each artist you pick. Artists with a playlist already, or fewer than two songs, aren't listed.</p>
      <div class="pick-list">${groups.map((g, i) => `<label class="pick"><input type="checkbox" value="${i}" checked><span class="pk-name">${esc(g.name)}</span><span class="pk-n">${plural(g.ids.length, 'song')}</span></label>`).join('')}</div>
      <div class="btns"><button class="chip" data-c="">Cancel</button><button class="pill-btn" data-ok></button></div></div>`;
    w.hidden = false;
    const okBtn = $('[data-ok]', w), boxes = $$('input[type=checkbox]', w);
    const picked = () => boxes.filter(b => b.checked).map(b => groups[+b.value]);
    const sync = () => { const n = picked().length; okBtn.textContent = n ? `Create ${plural(n, 'playlist')}` : 'Create'; okBtn.disabled = !n; };
    boxes.forEach(b => { b.onchange = sync; }); sync();
    const done = v => { w.hidden = true; w.innerHTML = ''; modal.close = null; res(v); };
    modal.close = () => done(null);
    okBtn.onclick = () => done(picked());
    $('[data-c]', w).onclick = () => done(null);
    w.onmousedown = e => { if (e.target === w) done(null); };
    okBtn.focus();
  });
}
async function playlistsFromArtists() {
  const groups = artistGroups();
  if (!groups.length) { toast('No artists with two or more songs are left without a playlist'); return; }
  const chosen = await askArtistPlaylists(groups);
  if (!chosen?.length) return;
  let made = 0;
  try {
    for (const g of chosen) {
      const pl = await api('/api/playlists', { method: 'POST', body: { name: g.name } });
      await api(`/api/playlists/${pl.id}/tracks`, { method: 'POST', body: { track_ids: g.ids } });
      made++;
    }
  } catch (e) { toast(e.message); }
  await refreshPlaylists();
  if (route.name === 'playlists') renderRoute(true);
  if (made) toast(`Created ${plural(made, 'playlist')}`);
}

async function newPlaylist() {
  const name = await modal({ title: 'Create playlist', input: `My Playlist #${S.playlists.length + 1}`, ok: 'Create' });
  if (!name) return null;
  const pl = await api('/api/playlists', { method: 'POST', body: { name } });
  await refreshPlaylists(); toast(`Created ${name}`);
  return pl;
}
async function renamePlaylist(pid) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) return;
  const name = await modal({ title: 'Rename playlist', input: pl.name, ok: 'Save' });
  if (!name) return;
  await api(`/api/playlists/${pid}`, { method: 'PATCH', body: { name } });
  await refreshPlaylists(); renderRoute(true);
}
async function describePlaylist(pid) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) return;
  const text = await modal({ title: pl.description ? 'Edit description' : 'Add a description', input: pl.description || '', multiline: true, maxlength: 500, ok: 'Save' });
  if (text === null || text === (pl.description || '')) return; // cancelled, or nothing changed (emptying it is a change)
  try { await api(`/api/playlists/${pid}`, { method: 'PATCH', body: { description: text } }); }
  catch (e) { toast(e.message); return; }
  await refreshPlaylists(); renderRoute(true);
}
async function deletePlaylist(pid) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) return;
  if (!await modal({ title: 'Delete playlist?', text: `"${pl.name}" will be removed. Your songs stay in the library.`, ok: 'Delete', danger: true })) return;
  await api(`/api/playlists/${pid}`, { method: 'DELETE' });
  await refreshPlaylists(); if (route.name === 'playlist') go('#/home'); toast('Playlist deleted');
}
async function addToPlaylist(pid, ids) {
  // A playlist holds each song once: say which ones were already there instead of a misleading "Added".
  const pl = S.playlists.find(p => p.id === pid), name = pl?.name || 'the playlist';
  const have = new Set(pl?.track_ids || []), fresh = ids.filter(id => !have.has(id)), dupes = ids.length - fresh.length;
  if (!fresh.length) { toast(ids.length === 1 ? `Already in ${name}` : `All ${ids.length} songs are already in ${name}`); return; }
  try { await api(`/api/playlists/${pid}/tracks`, { method: 'POST', body: { track_ids: fresh } }); }
  catch (e) { toast(e.message, { retry: () => addToPlaylist(pid, ids) }); return; }
  await refreshPlaylists();
  toast(dupes ? `Added ${plural(fresh.length, 'song')} to ${name} · ${dupes} already there` : `Added to ${name}`);
  if (route.name === 'playlist' && route.arg === pid) renderRoute(true);
}
/* Takes songs out of a playlist, with an Undo that puts each one back where it was.
   Positions are judged against the fullest order seen: after removing two neighbours one at a time, the second Undo
   still has to know the first song sits before it. The order is replaced once the playlist changes any other way
   (songs added or dragged around), which shows as the current list no longer fitting inside it. */
const fullOrder = new Map(); // playlist id -> order to put songs back into
const fitsIn = (list, full) => { let i = 0; for (const id of full) if (id === list[i]) i++; return i === list.length; };
async function takeOutOfPlaylist(pid, ids) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) return;
  const current = [...(pl.track_ids || [])], name = pl.name;
  let before = fullOrder.get(pid);
  if (!before || !fitsIn(current, before)) before = current;
  fullOrder.set(pid, before);
  try { await api(`/api/playlists/${pid}/tracks/batch-remove`, { method: 'POST', body: { track_ids: ids } }); }
  catch (e) { toast(e.message, { retry: () => takeOutOfPlaylist(pid, ids) }); return; }
  await refreshPlaylists(); renderRoute(true);
  const what = ids.length === 1 ? `“${trackOf(ids[0])?.title || 'song'}”` : plural(ids.length, 'song');
  toast(`Removed ${what} from ${name}`, { undo: () => putBackInPlaylist(pid, ids, before) });
}
async function putBackInPlaylist(pid, ids, before) {
  const pl = S.playlists.find(p => p.id === pid); if (!pl) { toast('That playlist no longer exists'); return; }
  const now = [...(pl.track_ids || [])];
  const back = before.filter(id => ids.includes(id) && !now.includes(id) && trackOf(id)); // not re-added meanwhile, file still there
  if (!back.length) return;
  const order = [...now];
  for (const id of back) { // after the nearest song that was before it and is still in the playlist
    let at = 0;
    for (let i = before.indexOf(id) - 1; i >= 0; i--) { const j = order.indexOf(before[i]); if (j >= 0) { at = j + 1; break; } }
    order.splice(at, 0, id);
  }
  try {
    await api(`/api/playlists/${pid}/tracks`, { method: 'POST', body: { track_ids: back } });
    await api(`/api/playlists/${pid}/order`, { method: 'PUT', body: { track_ids: order } });
  } catch (e) { await refreshPlaylists(); toast(e.message, { retry: () => putBackInPlaylist(pid, ids, before) }); return; }
  await refreshPlaylists(); renderRoute(true);
  toast(back.length === 1 ? 'Song put back' : `${back.length} songs put back`);
}
const removeFromPlaylist = (pid, id) => takeOutOfPlaylist(pid, [id]);
async function deleteTrack(t) {
  if (!await modal({ title: 'Delete from library?', text: `"${t.title}" will be deleted from disk. This cannot be undone.`, ok: 'Delete', danger: true })) return;
  const held = releaseAudio(new Set([t.id]));
  try { await api(`/api/tracks/${enc(t.id)}`, { method: 'DELETE' }); }
  catch (e) { toast(e.message); }
  await afterTracksGone([t.id], held);
  renderLibrary(); renderRoute(true);
  if (!S.by.has(t.id)) toast('Deleted');
}

/* ------------------------------------------------------------------ router */

let route = { name: 'home', arg: '' };
const ROUTES = ['home', 'albums', 'album', 'settings', 'playlists', 'search', 'library', 'liked', 'playlist', 'artist', 'mix', 'add', 'queue', 'discover', 'genre', 'dz', 'duplicates'];
function parseHash() {
  const [, name = 'home', ...rest] = (location.hash || '#/home').split('/');
  const arg = decodeURIComponent(rest.join('/'));
  return ROUTES.includes(name) ? { name, arg } : { name: 'home', arg: '' };
}
function go(h) {
  if (S.np) { S.np = false; applyNPState(); } // leaving Now Playing, even for the page that is already underneath
  if (location.hash === h) renderRoute(true); else location.hash = h;
}
window.addEventListener('hashchange', () => renderRoute(false));

function renderRoute(keepScroll) {
  route = parseHash();
  S.lists = {};
  const view = $('#view'); stopGlide(view); // a wheel glide still running would carry the new page to where the old one was heading
  const top = keepScroll ? view.scrollTop : 0;
  if (route.name !== 'search') { S.q = ''; $('#q').value = ''; }
  $$('.tab').forEach(a => a.classList.toggle('on', a.dataset.nav === route.name || (route.name === 'genre' || route.name === 'dz') && a.dataset.nav === 'discover'));
  shelfN = 0;
  if (!keepScroll && S.np) { S.np = false; applyNPState(); }
  switch (route.name) {
    case 'home': renderHome(); break;
    case 'search': renderSearch(); break;
    case 'library': renderLibrary_(); break;
    case 'liked': renderLiked(); break;
    case 'playlist': renderPlaylist(route.arg); break;
    case 'artist': renderArtist(route.arg); break;
    case 'mix': renderMix(route.arg); break;
    case 'add': renderAdd(); break;
    case 'queue': renderQueue(); break;
    case 'playlists': renderPlaylists(); break;
    case 'settings': renderSettings(); break;
    case 'duplicates': renderDuplicates(); break;
    case 'albums': renderAlbums(); break;
    case 'album': renderAlbum(route.arg); break;
    case 'discover': renderDiscover(); break;
    case 'genre': renderGenre(route.arg); break;
    case 'dz': renderDz(route.arg); break;
  }
  stopGlide(view); view.scrollTop = top;
  $('#b-queue').classList.toggle('on', route.name === 'queue');
  renderLibrary(); markNow(); onScroll(); updateSelBar();
  document.title = 'Vinyl';
}
function onScroll() { }
$('#view').addEventListener('scroll', onScroll);
$('#q').addEventListener('input', e => {
  S.q = e.target.value;
  if (route.name !== 'search') { location.hash = '#/search'; return; }
  clearTimeout(onSearchInput.t); onSearchInput.t = setTimeout(renderSearch, 120);
});
const onSearchInput = {};
$('#q').addEventListener('focus', () => { if (route.name !== 'search') location.hash = '#/search'; });

/* -------------------------------------------------------------- interaction */

/* ---- "Find in playlist": hides the rows that don't match; the rows stay in the page, so playing and selecting still work ---- */
document.addEventListener('input', e => {
  const box = e.target.closest?.('.pl-find'); if (!box) return;
  const words = searchWords(box.value), rows = $$('#view .tl > .row[data-id]'), tl = $('#view .tl');
  let shown = 0;
  rows.forEach(r => {
    const hide = words.length > 0 && !matchesAll(trackSearchText(trackOf(r.dataset.id) || {}), words);
    r.hidden = hide; if (hide) r.classList.remove('sel'); else shown++;
  });
  if (tl) { // dragging to reorder would use positions among the visible rows, so it is off while a filter is on
    if (words.length && tl.dataset.sort) { tl.dataset.sortOff = tl.dataset.sort; delete tl.dataset.sort; }
    else if (!words.length && tl.dataset.sortOff) { tl.dataset.sort = tl.dataset.sortOff; delete tl.dataset.sortOff; }
  }
  let note = $('#view .pl-find-note');
  if (!note && tl) { note = document.createElement('div'); note.className = 'pl-find-note note'; tl.after(note); }
  if (note) note.textContent = words.length ? (shown ? `${shown} of ${rows.length} songs` : 'No songs in this playlist match.') : '';
  updateSelBar();
});
document.addEventListener('keydown', e => { if (e.key === 'Escape' && e.target.matches?.('.pl-find') && e.target.value) { e.target.value = ''; e.target.dispatchEvent(new Event('input', { bubbles: true })); e.stopPropagation(); } });

/* ---- acting on a selection: Ctrl/Shift click (or Ctrl+A) picks songs, a bar offers what to do with them ---- */
document.body.insertAdjacentHTML('beforeend', '<div class="selbar" id="selbar" role="toolbar" aria-label="Selected songs" hidden></div>');
const selIds = () => [...new Set($$('#view .row.sel:not([hidden])').map(r => r.dataset.id).filter(id => id && !id.startsWith('pv:') && trackOf(id)))];
function clearSel() { $$('.row.sel').forEach(r => r.classList.remove('sel')); updateSelBar(); }
function updateSelBar() {
  const bar = $('#selbar'), ids = selIds();
  const show = ids.length > 1; // one song has its own ••• menu
  bar.hidden = !show; document.body.classList.toggle('has-sel', show);
  if (!show) { bar.innerHTML = ''; return; }
  const inPl = route.name === 'playlist' && route.arg;
  bar.innerHTML = `<b>${ids.length} selected</b>
    <button data-act="sel-play">Play</button><button data-act="sel-queue">Add to queue</button><button data-act="sel-like">Like</button>
    <button data-act="sel-add">Add to playlist</button>${inPl ? '<button data-act="sel-move">Move to…</button><button data-act="sel-remove">Remove from playlist</button>' : ''}
    <button class="danger" data-act="sel-delete">Delete</button>
    <button class="x" data-act="sel-clear" aria-label="Clear selection" title="Clear selection (Esc)">${ICON.x}</button>`;
}
/* Lets go of the playing song before its file is deleted. Returns where it was. */
function releaseAudio(ids) {
  if (!P.cur || !ids.has(P.cur.id)) return null;
  const held = { at: audio.currentTime, playing: !audio.paused };
  audio.pause(); audio.removeAttribute('src'); audio.load();
  return held;
}
/* After deleting: reload, then drop whatever is really gone from what's playing and queued. */
async function afterTracksGone(ids, held) {
  await loadAll();
  const gone = new Set(ids.filter(id => !S.by.has(id)));
  const wasCur = P.cur && gone.has(P.cur.id);
  // the songs before this place may be going too, so count what survives ahead of it
  const kept = x => !gone.has(x);
  if (P.pos >= 0) P.pos = P.order.slice(0, P.pos).filter(kept).length - (kept(P.order[P.pos]) ? 0 : 1);
  P.ctx = P.ctx.filter(kept); P.order = P.order.filter(kept); P.userQ = P.userQ.filter(kept);
  S.cache = {}; dups = null;
  if (wasCur) {
    P.cur = null;
    if (held?.playing && (P.order.length || P.userQ.length)) next(false);
    else { renderBarTrack(); renderNP(); }
  } else if (held && P.cur) loadTrack(P.cur.id, held.playing, held.at); // it couldn't be deleted
}
async function deleteMany(ids) {
  if (!await modal({ title: `Delete ${plural(ids.length, 'song')} from your library?`, text: `${ids.length === 2 ? 'Both songs' : `All ${ids.length} songs`} will be deleted from disk, and removed from every playlist. This cannot be undone.`, ok: 'Delete', danger: true })) return;
  const held = releaseAudio(new Set(ids));
  let r;
  try { r = await api('/api/tracks/batch-delete', { method: 'POST', body: { track_ids: ids } }); }
  catch (e) { toast(e.message); }
  await afterTracksGone(ids, held);
  renderLibrary(); renderRoute(true);
  if (!r) return;
  const left = ids.filter(id => S.by.has(id)).length;
  toast(left ? `Couldn't delete ${plural(left, 'song')}. Another program may be using ${left === 1 ? 'it' : 'them'}.` : `Deleted ${plural(r.deleted ?? ids.length, 'song')}`);
}
const removeManyFromPlaylist = (pid, ids) => takeOutOfPlaylist(pid, ids);
async function moveToPlaylist(ids, from, to) {
  const target = S.playlists.find(p => p.id === to);
  try {
    await api(`/api/playlists/${to}/tracks`, { method: 'POST', body: { track_ids: ids } }); // songs already there are kept once
    await api(`/api/playlists/${from}/tracks/batch-remove`, { method: 'POST', body: { track_ids: ids } });
  } catch (e) { toast(e.message); await refreshPlaylists(); renderRoute(true); return; }
  await refreshPlaylists(); renderRoute(true);
  toast(`Moved ${plural(ids.length, 'song')} to ${target?.name || 'the playlist'}`);
}
function movePicker(ids, from, x, y) {
  const others = S.playlists.filter(p => p.id !== from);
  const items = [{ head: 'Move to playlist' }, { label: 'New playlist', icon: ICON.plus, run: async () => { const pl = await newPlaylist(); if (pl) await moveToPlaylist(ids, from, pl.id); } }];
  for (const pl of others) items.push({ label: pl.name, run: () => moveToPlaylist(ids, from, pl.id) });
  openMenu(x, y, items);
}
function selAction(act, el) {
  const ids = selIds(); if (!ids.length) return;
  const r = el.getBoundingClientRect(), x = r.left, y = r.top - 8;
  const above = () => { const m = $('#menu'); if (!m.hidden) m.style.top = Math.max(8, y - m.offsetHeight) + 'px'; }; // open upward, over the bar
  switch (act) {
    case 'sel-play': setContext(ids, 0, { label: 'Selected songs' }); break;
    case 'sel-queue': queueEnd(ids); break;
    case 'sel-like': likeMany(ids); break;
    case 'sel-add': playlistPicker(ids, x, y); above(); return; // the selection stays until a playlist is picked
    case 'sel-move': movePicker(ids, route.arg, x, y); above(); return;
    case 'sel-remove': removeManyFromPlaylist(route.arg, ids); break;
    case 'sel-delete': deleteMany(ids); return;
    case 'sel-clear': break;
  }
  clearSel();
}
document.addEventListener('keydown', e => {
  if (e.target.matches?.('input,textarea,select') || !$('#modal').hidden) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
    const rows = $$('#view .row[data-id]:not([hidden])'); if (!rows.length) return;
    e.preventDefault(); rows.forEach(r => r.classList.add('sel')); updateSelBar();
  } else if (e.key === 'Escape' && $$('.row.sel').length) clearSel();
});

document.addEventListener('click', async e => {
  const t = e.target;
  if (t.closest('a[href^="#/"]')) { // plain links just navigate...
    // ...but if the page under Now Playing is already that page (Songs while on Songs), the hash
    // doesn't change and nothing would close the stage, so close it here.
    if (S.np) { S.np = false; applyNPState(); }
    return;
  }
  const nav = t.closest('[data-nav]'); if (nav && nav.tagName === 'BUTTON') { go(nav.dataset.nav); return; }
  const actEl = t.closest('[data-act]');
  if (actEl) {
    const a = actEl.dataset.act, d = actEl.dataset;
    e.stopPropagation();
    const r = actEl.getBoundingClientRect();
    switch (a) {
      case 'like': toggleLike(d.id); return;
      case 'more': trackMenu(d.id, r.left, r.bottom + 4, d.from); return;
      case 'play-one': {
        const tr = trackOf(d.id); if (!tr) return;
        playFrom(d.id);
        return;
      }
      case 'play-card': playSource(d.play); return;
      case 'shuffle-card': playSource(d.play, { shuffle: true }); return;
      case 'play-ids': playSource(d.key); return;
      case 'install-aisync': { actEl.disabled = true; try { await api('/api/aisync/install', { method: 'POST' }); } catch (e) { toast(e.message); actEl.disabled = false; return; } refreshAiSync(); return; }
      case 'install-deps': { try { await api('/api/deps/install', { method: 'POST' }); } catch (e) { toast(e.message); return; } S.depsWas = true; refreshDeps(); return; }
      case 'check-update': { const i = await checkForUpdate({ manual: true }); const el = $('#upd-ver'); if (el && i) el.textContent = `Vinyl ${i.current}${i.available ? ` · ${i.latest} is available` : ' · up to date'}`; return; }
      case 'open-folder': api('/api/open-folder', { method: 'POST', body: { which: d.which } }).catch(err => toast(err.message)); return;
      case 'find-dups': go('#/duplicates'); return;
      case 'merge-dups': mergeDuplicates(); return;
      case 'refresh-json': { actEl.disabled = true; try { const r = await api('/api/data/refresh', { method: 'POST' }); toast(`Refreshed ${r.files} files`); } catch (e) { toast(e.message); } actEl.disabled = false; return; }
      case 'reset-recs': wipe('recs'); return;
      case 'delete-playlists': wipe('playlists'); return;
      case 'delete-all': wipe('all'); return;
      case 'play-pv': playPv(d.key, actEl); return;
      case 'lyr-jump': jumpToLyric(); return;
      case 'lyr-offset': {
        const next = actEl.dataset.val === '0' ? 0 : Math.max(-1000, Math.min(1000, (+lsGet('vinyl.lyricOffset', 0) || 0) + +actEl.dataset.val));
        lsSet('vinyl.lyricOffset', next);
        const o = $('#lyr-offset-val'); if (o) o.textContent = (next > 0 ? '+' : '') + next + ' ms';
        highlightLyric(); return;
      }
      case 'ai-quality': {
        const level = aiLevels.find(l => l.id === actEl.dataset.val); if (!level || actEl.classList.contains('on')) return;
        if (!level.downloaded && !await modal({ title: `Use ${level.label} quality?`, text: `Vinyl downloads the AI models first (${level.download}), then switches. It runs in the background and you can keep listening. Songs already timed keep their timing until you re-time them.`, ok: 'Download' })) return;
        try { await api('/api/aisync/quality', { method: 'POST', body: { level: level.id } }); } catch (e) { toast(e.message); }
        refreshAiSync(); return;
      }
      case 'ai-retime': {
        if (!await modal({ title: 'Re-time your songs?', text: 'Vinyl times the songs the AI synced at a lower quality again, in the background, one at a time. It can take a while for a big library, and you can keep listening.', ok: 'Re-time' })) return;
        try { const r = await api('/api/aisync/retime', { method: 'POST' }); toast(`Timing ${plural(r.queued, 'song')} again…`); } catch (e) { toast(e.message); }
        refreshAiSync(); return;
      }
      case 'add-word-timing': {
        if (!await modal({ title: 'Add word timing?', text: 'Vinyl times each song you synced earlier once more, in the background, so every word can light up as it is sung. It can take a while for a big library, and you can keep listening.', ok: 'Add' })) return;
        try { const r = await api('/api/aisync/words', { method: 'POST' }); toast(`Timing ${plural(r.queued, 'song')}…`); } catch (e) { toast(e.message); }
        refreshAiSync(); return;
      }
      case 'fade-setting':
        lsSet('vinyl.' + d.prefKey, d.val);
        clearTransition(); scheduleTransitions(); pushRemote(); renderSettings(); return;
      case 'settings-group': selectSettingsGroup(d.val); return;
      case 'set-pref': lsSet('vinyl.' + d.prefKey, d.val); syncRecord(); if (route.name === 'settings') renderSettings(); return;
      case 'add-album': { const items = (S.albumMore || []).filter(i => !owned(i)); toast(`Adding ${plural(items.length, 'song')}…`); autoAddNews(items, null).then(() => { if (route.name === 'album') renderRoute(true); }); return; }
      case 'add-top': { const items = (S.view?.items || []).filter(i => !owned(i)).slice(0, 10); toast(`Adding ${items.length} songs…`); autoAddNews(items, null); return; }
      case 'pick-genre': { const id = d.id; if (S.picked.has(id)) S.picked.delete(id); else S.picked.add(id); actEl.classList.toggle('picked', S.picked.has(id)); const c = $('#pick-count'); if (c) c.textContent = `${S.picked.size} picked`; return; }
      case 'build-library': buildLibrary(); return;
      case 'add-all-new': { const m = mixes().find(x => String(x.n) === d.n); if (m) { toast(`Adding ${mixNews(m).length} songs…`); autoAddNews(mixNews(m), null); } return; }
      case 'radio': { const tr = trackOf(d.id); if (tr) startRadio(tr); return; }
      case 'artist-playlists': playlistsFromArtists(); return;
      case 'new-playlist': { const pl = await newPlaylist(); if (pl) go('#/playlist/' + pl.id); return; }
      case 'add-songs': pickSongs(d.pl || null); return;
      case 'pl-cover': pickPlaylistCover(d.id); return;
      case 'source-menu': sourceMenu(d.play, r.left, r.bottom + 4); return;
      case 'playlist-menu': playlistMenu(d.id, r.left, r.bottom + 4); return;
      case 'pl-describe': describePlaylist(d.id); return;
      case 'goto-add': go('#/add'); return;
      case 'show-columns': {
        if (!menu.hidden) { closeMenu(); return; }
        const rect = actEl.getBoundingClientRect();
        showSongColumns(rect.right - 220, rect.bottom + 6);
        return;
      }
      case 'sort': setSort(d.sort); return;
      case 'pl-sort': { const all = lsGet('vinyl.plSort', {}); if (d.sort === 'custom') delete all[d.pid]; else all[d.pid] = d.sort; lsSet('vinyl.plSort', all); followSort(sourceIds('playlist:' + d.pid)); renderRoute(true); return; }
      case 'queue-remove': queueRemove(d.sec, +d.i); return;
      case 'clear-queue': P.userQ = []; renderRoute(true); renderNP(); saveStateSoon(); return;
      case 'ai-sync': if (P.cur) aiSync(P.cur); return;
      case 'toggle-bio': actEl.classList.toggle('open'); return;
    case 'refresh-lyrics': if (P.cur) loadLyrics(P.cur, true); return;
      case 'scroll-shelf': { const g = actEl.closest('.shelf').querySelector('.grid'); g.scrollBy({ left: +d.dir * Math.max(240, g.clientWidth * 0.85), behavior: 'smooth' }); return; }
      case 'toggle-shelf': { const g = actEl.closest('.shelf').querySelector('.grid'); const open = g.classList.toggle('open'); actEl.textContent = open ? 'Show less' : 'Show all'; actEl.setAttribute('aria-expanded', open); return; }
      case 'add-to-pl': await addToPlaylist(d.pid, [d.id]); actEl.textContent = 'Added'; actEl.disabled = true; actEl.classList.add('done'); return;
      case 'sel-play': case 'sel-queue': case 'sel-like': case 'sel-add': case 'sel-move': case 'sel-remove': case 'sel-delete': case 'sel-clear': selAction(a, actEl); return;
      case 'search-all': S.searchAll = true; S.searchAllFor = S.q.trim(); renderSearch(); return;
      case 'web-more': web.more = true; drawWeb(); return;
      case 'web-yt': webYouTube(); return;
      case 'web-retry': webSearch(S.q.trim()); return;
      case 'add-yt': {
        const item = S.webItems?.[d.key]; if (!item) return;
        addWithButton(actEl, item.title, { url: item.url, mode: 'track', as_playlist: true });
        return;
      }
      case 'add-catalog': {
        const item = S.webItems?.[d.key]; if (!item) return;
        addWithButton(actEl, `${item.title} — ${item.artist}`, { mode: 'catalog', catalog: item.catalog });
        return;
      }
      case 'add-url': {
        const url = $('#add-url').value.trim(); if (!url) { toast('Paste a link first'); return; }
        const isList = d.mode === 'playlist' || /spotify\.com\/(playlist|album)\//i.test(url) || /[?&]list=|youtube\.com\/playlist/i.test(url);
        if (!isList) { $('#add-url').value = ''; startJob('Song', { url, mode: 'track', as_playlist: true }); return; }
        const choice = await askPlaylistChoice();
        if (!choice) return;
        $('#add-url').value = '';
        startJob(choice === 'playlist' ? 'Playlist' : 'Songs', { url, mode: 'playlist', as_playlist: choice === 'playlist' });
        return;
      }
    }
  }
  const ext = t.closest('a[data-url]'); if (ext) { e.preventDefault(); openUrl(ext.dataset.url); return; }
  const lyr = t.closest('.lyr p[data-t]'); if (lyr) { audio.currentTime = Math.max(0, +lyr.dataset.t - lyricOffset()); return; }
  const chip = t.closest('#lib-chips .chip'); if (chip) { S.libFilter = chip.dataset.filter; renderLibrary(); return; }
  const row = t.closest('.row');
  if (row) {
    const rows = [...row.parentElement.querySelectorAll(':scope > .row')];
    if (e.shiftKey && S.anchorRow && rows.includes(S.anchorRow)) { // a range
      const [lo, hi] = [rows.indexOf(S.anchorRow), rows.indexOf(row)].sort((x, y) => x - y);
      rows.forEach((r, i) => r.classList.toggle('sel', i >= lo && i <= hi));
    } else if (e.ctrlKey || e.metaKey) { row.classList.toggle('sel'); S.anchorRow = row; } // one more
    else { $$('.row.sel').forEach(r => r.classList.remove('sel')); row.classList.add('sel'); S.anchorRow = row; }
    updateSelBar();
    return;
  }
  const hrefEl = t.closest('[data-href]');
  if (hrefEl && hrefEl.dataset.href) { go(hrefEl.dataset.href); return; }
  const webEl = t.closest('.card[data-kind="web"]'); if (webEl) { playPv(webEl.dataset.key, webEl); return; }
  const cardEl = t.closest('.card[data-kind="track"]');
  if (cardEl) { playFrom(cardEl.dataset.key); return; }
  const lnk = t.closest('a[href^="#/"]'); if (lnk) return; // default navigation
});

function playFrom(id) {
  // Play a lone track with its neighbours on the current page as the context.
  const ctx = $$('.row', $('#view')).map(r => r.dataset.id).filter(Boolean);
  if (ctx.includes(id)) setContext(ctx, ctx.indexOf(id), { label: sourceLabelForRoute() });
  else setContext([id], 0, { shuffle: false, label: trackOf(id).title });
}
function sourceLabelForRoute() {
  return { liked: 'Liked Songs', library: 'Your songs', queue: 'Queue', search: 'Search', artist: route.arg, playlist: S.playlists.find(p => p.id === route.arg)?.name, mix: sourceLabel('mix:' + route.arg) }[route.name] || 'Your library';
}

document.addEventListener('dblclick', e => {
  const row = e.target.closest('.row'); if (!row || e.target.closest('button,a')) return;
  const qbox = row.parentElement?.dataset.sort;
  if (qbox?.startsWith('queue-')) { queueJump(qbox.slice(6), +row.dataset.i); return; }
  const ids = S.lists[row.dataset.list] || [row.dataset.id];
  setContext(ids, +row.dataset.i, { label: sourceLabelForRoute() });
});
document.addEventListener('click', e => { // the number cell's play glyph
  const p = e.target.closest('.row .num'); if (!p) return;
  const row = p.closest('.row'); const ids = S.lists[row.dataset.list] || [row.dataset.id];
  const qbox = row.parentElement?.dataset.sort;
  if (qbox?.startsWith('queue-')) { queueJump(qbox.slice(6), +row.dataset.i); return; }
  if (P.cur?.id === row.dataset.id) togglePlay(); else setContext(ids, +row.dataset.i, { label: sourceLabelForRoute() });
});
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.matches('.card,.qtile,.tr-card') && !e.target.matches('button')) { e.target.click(); return; }
  if (e.target.matches('input,textarea,select') || e.ctrlKey && !['ArrowRight', 'ArrowLeft'].includes(e.key) || e.altKey) return;
  if (e.key === ' ' && !e.target.matches('button')) { e.preventDefault(); togglePlay(); }
  else if (e.key === 'ArrowRight' && e.ctrlKey) next(false);
  else if (e.key === 'ArrowLeft' && e.ctrlKey) prev();
  else if (e.key === 'ArrowRight') audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 5);
  else if (e.key === 'ArrowLeft') audio.currentTime = Math.max(0, audio.currentTime - 5);
  else if (e.key.toLowerCase() === 'l' && P.cur) toggleLike(P.cur.id);
  else if (e.key.toLowerCase() === 's') toggleShuffle();
  else if (e.key === '/') { e.preventDefault(); $('#q').focus(); }
});
document.addEventListener('contextmenu', e => {
  if (e.target.closest('.tl.has-added .tl-head')) {
    e.preventDefault();
    showSongColumns(e.clientX, e.clientY);
    return;
  }
  const row = e.target.closest('.row'); if (row?.dataset.id) { e.preventDefault(); trackMenu(row.dataset.id, e.clientX, e.clientY, route.name === 'playlist' ? route.arg : null); return; }
  const li = e.target.closest('.lib-item[data-pl]'); if (li) { e.preventDefault(); playlistMenu(li.dataset.pl, e.clientX, e.clientY); return; }
  const cd = e.target.closest('.card[data-kind]');
  if (cd && ['album', 'mix', 'artist', 'playlist'].includes(cd.dataset.kind)) {
    e.preventDefault();
    if (cd.dataset.kind === 'playlist') playlistMenu(cd.dataset.key, e.clientX, e.clientY);
    else sourceMenu(`${cd.dataset.kind}:${cd.dataset.key}`, e.clientX, e.clientY);
  }
});
document.addEventListener('mouseover', e => { // seek bar gets the accent while dragging too
  if (e.target === $('#seek')) $('#seek').style.setProperty('--p', $('#seek').value / 10 + '%');
});

/* -------------------------------------------------------------------- boot */

/* Desktop window: the native title bar is off, so the page draws its own. window.ipc exists only
   inside the desktop app; in a browser the bar stays hidden. */
if (window.ipc) {
  document.body.classList.add('desktop');
  const send = m => window.ipc.postMessage(m);
  document.addEventListener('mousedown', e => {
    const edge = e.button === 0 && e.target.closest('.rz');
    if (edge) { send(edge.dataset.win); return; } // dragging the top edge or a top corner resizes
    if (e.button !== 0 || !e.target.closest('[data-win="drag"]')) return;
    send(e.detail === 2 ? 'max' : 'drag'); // double-click toggles maximize
  });
  $$('.wincontrols [data-win]').forEach(b => { b.onclick = () => send(b.dataset.win); });
  const syncMaxed = () => document.body.classList.toggle('maxed', outerWidth >= screen.availWidth - 2 && outerHeight >= screen.availHeight - 2);
  addEventListener('resize', syncMaxed); syncMaxed();
}

/* Keyboard media keys, also while Vinyl is in the background. The desktop app grabs them
   system-wide and the server hands the presses over; in a browser this does nothing. */
/* The desktop window shows what is playing in its title (Alt+Tab, taskbar) and has Previous / Play-Pause / Next
   buttons in the taskbar preview. The page reports the state, and the window calls __thumb for a button press. */
var shellSent = ''; // var: syncShell can run before this line during start-up
function syncShell() {
  if (!window.ipc) return; // a plain browser has no window to tell
  const t = P.cur, playing = !!t && !audio.paused, clean = x => String(x || '').replace(/[\t\r\n]+/g, ' ').trim();
  const liked = !!t && !t.isPv && isLiked(t.id);
  const msg = `np\t${playing ? 1 : 0}\t${liked ? 1 : 0}\t${P.repeat}\t${clean(t?.title)}\t${clean(t?.artist)}`;
  if (msg === shellSent) return;
  shellSent = msg; window.ipc.postMessage(msg);
}
['play', 'pause', 'ended', 'emptied'].forEach(ev => onPlaybackEvent(ev, syncShell));
const cycleRepeat = () => { P.repeat = { off: 'all', all: 'one', one: 'off' }[P.repeat]; syncControls(); saveStateSoon(); };
const mediaKey = k => {
  if (k === 'like') { if (P.cur && !P.cur.isPv) toggleLike(P.cur.id); }
  else if (k === 'repeat') cycleRepeat();
  else if (k === 'play_pause') togglePlay();
  else if (k === 'next') next(false);
  else if (k === 'prev') prev();
  else if (k === 'stop') audio.pause();
};
window.__thumb = mediaKey;
async function mediaKeyLoop() {
  let idle = 0, errors = 0;
  for (;;) {
    try {
      const r = await api('/api/media/poll');
      errors = 0;
      if (!r.enabled) { if (++idle >= 3) return; await new Promise(res => setTimeout(res, 2500)); continue; }
      idle = 0;
      for (const k of r.keys) mediaKey(k);
    } catch { if (++errors >= 10) return; await new Promise(res => setTimeout(res, 3000)); }
  }
}

const skeletonHTML = () => `<div class="skel"><div class="skel-title"></div><div class="skel-row">${'<div class="skel-card"></div>'.repeat(4)}</div><div class="skel-title small"></div><div class="skel-row">${'<div class="skel-card"></div>'.repeat(6)}</div></div>`;

(async function boot() {
  $('#b-play').innerHTML = ICON.play;
  document.body.classList.add('paused');
  if (S.recs?.items) stash(S.recs.items);
  Object.values(S.mixNews).forEach(stash);

  // 1. Paint at once from what was on screen last time (the server may take a moment to answer).
  const cached = lsGet('vinyl.data', null);
  let painted = false;
  const firstPaint = state => {
    restoreFrom(state);
    renderRoute(false);
    renderBarTrack();
    applyNPState();
    painted = true;
  };
  if (cached?.tracks) { applyData(cached); firstPaint(lsGet('vinyl.state', null)); }
  else $('#view').innerHTML = skeletonHTML();

  // 2. Ask the server for the real data and the saved player state, in parallel.
  let fresh, serverState = null;
  loadSettings(); // volume levelling and lyrics switches; redraws Settings itself if it is open
  const sigP = fetchSig();
  try { [fresh, serverState] = await Promise.all([fetchData(), api('/api/state').catch(() => null)]); }
  catch (e) { if (!painted) $('#view').innerHTML = `<div class="empty"><b>Can't reach the Vinyl server</b>${esc(e.message)}</div>`; return; }
  lsSet('vinyl.data', fresh);
  S.libSig = await sigP;
  if (!painted) { applyData(fresh); firstPaint(serverState || lsGet('vinyl.state', null)); }
  else if (dataSig(fresh) !== dataSig(cached)) { applyData(fresh); renderLibrary(); renderRoute(true); renderBarTrack(); }
  else applyData(fresh); // same on screen: just refresh the numbers (plays, durations) without redrawing

  setTimeout(mediaKeyLoop, 1500); // after the first screen is up
  controlLoop();
  setTimeout(async () => { await showWhatsNew(); checkForUpdate(); }, 2500); // What's new (once after an update), then look for a newer release // ask GitHub whether there is a newer release
  setInterval(async () => { // pick up songs and playlists changed outside the app (downloads finishing, new files)
    if (document.hidden) return;
    const sig = await fetchSig();
    if (!sig || sig === S.libSig) return; // nothing changed: no download, no redraw
    await loadAll(); renderLibrary();
    if (['home', 'library', 'albums', 'album', 'playlist', 'playlists'].includes(route.name)) renderRoute(true);
  }, 30000);
})();
