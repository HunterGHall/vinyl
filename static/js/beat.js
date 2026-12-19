'use strict';
/* Makes the glow at the top of each page follow the music. It has three parts, each with a color from the album cover and
   each jumping to a different part of the sound: bass (left), mids (middle) and highs (right). A jump is a burst in that
   band louder than its last second or so. The levels go to three CSS variables on the page (--beat, --mid, --hi) and the
   colors to --glow, --glow2 and --glow3; the stylesheet turns them into the fade, on the pages and behind Now Playing.
   It only runs while a song is playing and Concert mode is on. */
const Beat = (() => {
  let ctx = null, an = null, bins = null, raf = 0, hooked = false, out = null, silenced = false;
  const listeners = []; // Hype mode listens for hits (a band's burst) and drops (the music suddenly getting much louder)
  const emit = (type, arg) => { for (const fn of listeners) fn(type, arg); };
  let fast = 0, slow = 0, lastDrop = 0, palette = ['#ffffff', '#c8c8ff', '#ffc8c8'];
  const set = (name, v) => { for (const id of ['view', 'stage']) document.getElementById(id)?.style.setProperty(name, v); }; // the page and Now Playing share the glow
  // each band: first and last analyser bin (bins are ~86 Hz wide), how fast it fades, its slow average, and its state
  const bands = [
    { name: '--beat', lo: 1, hi: 8, fade: 0.94, gap: 220, min: 0.2, avg: 0, v: 0, last: 0, hits: 0, shown: -1 },      // bass
    { name: '--mid', lo: 9, hi: 40, fade: 0.93, gap: 180, min: 0.12, avg: 0, v: 0, last: 0, hits: 0, shown: -1 },    // mids
    { name: '--hi', lo: 41, hi: 130, fade: 0.92, gap: 150, min: 0.06, avg: 0, v: 0, last: 0, hits: 0, shown: -1 },   // highs
  ];

  function hook(audio) {
    if (hooked) return !!an;
    hooked = true;
    try {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      an = ctx.createAnalyser(); an.fftSize = 512; an.smoothingTimeConstant = 0.3; an.minDecibels = -90; an.maxDecibels = -10; // headroom, so loud sound doesn't flatten out at the top
      out = ctx.createGain(); out.gain.value = silenced ? 0 : 1; // after the analyser, so the visuals keep moving while the sound is off
      ctx.createMediaElementSource(audio).connect(an); an.connect(out); out.connect(ctx.destination);
      bins = new Uint8Array(an.frequencyBinCount);
    } catch { an = null; }
    return !!an;
  }

  function frame(now) {
    if (raf) raf = requestAnimationFrame(frame);
    if (!an) return;
    an.getByteFrequencyData(bins);
    for (const b of bands) {
      let sum = 0;
      for (let i = b.lo; i <= b.hi; i++) sum += bins[i];
      const level = sum / ((b.hi - b.lo + 1) * 255);
      b.last = level;
      b.avg += (level - b.avg) * 0.025;
      if (level > b.avg * 1.12 + 0.015 && level > b.min && now - b.hits_at > b.gap) { b.peak = 0.75; b.hits_at = now; b.hits++; emit('hit', bands.indexOf(b)); } // a hit lifts the glow to 3/4, not all the way
      if (b.peak && b.v < b.peak - 0.02) b.v += (b.peak - b.v) * 0.4; // eases up instead of snapping...
      else { b.peak = 0; b.v *= b.fade; } // ...then fades slowly
      const v = Math.round(b.v * 100) / 100;
      if (v !== b.shown) { b.shown = v; set(b.name, v); }
    }
    // a drop: the overall loudness jumps well above what it has been for the last few seconds
    const energy = (bands[0].last * 1.4 + bands[1].last + bands[2].last * 0.6) / 3;
    fast += (energy - fast) * 0.25; slow += (energy - slow) * 0.012;
    if (listeners.length) {
      if (fast > slow * 1.5 + 0.05 && slow > 0.02 && now - lastDrop > 6000) { lastDrop = now; emit('drop'); }
      emit('frame', { now, bins, bass: bands[0].v, mid: bands[1].v, hi: bands[2].v, energy: fast });
    }
  }
  bands.forEach(b => { b.hits_at = 0; b.peak = 0; });

  return {
    level: () => bands.map(b => ({ level: b.last, avg: b.avg, v: b.v, hits: b.hits })), step: frame, // for checking that the analysis sees the music
    on(fn) { listeners.push(fn); }, palette: () => palette,
    // sound off at the speakers (the phone is playing it) without stopping the analysis; false if it isn't hooked in yet
    silence(flag) { silenced = !!flag; if (out) out.gain.value = silenced ? 0 : 1; return !!out; },
    colors(list) { // three css colors, or null for the plain gray glow
      if (list && list.length) palette = list.slice(0, 3);
      const root = document.documentElement.style;
      ['--glow', '--glow2', '--glow3'].forEach((n, i) => (list && list[i]) ? root.setProperty(n, list[i]) : root.removeProperty(n));
    },
    start(audio) {
      if (!hook(audio)) return;
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      fast = slow = 0; lastDrop = performance.now() - 3000; // the averages start empty, so don't call the start of a song a drop
      if (!raf) raf = requestAnimationFrame(frame);
    },
    stop() {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      for (const b of bands) { b.v = 0; b.peak = 0; b.shown = -1; set(b.name, 0); }
    },
  };
})();
