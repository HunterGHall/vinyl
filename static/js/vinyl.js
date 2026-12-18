'use strict';
/* The "real vinyl" record for Now Playing: black grooved disc, a paper label with the cover, a light sheen that
   stays put while the disc turns. The grooves are drawn once to a
   canvas; turning is done in CSS, so this costs almost nothing while playing. */
const RealVinyl = (() => {
  const TAU = Math.PI * 2;
  let drawn = false, coverUrl;

  function draw() {
    const cv = document.getElementById('rv-grooves'); if (!cv) return;
    const S = cv.width, c = cv.getContext('2d'), C = S / 2, R = S / 2 - 2;
    let seed = 11; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const body = c.createRadialGradient(C, C, 0, C, C, R);
    body.addColorStop(0, '#19191c'); body.addColorStop(0.55, '#0c0c0e'); body.addColorStop(1, '#151518');
    c.fillStyle = body; c.beginPath(); c.arc(C, C, R, 0, TAU); c.fill();
    // fine grooves, a little different each, from the label out to the lead-in
    c.lineWidth = 0.9;
    for (let r = R * 0.385; r < R * 0.965; r += 1.5) {
      const a = 0.02 + rnd() * 0.07;
      c.strokeStyle = rnd() < 0.5 ? `rgba(255,255,255,${a})` : `rgba(0,0,0,${a * 2.2})`;
      c.beginPath(); c.arc(C, C, r, 0, TAU); c.stroke();
    }
    // the smooth gaps between tracks
    for (const f of [0.52, 0.64, 0.76, 0.87]) {
      c.strokeStyle = 'rgba(0,0,0,.6)'; c.lineWidth = S * 0.006; c.beginPath(); c.arc(C, C, R * f, 0, TAU); c.stroke();
      c.strokeStyle = 'rgba(255,255,255,.07)'; c.lineWidth = 1; c.beginPath(); c.arc(C, C, R * f + S * 0.004, 0, TAU); c.stroke();
    }
    // smooth run-out ring beside the label and the lead-in edge at the rim
    c.strokeStyle = 'rgba(255,255,255,.05)'; c.lineWidth = R * 0.05; c.beginPath(); c.arc(C, C, R * 0.36, 0, TAU); c.stroke();
    c.strokeStyle = 'rgba(0,0,0,.45)'; c.lineWidth = R * 0.035; c.beginPath(); c.arc(C, C, R * 0.982, 0, TAU); c.stroke();
    // dust and light scuffs, so it looks handled
    c.lineCap = 'round';
    for (let i = 0; i < 90; i++) {
      c.strokeStyle = `rgba(255,255,255,${0.03 + rnd() * 0.07})`; c.lineWidth = 0.8 + rnd() * 1.6;
      const r = R * (0.4 + rnd() * 0.55), a = rnd() * TAU; c.beginPath(); c.arc(C, C, r, a, a + 0.03 + rnd() * 0.25); c.stroke();
    }
    // bevelled edge and a soft darkening towards it
    c.strokeStyle = 'rgba(255,255,255,.16)'; c.lineWidth = 2; c.beginPath(); c.arc(C, C, R - 1, 0, TAU); c.stroke();
    const edge = c.createRadialGradient(C, C, R * 0.8, C, C, R);
    edge.addColorStop(0, 'rgba(0,0,0,0)'); edge.addColorStop(1, 'rgba(0,0,0,.35)');
    c.fillStyle = edge; c.beginPath(); c.arc(C, C, R, 0, TAU); c.fill();
    drawn = true;
  }

  function setCover(url) {
    url = url || null;
    if (url === coverUrl) return;
    coverUrl = url;
    const el = document.getElementById('rv');
    if (el) el.style.setProperty('--rv-cover', url ? `url("${String(url).replace(/"/g, '%22')}")` : 'linear-gradient(#0000,#0000)');
  }
  function show() { if (!drawn) draw(); }
  return { show, setCover };
})();
