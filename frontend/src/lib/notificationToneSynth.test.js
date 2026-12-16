import { describe, expect, it, vi } from "vitest";
import { BUILTIN_TONES } from "@/lib/notificationSounds";
import {
  ALERT_MIN_GAP_MS,
  PREVIEW_MIN_GAP_MS,
  TONE_RECIPES,
  createTonePlayer,
  normalizedToneLevel,
} from "@/lib/notificationToneSynth";

/** A recording fake AudioContext: every node and automation event is kept. */
function fakeContext({ state = "running" } = {}) {
  const made = { oscillators: [], gains: [], sources: [], compressors: 0, panners: [] };
  const param = (value = 0) => ({
    value,
    events: [],
    setValueAtTime(v, t) { this.events.push(["set", v, t]); },
    linearRampToValueAtTime(v, t) { this.events.push(["linear", v, t]); },
    exponentialRampToValueAtTime(v, t) { this.events.push(["exp", v, t]); },
  });
  class FakeAudioContext {
    constructor() {
      this.state = state;
      this.currentTime = 10;
      this.sampleRate = 44100;
      this.destination = { kind: "destination" };
      made.ctx = this;
    }
    createGain() {
      const node = { gain: param(), connect: vi.fn(), disconnect: vi.fn() };
      made.gains.push(node);
      return node;
    }
    createOscillator() {
      const node = {
        type: "", frequency: param(), detune: param(),
        connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(), onended: null,
      };
      made.oscillators.push(node);
      return node;
    }
    createBuffer(channels, length) {
      return { getChannelData: () => new Float32Array(length) };
    }
    createBufferSource() {
      const node = { buffer: null, connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(), onended: null };
      made.sources.push(node);
      return node;
    }
    createBiquadFilter() {
      return { type: "", frequency: param(), connect: vi.fn() };
    }
    createDynamicsCompressor() {
      made.compressors += 1;
      return {
        threshold: param(), knee: param(), ratio: param(),
        attack: param(), release: param(), connect: vi.fn(),
      };
    }
    createStereoPanner() {
      const node = { pan: param(), connect: vi.fn() };
      made.panners.push(node);
      return node;
    }
    resume() {
      this.state = "running";
      return Promise.resolve();
    }
  }
  return { FakeAudioContext, made };
}

const noReducedMotion = () => ({ matches: false });
const reducedMotion = () => ({ matches: true });

describe("the eleven recipes", () => {
  it("cover exactly the built-in tone ids, with the same durations", () => {
    expect(Object.keys(TONE_RECIPES).sort()).toEqual(BUILTIN_TONES.map((t) => t.id).sort());
    for (const tone of BUILTIN_TONES) {
      expect(TONE_RECIPES[tone.id].duration_s).toBe(tone.duration_s);
      expect(tone.duration_s).toBeLessThanOrEqual(0.85);
    }
  });

  it("one loudness: main tones share one energy, soft tones sit a fixed step below", () => {
    const levels = BUILTIN_TONES.map((t) => ({ id: t.id, ...normalizedToneLevel(t.id) }));
    const main = levels.filter((l) => l.levelDb === 0);
    for (const l of main) {
      // Popcorn is peak-capped, so it lands a fraction under the target.
      expect(l.energy).toBeGreaterThan(0.013);
      expect(l.energy).toBeLessThanOrEqual(0.0161);
      expect(l.peak).toBeLessThanOrEqual(0.85);
      expect(l.peak).toBeGreaterThan(0.25);
    }
    for (const l of levels.filter((x) => x.levelDb === -3)) {
      expect(l.energy).toBeCloseTo(0.008, 3);
    }
    expect(normalizedToneLevel("shared-quiet-chime").energy).toBeCloseTo(0.0064, 3);
    expect(normalizedToneLevel("no-such-tone")).toBeNull();
  });
});

describe("playing a tone", () => {
  it("synthesises the tone through one master gain and compressor, no files", () => {
    const { FakeAudioContext, made } = fakeContext();
    const player = createTonePlayer({ AudioContextCtor: FakeAudioContext, matchMedia: noReducedMotion });
    expect(player.play("messenger-ding")).toBe(true);
    // Fundamental + three inharmonic partials.
    expect(made.oscillators).toHaveLength(4);
    expect(made.compressors).toBe(1);
    for (const osc of made.oscillators) {
      expect(osc.start).toHaveBeenCalled();
      expect(osc.stop).toHaveBeenCalled();
    }
    // A second tone reuses the same context and master chain.
    expect(player.play("instagram-ping", { preview: true })).toBe(true);
    expect(made.compressors).toBe(1);
  });

  it("unknown tones and missing Web Audio stay silent, never throw", () => {
    const { FakeAudioContext } = fakeContext();
    const player = createTonePlayer({ AudioContextCtor: FakeAudioContext, matchMedia: noReducedMotion });
    expect(player.play("wa-stolen-meta-file")).toBe(false);
    const noAudio = createTonePlayer({ AudioContextCtor: null, matchMedia: noReducedMotion });
    expect(noAudio.play("whatsapp-bubble")).toBe(false);
  });

  it("throttles alert bursts to one ring, previews on their own shorter gap", () => {
    const { FakeAudioContext, made } = fakeContext();
    let clock = 1000;
    const player = createTonePlayer({
      AudioContextCtor: FakeAudioContext, matchMedia: noReducedMotion, now: () => clock,
    });
    expect(player.play("whatsapp-bubble")).toBe(true);
    const afterFirst = made.oscillators.length;
    clock += ALERT_MIN_GAP_MS - 1;
    expect(player.play("whatsapp-bubble")).toBe(false);
    expect(made.oscillators).toHaveLength(afterFirst);
    clock += 1;
    expect(player.play("whatsapp-bubble")).toBe(true);
    // A preview right after an alert still plays (the tap must be heard),
    // but a second tap inside the preview gap does not stack.
    expect(player.play("whatsapp-note", { preview: true })).toBe(true);
    clock += PREVIEW_MIN_GAP_MS - 1;
    expect(player.play("whatsapp-note", { preview: true })).toBe(false);
    clock += 1;
    expect(player.play("whatsapp-note", { preview: true })).toBe(true);
  });

  it("reduced motion: quieter, softer attack, flattened sweep, centred pan", () => {
    const calm = fakeContext();
    const calmPlayer = createTonePlayer({
      AudioContextCtor: calm.FakeAudioContext, matchMedia: reducedMotion,
    });
    expect(calmPlayer.play("whatsapp-bubble")).toBe(true);
    const loud = fakeContext();
    const loudPlayer = createTonePlayer({
      AudioContextCtor: loud.FakeAudioContext, matchMedia: noReducedMotion,
    });
    expect(loudPlayer.play("whatsapp-bubble")).toBe(true);

    const peakOf = (made) => Math.max(
      ...made.gains.flatMap((g) => g.gain.events.filter(([k]) => k === "linear").map(([, v]) => v)),
    );
    expect(peakOf(calm.made)).toBeCloseTo(peakOf(loud.made) / 2, 5);
    // Sweep end flattened halfway: 700 -> 925 instead of 700 -> 1150.
    const sweepEnd = (made) => made.oscillators[0].frequency.events.find(([k]) => k === "exp")[1];
    expect(sweepEnd(loud.made)).toBe(1150);
    expect(sweepEnd(calm.made)).toBe(925);
    // No stereo placement under reduced motion.
    expect(calm.made.panners[0].pan.events[0][1]).toBe(0);
    expect(loud.made.panners[0].pan.events[0][1]).toBe(-0.15);
  });

  it("a suspended context drops stale alerts instead of bursting later", async () => {
    const { FakeAudioContext, made } = fakeContext({ state: "suspended" });
    let clock = 0;
    const player = createTonePlayer({
      AudioContextCtor: FakeAudioContext, matchMedia: noReducedMotion, now: () => clock,
    });
    // The fake resumes instantly, but the clock has moved past the grace
    // window by the time the promise settles: nothing may sound.
    made.ctx = null;
    const played = player.play("whatsapp-bubble");
    clock += 60_000;
    await Promise.resolve();
    await Promise.resolve();
    expect(played).toBe(true); // accepted, then dropped as stale
    expect(made.oscillators).toHaveLength(0);
  });

  it("a preview tap schedules at once even while the context is suspended", () => {
    const { FakeAudioContext, made } = fakeContext({ state: "suspended" });
    const player = createTonePlayer({
      AudioContextCtor: FakeAudioContext, matchMedia: noReducedMotion,
    });
    expect(player.play("instagram-ping", { preview: true })).toBe(true);
    expect(made.oscillators.length).toBeGreaterThan(0);
  });
});
