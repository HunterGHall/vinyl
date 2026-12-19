'use strict';
/* The phone remote page. It shows what Vinyl is playing on the computer, sends the buttons back to it, and - if asked -
   plays the sound itself: it streams the same song from the computer and keeps in step with the computer's position. */
const $ = s => document.querySelector(s);
const audio = $('#a');
const cid = (() => { let c = sessionStorage.getItem('vinyl.remote.id'); if (!c) { c = Math.random().toString(36).slice(2, 10); sessionStorage.setItem('vinyl.remote.id', c); } return c; })();
const PLAY = '<svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>', PAUSE = '<svg viewBox="0 0 24 24"><path d="M7 5h4v14H7zM13 5h4v14h-4z"/></svg>';
let st = null, got = 0, out = false, loaded = null, dragging = false, online = false, fails = 0;

const fmt = s => { s = Math.max(0, Math.floor(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const coverUrl = u => u ? u.replace(/^\/covers\//, 'cover/') : '';
const posNow = () => st ? (st.position || 0) + (st.playing ? (performance.now() - got) / 1000 : 0) : 0;

function send(cmd, extra = {}) {
  fetch('cmd', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cmd, ...extra }) }).catch(() => { });
}

async function poll() {
  try {
    const r = await fetch(`state?c=${cid}&out=${out ? 1 : 0}`, { cache: 'no-store' });
    if (!r.ok) throw new Error(r.status);
    st = await r.json(); got = performance.now(); fails = 0;
    setOnline(true); sync(); render();
  } catch { if (++fails >= 2) setOnline(false); }
  setTimeout(poll, document.hidden ? 3000 : 1000);
}
function setOnline(v) { online = v; $('#dot').classList.toggle('on', v); $('#foot').textContent = v ? '' : 'Lost the computer. Check that both are on the same Wi-Fi.'; }

/* playing the sound here: follow the computer's song and position */
function sync() {
  if (!out || !st || !st.id) { if (!audio.paused) audio.pause(); return; }
  const want = posNow();
  if (loaded !== st.id) {
    loaded = st.id;
    audio.src = `audio/${encodeURIComponent(st.id)}`;
    audio.addEventListener('loadedmetadata', () => { try { audio.currentTime = posNow() + 0.2; } catch { } }, { once: true });
  }
  if (st.playing) {
    if (audio.paused) audio.play().catch(() => { });
    if (audio.readyState >= 2 && Math.abs(audio.currentTime - want) > 0.8) audio.currentTime = want;
  } else {
    if (!audio.paused) audio.pause();
    if (audio.readyState >= 2 && Math.abs(audio.currentTime - want) > 0.5) audio.currentTime = want;
  }
}
audio.addEventListener('ended', () => {
  if (!out) return;
  send('next'); // the computer moves on too; this just avoids a gap if the page is asleep
  const n = st?.queue?.[0];
  if (n && st.repeat !== 'one') { loaded = n.id; audio.src = `audio/${encodeURIComponent(n.id)}`; audio.play().catch(() => { }); }
});

function render() {
  const has = !!(st && st.id);
  $('#empty').hidden = has; $('#deck').hidden = !has; $('#upnext').hidden = !(st?.queue?.length);
  if (!has) return;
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
  setMediaSession();
}
function tick() {
  if (st && st.id && !dragging) {
    const d = st.duration || 0, p = Math.min(posNow(), d || posNow());
    $('#seek').value = d ? p / d * 1000 : 0; $('#seek').style.setProperty('--p', (d ? p / d * 100 : 0) + '%');
    $('#t-cur').textContent = fmt(p); $('#t-dur').textContent = fmt(d);
  }
  requestAnimationFrame(tick);
}

/* buttons */
$('#play').onclick = () => { if (st) { st.playing = !st.playing; st.position = posNow(); got = performance.now(); render(); } send('toggle'); if (out && audio.paused) audio.play().catch(() => { }); };
$('#next').onclick = () => send('next');
$('#prev').onclick = () => send('prev');
$('#shuffle').onclick = () => send('shuffle');
$('#repeat').onclick = () => send('repeat');
$('#seek').addEventListener('input', e => { dragging = true; const d = st?.duration || 0; $('#t-cur').textContent = fmt(e.target.value / 1000 * d); e.target.style.setProperty('--p', e.target.value / 10 + '%'); });
$('#seek').addEventListener('change', e => { const to = e.target.value / 1000 * (st?.duration || 0); dragging = false; if (st) { st.position = to; got = performance.now(); } send('seek', { to }); });
$('#queue').addEventListener('click', e => { const li = e.target.closest('li'); if (li) send('jump', { id: decodeURIComponent(li.dataset.id) }); });
$('#out').onclick = () => {
  out = !out;
  $('#out').classList.toggle('on', out);
  $('#out .out-t').textContent = out ? 'Playing on this phone' : 'Play on this phone';
  $('#out .out-s').textContent = out ? 'Tap to send the sound back to the computer' : 'The sound comes from your phone instead of the computer';
  if (out) { // this tap lets the page start audio; later songs start without another tap
    if (st && st.id) { loaded = st.id; audio.src = `audio/${encodeURIComponent(st.id)}`; audio.addEventListener('loadedmetadata', () => { try { audio.currentTime = posNow() + 0.2; } catch { } }, { once: true }); }
    audio.play().catch(() => { });
    keepAwake();
  } else { audio.pause(); loaded = null; }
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
document.addEventListener('visibilitychange', () => { if (!document.hidden && out) keepAwake(); });

poll(); tick();
