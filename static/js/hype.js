'use strict';
/* Hype mode: a screen-sized light show behind Now Playing that moves to the music. It draws on one canvas under the
   record and the lyrics: a ring of bars around the record that follows the sound, rings and sparks thrown off on every
   bass hit, and a flash with a shake when the music drops. The beat analysis comes from beat.js (Concert mode's), and
   the lyrics and record react through CSS (see the body[data-hype=on] rules). */
const Hype = (() => {
  const TAU = Math.PI * 2;
  let cv = null, g = null, W = 0, H = 0, dpr = 1, raf = 0, on = false;
  let rings = [], sparks = [], flash = 0, spin = 0, level = { bins: null, bass: 0, mid: 0, hi: 0, energy: 0 }, smooth = new Float32Array(96);
  const stage = () => document.getElementById('stage');

  function fit() {
    const s = stage(); if (!cv || !s) return;
    dpr = Math.min(1.5, window.devicePixelRatio || 1);
    W = s.clientWidth; H = s.clientHeight;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
  }
  function disc() { // where the record is on the stage, and how big
    const s = stage(), sr = s.getBoundingClientRect();
    const el = [document.getElementById('rv'), document.getElementById('ascii')].find(e => e && e.offsetWidth);
    const r = (el || s.querySelector('.stage-art')).getBoundingClientRect();
    return { x: r.left - sr.left + r.width / 2, y: r.top - sr.top + r.height / 2, R: Math.min(r.width, r.height) / 2 };
  }
  // album colors are often dark or muddy; for the light show they are pushed to bright, saturated versions
  const vivid = new Map();
  function bright(css) {
    if (vivid.has(css)) return vivid.get(css);
    const m = String(css).match(/[\d.]+/g) || [];
    let out = '#fff';
    if (m.length >= 3) {
      const [r, g2, b] = m.slice(0, 3).map(x => +x / 255), mx = Math.max(r, g2, b), mn = Math.min(r, g2, b), d = mx - mn;
      let h = 0;
      if (d) h = mx === r ? ((g2 - b) / d) % 6 : mx === g2 ? (b - r) / d + 2 : (r - g2) / d + 4;
      out = `hsl(${Math.round(((h * 60) + 360) % 360)} ${d ? 85 : 0}% 62%)`;
    }
    vivid.set(css, out); return out;
  }
  const color = i => bright(Beat.palette()[i % Beat.palette().length] || '#fff');

  function hit(band) {
    if (!on) return;
    const d = disc();
    if (band === 0) rings.push({ r: d.R * 1.02, life: 1, c: Math.floor(Math.random() * 3), w: 3 + level.bass * 6 });
    const n = band === 0 ? 7 : band === 1 ? 3 : 2;
    for (let i = 0; i < n; i++) {
      const a = Math.random() * TAU, v = (band === 0 ? 1.8 : 1.1) + Math.random() * 2.2;
      sparks.push({ x: d.x + Math.cos(a) * d.R * 1.04, y: d.y + Math.sin(a) * d.R * 1.04, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, c: band, s: 1.5 + Math.random() * 2.2 });
    }
    if (sparks.length > 260) sparks.splice(0, sparks.length - 260);
  }
  function drop() {
    if (!on) return;
    flash = 1;
    const s = stage(); s.classList.remove('hype-drop'); void s.offsetWidth; s.classList.add('hype-drop');
    setTimeout(() => s.classList.remove('hype-drop'), 700);
    const d = disc();
    for (let k = 0; k < 3; k++) rings.push({ r: d.R * (1.02 + k * 0.08), life: 1.2, c: k, w: 8 });
    for (let i = 0; i < 90; i++) { const a = Math.random() * TAU, v = 3 + Math.random() * 6; sparks.push({ x: d.x + Math.cos(a) * d.R, y: d.y + Math.sin(a) * d.R, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1.2, c: i % 3, s: 2 + Math.random() * 3 }); }
  }
  Beat.on((type, arg) => { if (type === 'hit') hit(arg); else if (type === 'drop') drop(); else if (type === 'frame') level = arg; });

  function draw() {
    raf = 0;
    if (!on) return;
    const s = stage();
    if (!s || !document.body.classList.contains('stage-open')) return; // Now Playing is closed: wake() restarts this when it opens
    fit();
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    g.globalCompositeOperation = 'lighter';
    const d = disc(), bins = level.bins, N = smooth.length;
    spin += 0.002 + level.energy * 0.02;
    // the ring of bars: low sounds on one side, mirrored on the other so the ring is even
    for (let i = 0; i < N; i++) {
      const half = i < N / 2 ? i : N - 1 - i;
      const raw = bins ? bins[2 + Math.floor(half / (N / 2) * 70)] / 255 : 0;
      smooth[i] += (raw - smooth[i]) * (raw > smooth[i] ? 0.5 : 0.12);
      const a = spin + i / N * TAU, len = 6 + smooth[i] * smooth[i] * d.R * 0.75;
      g.strokeStyle = color(Math.floor(i / N * 3 + 0.5)); g.globalAlpha = 0.5 + smooth[i] * 0.5; g.lineWidth = Math.max(2, d.R * 0.028); g.lineCap = 'round';
      g.beginPath(); g.moveTo(d.x + Math.cos(a) * d.R * 1.06, d.y + Math.sin(a) * d.R * 1.06); g.lineTo(d.x + Math.cos(a) * (d.R * 1.06 + len), d.y + Math.sin(a) * (d.R * 1.06 + len)); g.stroke();
    }
    // a soft halo that breathes with the bass
    const halo = g.createRadialGradient(d.x, d.y, d.R * 0.9, d.x, d.y, d.R * (1.5 + level.bass * 0.9));
    halo.addColorStop(0, color(0)); halo.addColorStop(1, 'transparent');
    g.globalAlpha = 0.14 + level.bass * 0.5; g.fillStyle = halo; g.beginPath(); g.arc(d.x, d.y, d.R * (1.5 + level.bass * 0.9), 0, TAU); g.fill();
    // rings thrown off by bass hits
    rings = rings.filter(r => r.life > 0);
    for (const r of rings) { r.r += d.R * 0.035 * (1 + r.life); r.life -= 0.022; g.globalAlpha = Math.max(0, Math.min(1, r.life)) * 0.7; g.strokeStyle = color(r.c); g.lineWidth = r.w * Math.max(0.3, r.life); g.beginPath(); g.arc(d.x, d.y, r.r, 0, TAU); g.stroke(); }
    // sparks
    sparks = sparks.filter(p => p.life > 0 && p.x > -20 && p.x < W + 20 && p.y > -20 && p.y < H + 20);
    for (const p of sparks) { p.x += p.vx; p.y += p.vy; p.vx *= 0.985; p.vy *= 0.985; p.life -= 0.016; g.globalAlpha = Math.max(0, Math.min(1, p.life)) * 0.9; g.fillStyle = color(p.c); g.beginPath(); g.arc(p.x, p.y, p.s, 0, TAU); g.fill(); }
    // the drop flash
    if (flash > 0.01) { g.globalAlpha = flash * 0.5; const f = g.createRadialGradient(d.x, d.y, 0, d.x, d.y, Math.max(W, H) * 0.8); f.addColorStop(0, '#fff'); f.addColorStop(1, 'transparent'); g.fillStyle = f; g.fillRect(0, 0, W, H); flash *= 0.9; }
    g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
    raf = requestAnimationFrame(draw);
  }

  return {
    start() {
      cv = cv || document.getElementById('hype'); if (!cv) return;
      g = g || cv.getContext('2d');
      on = true; document.body.dataset.hype = 'on';
      if (!raf) raf = requestAnimationFrame(draw);
    },
    stop() {
      on = false; document.body.dataset.hype = 'off';
      if (raf) cancelAnimationFrame(raf); raf = 0; rings = []; sparks = []; flash = 0;
      if (cv && g) g.clearRect(0, 0, cv.width, cv.height);
    },
    wake() { if (on && !raf) raf = requestAnimationFrame(draw); }, // Now Playing was opened
  };
})();
