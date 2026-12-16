/**
 * Notification tones, synthesised live with Web Audio — no audio files.
 *
 * The eleven tones keep their ids, channels and defaults (the contract the
 * backend registry and the picker already use); only the sound source
 * changes. Each tone is a small recipe of sine voices (pitch sweeps,
 * harmonic/inharmonic partials, exponential-decay envelopes, one filtered
 * noise burst where the character needs air) in the spirit of modern
 * UI-sound libraries (audx / tiks / seslen, MIT): sounds are generated,
 * never shipped as files, so there is nothing to download, cache-bust or
 * license. The recipes are FIHRIST's own, carried over from the in-house
 * synthesis notes that produced the retired audio files — no Meta (or any
 * third-party) audio was copied, extracted or imitated sample-for-sample.
 *
 * Three properties the file library could not guarantee:
 * - One loudness. Every recipe is energy-normalised to the same target and
 *   peak-capped, then run through one master gain + compressor, so picking
 *   a tone never also picks a volume. The deliberately soft tones sit a
 *   small, fixed step below (−3 dB, shared chime −4 dB) instead of the old
 *   files' 6–8 dB spread.
 * - No machine-gun. Alert plays are throttled (a burst of arrivals rings
 *   once, not once per row); previews have their own shorter gap so rapid
 *   tapping in the picker does not stack tones on top of each other.
 * - Reduced motion is respected. With `prefers-reduced-motion: reduce`
 *   tones play quieter, with softer attacks, flattened pitch sweeps and
 *   almost no noise — the same calm the interface shows, in sound.
 *
 * One shared AudioContext is created lazily and resumed on use. A context
 * the browser keeps suspended (no user gesture yet) never queues a stale
 * alert that would burst out on the first click minutes later: an alert
 * that cannot start promptly is dropped, the bell still shows the row.
 */

/** Alert throttle: arrivals closer than this ring once. */
export const ALERT_MIN_GAP_MS = 450;
/** Preview throttle: picker taps closer than this do not stack. */
export const PREVIEW_MIN_GAP_MS = 140;

/** Energy every tone is normalised to (before its level step). */
const TARGET_ENERGY = 0.016;
/** No tone's estimated peak may exceed this, however short it is. */
const PEAK_CAP = 0.85;
/** Master level into the compressor — a notification, not an alarm. */
const MASTER_GAIN = 0.8;
/** How long an alert may wait for a suspended context before it is stale. */
const RESUME_GRACE_MS = 1500;

/**
 * One voice: a sine (optionally sweeping) with partials.
 * `at`/`attack`/`tau`/`sweep` in seconds, `gain` relative, `partials` as
 * [ratio, gain] pairs, `detune` in cents.
 */
const voice = (at, freq, gain, tau, extra = {}) => ({ at, freq, gain, tau, attack: 0.004, ...extra });
const noise = (at, gain, tau, filterFreq, type = "bandpass") => ({ at, gain, tau, filterFreq, type, attack: 0.002 });

/**
 * The eleven recipes. `levelDb` is the deliberate step below the common
 * loudness (0 for the main group); `pan` is a whisper of stereo placement
 * per channel so the source is recognisable by ear, never a gimmick.
 */
export const TONE_RECIPES = Object.freeze({
  "whatsapp-bubble": {
    duration_s: 0.5, levelDb: 0, pan: -0.15,
    voices: [voice(0, 700, 0.9, 0.09, { attack: 0.003, freqEnd: 1150, sweep: 0.12 })],
    noises: [noise(0, 0.12, 0.012, 1800)],
  },
  "whatsapp-note": {
    duration_s: 0.7, levelDb: 0, pan: -0.15,
    voices: [voice(0, 659.25, 1, 0.22, { attack: 0.015, partials: [[2, 0.25], [3, 0.08]] })],
    noises: [],
  },
  "whatsapp-tritone-cousin": {
    duration_s: 0.85, levelDb: 0, pan: -0.15,
    voices: [392.0, 493.88, 587.33].map((freq, i) =>
      voice(i * 0.22, freq, 0.95, 0.18, { partials: [[4, 0.3], [9, 0.06]] })),
    noises: [],
  },
  "whatsapp-rebound": {
    duration_s: 0.8, levelDb: -3, pan: -0.15,
    voices: [
      voice(0, 440, 0.85, 0.16, { attack: 0.01, partials: [[2, 0.15]] }),
      voice(0.28, 329.63, 0.6, 0.16, { attack: 0.01, partials: [[2, 0.15]] }),
    ],
    noises: [],
    echoes: [{ delay: 0.09, gain: 0.35 }, { delay: 0.18, gain: 0.12 }],
  },
  "whatsapp-popcorn": {
    duration_s: 0.35, levelDb: 0, pan: -0.15,
    voices: [
      voice(0, 950, 0.9, 0.045, { attack: 0.002, freqEnd: 520, sweep: 0.07 }),
      voice(0, 300, 0.5, 0.05, { attack: 0.002 }),
    ],
    noises: [noise(0, 0.5, 0.04, 900, "lowpass")],
  },
  "whatsapp-chord": {
    duration_s: 0.6, levelDb: 0, pan: -0.15,
    voices: [261.63, 329.63, 392.0].flatMap((freq) => [
      voice(0, freq, 0.55, 0.16, { attack: 0.03 }),
      voice(0, freq, 0.35, 0.16, { attack: 0.03, detune: 3 }),
    ]),
    noises: [],
  },
  "messenger-ding": {
    duration_s: 0.65, levelDb: 0, pan: 0,
    voices: [voice(0, 1318.51, 1, 0.16, {
      attack: 0.002, partials: [[2.76, 0.45], [5.4, 0.18], [8.9, 0.06]],
    })],
    noises: [],
  },
  "messenger-soft-ding": {
    duration_s: 0.45, levelDb: -3, pan: 0,
    voices: [voice(0, 1318.51, 1, 0.11, {
      attack: 0.004, partials: [[2.76, 0.4], [5.4, 0.14], [8.9, 0.04]],
    })],
    noises: [],
  },
  "instagram-ping": {
    duration_s: 0.55, levelDb: 0, pan: 0.15,
    voices: [voice(0, 1046.5, 1, 0.13, { attack: 0.003, partials: [[2, 0.06]] })],
    noises: [],
  },
  "instagram-soft-pop": {
    duration_s: 0.4, levelDb: -3, pan: 0.15,
    voices: [voice(0, 520, 0.95, 0.09, { attack: 0.008, freqEnd: 380, sweep: 0.09 })],
    noises: [],
  },
  "shared-quiet-chime": {
    duration_s: 0.8, levelDb: -4, pan: 0,
    voices: [
      voice(0, 523.25, 0.9, 0.3, { attack: 0.04, partials: [[2, 0.12]] }),
      voice(0.25, 783.99, 0.8, 0.3, { attack: 0.04, partials: [[2, 0.12]] }),
    ],
    noises: [],
  },
});

function recipeEnergy(recipe) {
  let energy = 0;
  for (const v of recipe.voices) {
    const partials = (v.partials || []).reduce((sum, [, g]) => sum + g * g, 0);
    energy += v.gain * v.gain * v.tau * (1 + partials);
  }
  for (const n of recipe.noises || []) energy += n.gain * n.gain * n.tau;
  const echoFactor = 1 + (recipe.echoes || []).reduce((sum, e) => sum + e.gain * e.gain, 0);
  return energy * echoFactor;
}

/** Upper-bound peak: voices summed as if in phase, sampled every 5 ms. */
function recipePeak(recipe) {
  const parts = [];
  const addVoice = (v, at, gain) => {
    parts.push({ at, attack: v.attack, tau: v.tau, amp: gain });
    for (const [, g] of v.partials || []) {
      parts.push({ at, attack: v.attack, tau: v.tau, amp: gain * g });
    }
  };
  for (const v of recipe.voices) {
    addVoice(v, v.at, v.gain);
    for (const e of recipe.echoes || []) addVoice(v, v.at + e.delay, v.gain * e.gain);
  }
  for (const n of recipe.noises || []) {
    parts.push({ at: n.at, attack: n.attack, tau: n.tau, amp: n.gain });
  }
  let peak = 0;
  for (let t = 0; t <= recipe.duration_s; t += 0.005) {
    let sum = 0;
    for (const p of parts) {
      const dt = t - p.at;
      if (dt < 0) continue;
      sum += p.amp * (dt < p.attack ? dt / p.attack : Math.exp(-(dt - p.attack) / p.tau));
    }
    if (sum > peak) peak = sum;
  }
  return peak;
}

/**
 * The gain a tone plays at, and what that means: every tone lands on the
 * same energy (times its deliberate level step), peak-capped. Pure and
 * exported so the loudness contract is testable without a browser.
 */
const levelCache = new Map();

export function normalizedToneLevel(toneId) {
  const recipe = TONE_RECIPES[toneId];
  if (!recipe) return null;
  let level = levelCache.get(toneId);
  if (!level) {
    const energy = recipeEnergy(recipe);
    const rawPeak = recipePeak(recipe);
    let scale = Math.sqrt(TARGET_ENERGY / energy) * 10 ** (recipe.levelDb / 20);
    // The 0.9999 keeps the capped peak strictly under the cap, float-safe.
    if (rawPeak * scale > PEAK_CAP) scale *= (PEAK_CAP / (rawPeak * scale)) * 0.9999;
    level = {
      scale,
      peak: rawPeak * scale,
      energy: energy * scale * scale,
      levelDb: recipe.levelDb,
    };
    levelCache.set(toneId, level);
  }
  return level;
}

const noiseBuffers = new WeakMap();
function noiseBuffer(ctx) {
  let buffer = noiseBuffers.get(ctx);
  if (!buffer) {
    buffer = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
    noiseBuffers.set(ctx, buffer);
  }
  return buffer;
}

function scheduleVoice(ctx, out, v, startAt, gainScale, reduced) {
  const attack = reduced ? Math.max(v.attack, 0.015) : v.attack;
  const peak = v.gain * gainScale;
  const env = ctx.createGain();
  env.gain.setValueAtTime(0, startAt);
  env.gain.linearRampToValueAtTime(peak, startAt + attack);
  env.gain.exponentialRampToValueAtTime(0.0001, startAt + attack + v.tau * 4);
  env.connect(out);
  const stopAt = startAt + attack + v.tau * 4 + 0.05;
  const partials = [[1, 1], ...(v.partials || [])];
  for (const [ratio, partialGain] of partials) {
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(v.freq * ratio, startAt);
    if (v.freqEnd && ratio === 1) {
      // Reduced motion flattens the sweep halfway back to the start pitch.
      const end = reduced ? v.freq + (v.freqEnd - v.freq) / 2 : v.freqEnd;
      osc.frequency.exponentialRampToValueAtTime(end, startAt + (v.sweep || 0.1));
    }
    if (v.detune) osc.detune.setValueAtTime(v.detune, startAt);
    let node = osc;
    if (partialGain !== 1) {
      const partialEnv = ctx.createGain();
      partialEnv.gain.setValueAtTime(partialGain, startAt);
      osc.connect(partialEnv);
      node = partialEnv;
    }
    node.connect(env);
    osc.start(startAt);
    osc.stop(stopAt);
    osc.onended = () => { try { osc.disconnect(); } catch { /* already gone */ } };
  }
}

function scheduleNoise(ctx, out, n, startAt, gainScale, reduced) {
  const source = ctx.createBufferSource();
  source.buffer = noiseBuffer(ctx);
  const filter = ctx.createBiquadFilter();
  filter.type = n.type;
  filter.frequency.setValueAtTime(n.filterFreq, startAt);
  const env = ctx.createGain();
  const peak = n.gain * gainScale * (reduced ? 0.25 : 1);
  env.gain.setValueAtTime(0, startAt);
  env.gain.linearRampToValueAtTime(peak, startAt + n.attack);
  env.gain.exponentialRampToValueAtTime(0.0001, startAt + n.attack + n.tau * 4);
  source.connect(filter);
  filter.connect(env);
  env.connect(out);
  source.start(startAt);
  source.stop(startAt + n.attack + n.tau * 4 + 0.05);
  source.onended = () => { try { source.disconnect(); } catch { /* already gone */ } };
}

function scheduleTone(ctx, destination, recipe, scale, reduced) {
  let out = destination;
  if (recipe.pan && typeof ctx.createStereoPanner === "function") {
    const panner = ctx.createStereoPanner();
    panner.pan.setValueAtTime(reduced ? 0 : recipe.pan, ctx.currentTime);
    panner.connect(destination);
    out = panner;
  }
  const t0 = ctx.currentTime;
  const gainScale = scale * (reduced ? 0.5 : 1);
  for (const v of recipe.voices) {
    scheduleVoice(ctx, out, v, t0 + v.at, gainScale, reduced);
    for (const e of recipe.echoes || []) {
      scheduleVoice(ctx, out, v, t0 + v.at + e.delay, gainScale * e.gain, reduced);
    }
  }
  for (const n of recipe.noises || []) scheduleNoise(ctx, out, n, t0 + n.at, gainScale, reduced);
}

/**
 * A tone player with its own context and throttle clocks. The shared
 * singleton below is what the app uses; tests build their own with a fake
 * context, clock and motion preference.
 */
export function createTonePlayer({
  AudioContextCtor,
  now = () => Date.now(),
  matchMedia,
  alertMinGapMs = ALERT_MIN_GAP_MS,
  previewMinGapMs = PREVIEW_MIN_GAP_MS,
} = {}) {
  let ctx = null;
  let master = null;
  let lastAlertAt = -Infinity;
  let lastPreviewAt = -Infinity;

  function reducedMotion() {
    try {
      const mq = matchMedia || globalThis.matchMedia;
      return typeof mq === "function"
        && mq("(prefers-reduced-motion: reduce)").matches === true;
    } catch {
      return false;
    }
  }

  function ensureContext() {
    if (ctx) return ctx;
    const Ctor = AudioContextCtor === null
      ? null
      : AudioContextCtor || globalThis.AudioContext || globalThis.webkitAudioContext;
    if (typeof Ctor !== "function") return null;
    ctx = new Ctor();
    master = ctx.createGain();
    master.gain.setValueAtTime(MASTER_GAIN, ctx.currentTime);
    let tail = master;
    if (typeof ctx.createDynamicsCompressor === "function") {
      const compressor = ctx.createDynamicsCompressor();
      compressor.threshold.setValueAtTime(-18, ctx.currentTime);
      compressor.knee.setValueAtTime(18, ctx.currentTime);
      compressor.ratio.setValueAtTime(4, ctx.currentTime);
      compressor.attack.setValueAtTime(0.003, ctx.currentTime);
      compressor.release.setValueAtTime(0.18, ctx.currentTime);
      master.connect(compressor);
      tail = compressor;
    }
    tail.connect(ctx.destination);
    return ctx;
  }

  /**
   * Play one tone. Returns true when a play was accepted (scheduled now, or
   * waiting briefly on a suspended context); false when the tone is
   * unknown, Web Audio is unavailable, or the throttle coalesced it.
   * Never throws — a broken sound must never break the bell.
   */
  function play(toneId, { preview = false } = {}) {
    const recipe = TONE_RECIPES[toneId];
    if (!recipe) return false;
    const at = now();
    if (preview) {
      if (at - lastPreviewAt < previewMinGapMs) return false;
    } else if (at - lastAlertAt < alertMinGapMs) {
      return false;
    }
    try {
      const context = ensureContext();
      if (!context) return false;
      const { scale } = normalizedToneLevel(toneId);
      const reduced = reducedMotion();
      const start = () => scheduleTone(context, master, recipe, scale, reduced);
      if (context.state === "running") {
        start();
      } else {
        const resumed = context.resume?.();
        if (preview) {
          // An explicit tap is the gesture the browser was waiting for:
          // schedule now, the context clock starts when it resumes.
          start();
        } else if (resumed && typeof resumed.then === "function") {
          // No gesture yet: only ring if the context wakes promptly, so a
          // stale alert never bursts out on a later click.
          resumed.then(() => {
            if (context.state === "running" && now() - at <= RESUME_GRACE_MS) start();
          }).catch(() => {});
        } else {
          return false;
        }
      }
      if (preview) lastPreviewAt = at;
      else lastAlertAt = at;
      return true;
    } catch {
      return false;
    }
  }

  return { play };
}

let sharedPlayer = null;

/** Play a notification tone through the shared player (throttled). */
export function playSynthTone(toneId, options) {
  if (!sharedPlayer) sharedPlayer = createTonePlayer();
  return sharedPlayer.play(toneId, options);
}

/** Preview a tone from an explicit tap (its own, shorter throttle). */
export function previewSynthTone(toneId) {
  return playSynthTone(toneId, { preview: true });
}
