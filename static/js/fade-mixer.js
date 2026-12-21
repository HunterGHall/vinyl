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
  /* Equal-power crossfade of two decks. Where the two would add up to more than full volume (which can clip),
     both are turned down by just enough. `running` false holds the levels where they are (paused). */
  fade(incoming, outgoing, inVolume, outVolume, elapsed, duration, running = true) {
    const at = t => {
      const a = inVolume * Math.sin(t * Math.PI / 2), b = outVolume * Math.cos(t * Math.PI / 2);
      const room = Math.min(1, 1 / (a + b || 1));
      return [a * room, b * room];
    };
    const fraction = Math.max(0, Math.min(1, elapsed / duration)), decks = [incoming, outgoing];
    decks.forEach((deck, side) => {
      const node = this.node(deck);
      if (!node || !running || fraction >= 1) { this.level(deck, at(fraction)[side]); return; }
      const now = this.context.currentTime;
      node.gain.cancelScheduledValues(now);
      node.gain.setValueCurveAtTime(Float32Array.from({ length: 64 }, (_, i) => at(fraction + (1 - fraction) * i / 63)[side]), now, duration - elapsed);
      deck.volume = 1;
    });
  }
}
