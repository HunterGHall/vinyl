'use strict';
/* The phone remote page. It shows what Vinyl is playing on the computer, sends the buttons back to it, and - if asked -
   plays the sound itself: it streams the same song from the computer and keeps in step with the computer's position. */
const $ = s => document.querySelector(s);
let audio = $('#a'), tail = new Audio();
const mixer = new FadeMixer();
let activeFade = null;
function finishFade() {
  activeFade = null;
  tail.pause();
  mixer.level(audio, 1);
}
// How far into the fade we are: what the computer said, plus the time since.
const fadeAt = f => f.elapsed + Math.max(0, posNow() - f.at);
function mixPhone() {
  if (!activeFade) return;
  const elapsed = fadeAt(activeFade);
  if (elapsed >= activeFade.seconds) { finishFade(); return; }
  mixer.fade(audio, tail, 1, 1, elapsed, activeFade.seconds, !!st?.playing);
}
const cid = (() => { let c = sessionStorage.getItem('vinyl.remote.id'); if (!c) { c = Math.random().toString(36).slice(2, 10); sessionStorage.setItem('vinyl.remote.id', c); } return c; })();
const PLAY = '<svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>', PAUSE = '<svg viewBox="0 0 24 24"><path d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>';
let st = null, got = 0, out = false, loaded = null, dragging = false, online = false, fails = 0;

const fmt = s => { s = Math.max(0, Math.floor(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const coverUrl = u => u ? u.replace(/^\/covers\//, 'cover/') : '';
const posNow = () => st ? (st.position || 0) + (st.playing ? (performance.now() - got) / 1000 : 0) : 0;

function send(cmd, extra = {}) {
  fetch('cmd', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cmd, ...extra }) }).catch(() => { });
}

let request, nextPoll;
async function poll(immediate = false) {
  clearTimeout(nextPoll);
  request?.abort();
  const controller = request = new AbortController();
  const started = performance.now();
  const version = immediate || fails ? -1 : st?.revision ?? -1;
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const r = await fetch(`state?c=${cid}&out=${out ? 1 : 0}&v=${version}`, { cache: 'no-store', signal: controller.signal });
    if (!r.ok) throw new Error(r.status);
    const data = await r.json();
    if (controller !== request) return;
    const now = performance.now();
    // Only compensate for transit, not time spent waiting for a playback change.
    got = now - Math.min(250, Math.max(0, now - started - (data.waited || 0) * 1000) / 2);
    const changed = data.revision !== st?.revision;
    st = data; fails = 0;
    const reconnect = !online;
    setOnline(true); sync();
    if (changed || immediate || reconnect) render();
  } catch { if (controller === request && ++fails >= 2) setOnline(false); }
  finally { clearTimeout(timeout); }
  if (controller === request) nextPoll = setTimeout(poll, fails ? 1000 : st?.revision == null ? 1000 : 0);
}
function setOnline(v) { online = v; $('#dot').classList.toggle('on', v); $('#foot').textContent = v ? '' : 'Lost the computer. Check that both are on the same Wi-Fi.'; }

/* playing the sound here: follow the computer's song and position */
function load(deck, id, want) {
  deck.dataset.id = id;
  deck.src = `audio/${encodeURIComponent(id)}`;
  deck.addEventListener('loadedmetadata', () => { try { deck.currentTime = want(); } catch { } }, { once: true });
}
function follow(deck, want) {
  if (st.playing) {
    if (deck.ended && want >= deck.duration - 0.35) return;
    if (deck.paused) deck.play().catch(() => { });
    if (deck.readyState >= 2 && Math.abs(deck.currentTime - want) > 0.35) deck.currentTime = want;
  } else {
    if (!deck.paused) deck.pause();
    if (deck.readyState >= 2 && Math.abs(deck.currentTime - want) > 0.5) deck.currentTime = want;
  }
}
function sync() {
  if (!out || !st || !st.id) { if (activeFade) finishFade(); if (!audio.paused) audio.pause(); return; }
  // Mid-fade the phone plays both songs, whichever of them the computer is showing - so it can also join halfway.
  const f = st.fade && fadeAt(st.fade) < st.fade.seconds ? st.fade : null;
  if (!f && activeFade) finishFade();
  const id = f ? f.to : st.id, want = f ? () => fadeAt(f) : posNow;
  if (loaded !== id) {
    if (f && loaded === f.from) [audio, tail] = [tail, audio]; // the old song carries on undisturbed
    loaded = id;
    load(audio, id, want);
  }
  follow(audio, want());
  if (f) {
    const old = () => f.start + fadeAt(f);
    activeFade = f;
    if (tail.dataset.id !== f.from) load(tail, f.from, old);
    follow(tail, old());
    mixPhone();
  }
}
// The desktop advances the queue and handles repeat. Sending Next here can skip a song.
for (const deck of [audio, tail]) deck.addEventListener('ended', () => { if (out && deck === audio) poll(true); });

function render() {
  const has = !!(st && st.id);
  $('#empty').hidden = has; $('#deck').hidden = !has; $('#upnext').hidden = !(st?.queue?.length);
  if (!has) {
    clearTimeout(retryLyrics); lyricRequest++; lyricId = null;
    return;
  }
  $('#title').textContent = st.title || ''; $('#artist').textContent = st.artist || '';
  const cu = coverUrl(st.cover);
  if ($('#art-img').dataset.u !== cu) { $('#art-img').dataset.u = cu; $('#art-img').style.backgroundImage = cu ? `url("${cu}")` : ''; }
  $('#play').innerHTML = st.playing ? PAUSE : PLAY;
  $('#shuffle').classList.toggle('on', !!st.shuffle);
  $('#repeat').classList.toggle('on', st.repeat !== 'off'); $('#repeat').classList.toggle('one', st.repeat === 'one');
  const q = $('#queue'), key = (st.queue || []).map(x => x.id).join('|');
  if (q.dataset.k !== key) {
    q.dataset.k = key;
    q.innerHTML = (st.queue || []).map(x => `<li data-id="${encodeURIComponent(x.id)}"><div class="c" style="background-image:url('${coverUrl(x.cover)}')"></div><div class="t"><b></b><span></span></div></li>`).join('');
    [...q.children].forEach((li, i) => { li.querySelector('b').textContent = st.queue[i].title || ''; li.querySelector('span').textContent = st.queue[i].artist || ''; });
  }
  if (!$('#words').hidden && lyricId !== st.id) loadWords();
  setMediaSession();
}
function tick() {
  if (activeFade && (!mixer.nodes.has(audio) || fadeAt(activeFade) >= activeFade.seconds)) mixPhone();
  if (st && st.id && !dragging) {
    followLine();
    const d = st.duration || 0, p = Math.min(posNow(), d || posNow());
    $('#seek').value = d ? p / d * 1000 : 0; $('#seek').style.setProperty('--p', (d ? p / d * 100 : 0) + '%');
    $('#t-cur').textContent = fmt(p); $('#t-dur').textContent = fmt(d);
  }
  requestAnimationFrame(tick);
}

/* buttons */
$('#play').onclick = () => {
  if (!st) return;
  st.position = posNow(); got = performance.now(); st.playing = !st.playing;
  sync(); render(); send(st.playing ? 'play' : 'pause');
};
$('#next').onclick = () => send('next');
$('#prev').onclick = () => send('prev');
$('#shuffle').onclick = () => send('shuffle');
$('#repeat').onclick = () => send('repeat');
$('#seek').addEventListener('input', e => { dragging = true; const d = st?.duration || 0; $('#t-cur').textContent = fmt(e.target.value / 1000 * d); e.target.style.setProperty('--p', e.target.value / 10 + '%'); });
$('#seek').addEventListener('change', e => { const to = e.target.value / 1000 * (st?.duration || 0); dragging = false; if (st) { st.position = to; got = performance.now(); } send('seek', { to }); });
$('#queue').addEventListener('click', e => { const li = e.target.closest('li'); if (li) send('jump', { id: decodeURIComponent(li.dataset.id) }); });
$('#out').onclick = () => {
  out = !out;
  $('#align').hidden = !out;
  poll(true);
  $('#out').classList.toggle('on', out);
  $('#out .out-t').textContent = out ? 'Playing on this phone' : 'Play on this phone';
  $('#out .out-s').textContent = out ? 'Tap to send the sound back to the computer' : 'The sound comes from your phone instead of the computer';
  if (out) { // this tap lets the page start audio; later songs start without another tap
    mixer.unlock();
    if (st?.id && !st.fade) { // some phones only let a player start from a tap: wake the spare one too
      load(tail, st.id, posNow);
      tail.muted = true;
      tail.play().then(() => { if (!activeFade) tail.pause(); tail.muted = false; }).catch(() => { tail.muted = false; });
    }
    loaded = null;
    sync();
    keepAwake();
  } else { finishFade(); audio.pause(); loaded = null; }
};

/* the phone's own lock-screen controls */
function setMediaSession() {
  if (!('mediaSession' in navigator) || !st || !st.id) return;
  const cu = coverUrl(st.cover);
  navigator.mediaSession.metadata = new MediaMetadata({ title: st.title || '', artist: st.artist || '', album: st.album || '', artwork: cu ? [{ src: new URL(cu, location.href).href, sizes: '512x512' }] : [] });
  navigator.mediaSession.playbackState = st.playing ? 'playing' : 'paused';
}
if ('mediaSession' in navigator) {
  for (const [a, f] of [['play', () => send('play')], ['pause', () => send('pause')], ['nexttrack', () => send('next')], ['previoustrack', () => send('prev')], ['seekto', d => send('seek', { to: d.seekTime })]]) {
    try { navigator.mediaSession.setActionHandler(a, f); } catch { }
  }
}
let wake = null;
async function keepAwake() { try { if (out && 'wakeLock' in navigator) wake = await navigator.wakeLock.request('screen'); } catch { } }
document.addEventListener('visibilitychange', () => { if (!document.hidden) { poll(true); if (out) keepAwake(); } });


/* Load the catalog only when browsing. Song taps keep the selected playlist as the queue. */
const sheet = $('#library');
let library, playlist, tab = 'songs', libraryRequest = 0;
function showLibrary() {
  const box = $('#results'), query = $('#find').value.trim().toLowerCase();
  $('#tabs').hidden = !!playlist;
  $('#back').hidden = !playlist;
  $('#heading').textContent = playlist?.name || 'Library';
  for (const key of ['songs', 'lists']) $('#' + key).setAttribute('aria-pressed', String(tab === key));
  box.replaceChildren(); box.scrollTop = 0;
  if (!library) { box.textContent = 'Loading...'; return; }
  const lists = tab === 'lists' && !playlist;
  const items = lists ? library.playlists : playlist ? playlist.track_ids.map(id => library.byId.get(id)).filter(Boolean) : library.tracks;
  const rows = document.createDocumentFragment();
  for (const item of items) {
    const name = lists ? item.name : item.title;
    const sub = lists ? String(item.track_ids.length) + (item.track_ids.length === 1 ? ' song' : ' songs') : [item.artist, item.album].filter(Boolean).join(' · ');
    if (query && ![name, sub].join(' ').toLowerCase().includes(query)) continue;
    const button = document.createElement('button'), label = document.createElement('span');
    const title = document.createElement('b'), detail = document.createElement('small');
    title.textContent = name; detail.textContent = sub;
    label.append(title, detail);
    const cover = lists ? library.byId.get(item.track_ids[0])?.cover : item.cover;
    const image = document.createElement(cover?.startsWith('/covers/') ? 'img' : 'span');
    if (image.tagName === 'IMG') {
      image.alt = ''; image.loading = 'lazy'; image.src = coverUrl(cover);
    } else image.className = 'placeholder';
    button.append(image, label);
    button.onclick = () => {
      if (lists) { playlist = item; $('#find').value = ''; showLibrary(); return; }
      send('select', { id: item.id, playlist: playlist?.id });
      sheet.close();
    };
    rows.append(button);
  }
  if (!rows.childElementCount) box.textContent = query ? 'No matches' : lists ? 'No playlists yet' : 'No songs yet';
  else box.append(rows);
}
$('#browse').onclick = async () => {
  const n = ++libraryRequest;
  library = playlist = null; $('#find').value = '';
  sheet.showModal(); showLibrary();
  try {
    const r = await fetch('library', { cache: 'no-store' });
    if (!r.ok) throw new Error();
    const data = await r.json();
    if (n !== libraryRequest) return;
    library = data; library.byId = new Map(data.tracks.map(t => [t.id, t]));
    showLibrary();
  } catch { if (n === libraryRequest) $('#results').textContent = 'Could not load library. Reopen to retry.'; }
};
$('#done').onclick = () => sheet.close();
$('#find').oninput = showLibrary;
for (const id of ['songs', 'lists', 'back']) $('#' + id).onclick = () => {
  tab = id === 'songs' ? id : 'lists'; playlist = null; $('#find').value = ''; showLibrary();
};

/* Lyrics replace the artwork, keeping transport controls in reach. */
let lyricId, lines = [], active = -1, following = true, retryLyrics, lyricRequest = 0;
const pane = $('#lines');
function followLine() {
  if (!lines.length || $('#words').hidden) return;
  const time = (out && loaded === st.id && audio.readyState >= 2 ? audio.currentTime : posNow()) + (st.lyricOffset || 0);
  let index = active;
  while (index >= 0 && lines[index].t > time) index--;
  while (index + 1 < lines.length && lines[index + 1].t <= time) index++;
  if (index === active) return;
  pane.children[active]?.classList.remove('current');
  active = index;
  const line = pane.children[index];
  if (!line) return;
  line.classList.add('current');
  if (following) pane.scrollTo({ top: line.offsetTop - (pane.clientHeight - line.offsetHeight) / 2,
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
}
async function loadWords(action = '') {
  clearTimeout(retryLyrics);
  const id = lyricId = st.id, n = ++lyricRequest;
  const pending = action === 'ai';
  lines = []; active = -1; following = true;
  $('#retime').hidden = $('#follow').hidden = true;
  $('#refresh').disabled = true;
  pane.textContent = pending ? 'Syncing lyrics...' : 'Loading lyrics...';
  try {
    const r = await fetch('lyrics?id=' + encodeURIComponent(id) + (pending ? '&ai=1' : ''),
      { method: action ? 'POST' : 'GET', cache: 'no-store' });
    if (!r.ok) throw new Error();
    const data = await r.json();
    if (n !== lyricRequest || st.id !== id) return;
    if (data.ai === 'pending') {
      retryLyrics = setTimeout(() => loadWords(), 2500);
      pane.textContent = 'Syncing lyrics...';
      return;
    }
    $('#retime').hidden = !data.ai || data.ai === 'nothing';
    lines = (data.synced || []).filter(l => l.text && Number.isFinite(l.t));
    if (!lines.length) {
      pane.textContent = data.plain || ({ disabled: 'Lyrics are turned off in Settings.', instrumental: 'Instrumental', error: 'Could not load lyrics.' })[data.status] || 'No lyrics found.';
      return;
    }
    pane.replaceChildren();
    for (const line of lines) {
      const b = document.createElement('button'); b.textContent = line.text;
      b.onclick = () => send('seek', { to: Math.max(0, line.t - (st.lyricOffset || 0)) });
      pane.append(b);
    }
    followLine();
  } catch { if (n === lyricRequest) pane.textContent = 'Could not load lyrics. Try refreshing.'; }
  finally { if (n === lyricRequest) $('#refresh').disabled = false; }
}
$('#lyrics').onclick = () => {
  const open = $('#words').hidden;
  $('#art').hidden = open; $('#words').hidden = !open;
  $('#lyrics').setAttribute('aria-pressed', String(open));
  $('#refresh').hidden = !open;
  $('#follow').hidden = $('#retime').hidden = true;
  if (open) loadWords();
  else { clearTimeout(retryLyrics); lyricRequest++; }
};
pane.ontouchstart = pane.onwheel = () => { following = false; $('#follow').hidden = !lines.length; };
$('#follow').onclick = () => { following = true; $('#follow').hidden = true; pane.children[active]?.classList.remove('current'); active = -1; followLine(); };
$('#refresh').onclick = () => loadWords('refresh');
$('#retime').onclick = () => loadWords('ai');
$('#align').onclick = async () => {
  await poll(true);
  if (out && loaded === st?.id && audio.readyState) {
    audio.currentTime = posNow();
    $('#align').textContent = 'Audio resynced';
    setTimeout(() => { $('#align').textContent = 'Resync audio'; }, 1500);
  }
};
window.addEventListener('online', () => poll(true));
poll(); tick();
