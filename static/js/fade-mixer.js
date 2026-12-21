/* Audio-clock gain automation keeps an overlap smooth even with the window hidden. */
class FadeMixer {
  constructor() { this.nodes = new Map(); }
  async unlock() {
    try {
      this.context ||= new AudioContext();
      if (this.context.state !== 'running') await this.context.resume();
    } catch { /* Element volume is available when Web Audio is unavailable. */ }
  }
  node(deck) {
    if (this.nodes.has(deck)) return this.nodes.get(deck);
    if (this.context?.state !== 'running') return null;
    const gain = this.context.createGain();
    this.context.createMediaElementSource(deck).connect(gain);
    gain.connect(this.context.destination);
    this.nodes.set(deck, gain);
    return gain;
  }
  level(deck, value) {
    const gain = this.nodes.get(deck)?.gain;
    if (gain) {
      gain.cancelScheduledValues(this.context.currentTime);
      gain.setValueAtTime(value, this.context.currentTime);
      deck.volume = 1;
    } else deck.volume = value;
  }
  fade(deck, incoming, volume, elapsed, duration) {
    const node = this.node(deck);
    const fraction = Math.min(1, elapsed / duration);
    const curve = t => volume * (incoming ? Math.sin(t * Math.PI / 2) : Math.cos(t * Math.PI / 2));
    if (!node || fraction >= 1) { this.level(deck, curve(fraction)); return; }
    const now = this.context.currentTime;
    node.gain.cancelScheduledValues(now);
    const values = Float32Array.from({length: 64}, (_, i) => curve(fraction + (1 - fraction) * i / 63));
    node.gain.setValueCurveAtTime(values, now, duration - elapsed);
    deck.volume = 1;
  }
}
