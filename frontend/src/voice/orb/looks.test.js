/** الكرة: القواعد اللي بتخلّي شكلها يقول الحقيقة.
 *
 *  المشهد نفسه WebGL ومش بيتست هنا، لكن اللي بيتست هو اللي بيهم: إن الكرة بتنوّر وتتوهّج
 *  لما الصوت يوصل، وإنها بتميّز مين بيتكلم، وإن اللي غير متاح ما بيكسرش الشاشة.
 */
import { describe, expect, it } from "vitest";

import { approach, cameraRig, clamp01, clampSigned, dragDelta, fallbackFrame, orbLook, orbMode, SCENE_PALETTE } from "./looks";
import { SCENE_PALETTE as TOKEN_SCENE } from "./palette";
import { createLevelMeter, float32Level, pcm16Level } from "./levels";

function pcm16(samples) {
  const buffer = new ArrayBuffer(samples.length * 2);
  const view = new DataView(buffer);
  samples.forEach((value, index) => view.setInt16(index * 2, value, true));
  return buffer;
}

describe("orbMode", () => {
  it("says who is talking, not just that the call is live", () => {
    expect(orbMode({ state: "live", mic: 0.4, assistant: 0 })).toBe("listening");
    expect(orbMode({ state: "live", mic: 0, assistant: 0.5 })).toBe("speaking");
    expect(orbMode({ state: "live", mic: 0, assistant: 0 })).toBe("thinking");
  });

  it("keeps the assistant ahead of the mic when both are talking", () => {
    expect(orbMode({ state: "live", mic: 0.3, assistant: 0.6 })).toBe("speaking");
  });

  it("maps every failure state to the red look", () => {
    for (const state of ["failed", "refused", "unavailable", "not_found", "closed"]) {
      expect(orbMode({ state })).toBe("failed");
    }
  });

  it("treats opening and connecting as one state", () => {
    expect(orbMode({ state: "opening" })).toBe("opening");
    expect(orbMode({ state: "requesting" })).toBe("opening");
    expect(orbMode({ state: "connecting" })).toBe("opening");
  });
});

describe("orbLook", () => {
  it("lights the orb up when the assistant speaks", () => {
    const quiet = orbLook({ state: "live", assistant: 0 });
    const loud = orbLook({ state: "live", assistant: 0.9 });
    expect(loud.emissive).toBeGreaterThan(quiet.emissive);
    expect(loud.glow).toBeGreaterThan(quiet.glow);
    expect(loud.scale).toBeGreaterThan(quiet.scale);
    expect(loud.distortion).toBeGreaterThan(quiet.distortion);
  });

  it("changes colour between states so the screen is readable with no sound", () => {
    const listening = orbLook({ state: "live", mic: 0.5 });
    const thinking = orbLook({ state: "live" });
    const failed = orbLook({ state: "failed" });
    expect(listening.hue).not.toBe(thinking.hue);
    expect(failed.hue).toBeLessThan(30);
  });

  it("freezes motion when the user asked for reduced motion", () => {
    const look = orbLook({ state: "live", assistant: 1, reduced: true });
    expect(look.spin).toBe(0);
    expect(look.distortion).toBeLessThan(0.05);
  });

  it("never returns a value outside 0..1 for anything the shader clamps", () => {
    const look = orbLook({ state: "live", mic: 9, assistant: -4 });
    for (const key of ["emissive", "distortion", "glow"]) {
      expect(look[key]).toBeGreaterThanOrEqual(0);
      expect(look[key]).toBeLessThanOrEqual(1);
    }
  });
});

describe("level measurement", () => {
  it("reads silence as zero and full scale as one", () => {
    expect(pcm16Level(pcm16([0, 0, 0, 0]))).toBe(0);
    expect(pcm16Level(pcm16([32767, -32768, 32767, -32768]))).toBe(1);
  });

  it("rises with the voice instead of snapping between on and off", () => {
    const quiet = pcm16Level(pcm16([200, -200, 200, -200]));
    const loud = pcm16Level(pcm16([9000, -9000, 9000, -9000]));
    expect(quiet).toBeGreaterThan(0);
    expect(loud).toBeGreaterThan(quiet);
  });

  it("survives an empty or broken packet without throwing", () => {
    expect(pcm16Level(null)).toBe(0);
    expect(pcm16Level(new ArrayBuffer(0))).toBe(0);
    expect(float32Level([])).toBe(0);
    expect(float32Level([0.5, -0.5, 0.5, -0.5])).toBeGreaterThan(0);
  });

  it("drops back to zero when the sound stops", () => {
    const meter = createLevelMeter();
    meter.setAssistant(0.8, 1000);
    expect(meter.read(1050).assistant).toBeCloseTo(0.8);
    expect(meter.read(5000).assistant).toBe(0);
  });

  it("keeps the mic and the assistant apart", () => {
    const meter = createLevelMeter();
    meter.setMic(0.6, 1000);
    meter.setAssistant(0.1, 1000);
    const levels = meter.read(1010);
    expect(levels.mic).toBeCloseTo(0.6);
    expect(levels.assistant).toBeCloseTo(0.1);
  });
});

describe("approach", () => {
  it("moves part of the way and never overshoots", () => {
    expect(approach(0, 1, 0.25)).toBeCloseTo(0.25);
    expect(approach(0.9, 1, 1)).toBe(1);
    expect(approach(0, 1, 0)).toBe(0);
    expect(clamp01(3)).toBe(1);
    expect(clamp01(Number.NaN)).toBe(0);
  });
});

describe("cameraRig", () => {
  it("moves the camera with the pointer, so the whole page has depth", () => {
    const center = cameraRig({ pointerX: 0, pointerY: 0, energy: 0, time: 0 });
    const right = cameraRig({ pointerX: 1, pointerY: 0, energy: 0, time: 0 });
    const up = cameraRig({ pointerX: 0, pointerY: 1, energy: 0, time: 0 });
    expect(right.x).toBeGreaterThan(center.x);
    expect(up.y).toBeGreaterThan(center.y);
  });

  it("pushes in when the voice gets loud, and never inside the orb", () => {
    const quiet = cameraRig({ energy: 0 });
    const loud = cameraRig({ energy: 1 });
    expect(loud.z).toBeLessThan(quiet.z);
    expect(loud.z).toBeGreaterThan(2);
  });

  it("keeps a slow drift so the page is alive even in silence", () => {
    const a = cameraRig({ time: 0 });
    const b = cameraRig({ time: 6 });
    expect(a.x).not.toBe(b.x);
    expect(Math.abs(a.x)).toBeLessThan(0.2);
  });

  it("clamps wild pointers instead of flying out of the scene", () => {
    const wild = cameraRig({ pointerX: 40, pointerY: -40, energy: 5 });
    expect(wild.x).toBeLessThanOrEqual(1.6);
    expect(wild.y).toBeGreaterThan(-2);
    const broken = cameraRig({ pointerX: Number.NaN, pointerY: undefined, energy: Number.NaN });
    for (const key of ["x", "y", "z", "lookY"]) expect(Number.isFinite(broken[key])).toBe(true);
  });
});

describe("the page itself turns with the mouse", () => {
  it("dragging moves the camera far enough to feel like a 3D space", () => {
    const still = cameraRig({ dragX: 0, dragY: 0 });
    const dragged = cameraRig({ dragX: 1, dragY: 1 });
    expect(dragged.x - still.x).toBeGreaterThan(1);
    expect(dragged.y - still.y).toBeGreaterThan(0.6);
    // وبيقرّب شوية مع اللفة عشان الإحساس بالعمق
    expect(dragged.z).toBeLessThan(still.z);
  });

  it("the camera sits above the scene and looks down, so the floor and stars are in frame", () => {
    const rig = cameraRig({});
    expect(rig.y).toBeGreaterThan(0.3);
    // بتبصّ عند مستوى الكاميرا نفسه تقريباً (فوق مركز الكرة)، فالكرة تهبط تحت النص.
    expect(rig.lookY).toBeGreaterThan(0.4);
    expect(rig.lookY).toBeGreaterThan(rig.y * 0.8);
    // وأبعد من الأول، فالكرة أصغر في الكادر.
    expect(rig.z).toBeGreaterThan(7);
  });

  it("الخلفية بنّي دافي ثابت، مش لون حالة الكرة", () => {
    const hue = (hex) => {
      const n = parseInt(hex.slice(1), 16);
      const r = (n >> 16) / 255;
      const g = ((n >> 8) & 255) / 255;
      const b = (n & 255) / 255;
      const max = Math.max(r, g, b);
      const min = Math.min(r, g, b);
      const d = max - min;
      if (d === 0) return { h: 0, s: 0 };
      const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
      return { h: (h * 60 + 360) % 360, s: d / max };
    };
    // اللوحة بقت من توكنز theme.css: عيلة تيركواز (هوية 183–195)، مش بنّي دافي.
    for (const key of ["skyTop", "skyBottom", "floor"]) {
      const { h } = hue(SCENE_PALETTE[key]);
      expect(h).toBeGreaterThan(160);
      expect(h).toBeLessThan(210);
    }
    expect(SCENE_PALETTE.stars).toMatch(/^#[0-9a-f]{6}$/i);
    // ولا لون واحد بيتكتب بالإيد: كل قيمة هي نفس اللي في ./palette.js المحسوبة من theme.css.
    expect(SCENE_PALETTE).toEqual(TOKEN_SCENE);
  });

  it("a full drag across the screen is one full turn, and it never spins past the limit", () => {
    let drag = { x: 0, y: 0 };
    drag = dragDelta({ dx: 300, dy: 0, width: 1000, height: 800, current: drag });
    expect(drag.x).toBeGreaterThan(0.5);
    expect(drag.x).toBeLessThan(1);
    drag = dragDelta({ dx: 9000, dy: 0, width: 1000, height: 800, current: drag });
    expect(drag.x).toBe(1);
  });

  it("dragDelta survives broken input instead of producing NaN angles", () => {
    const out = dragDelta({ dx: Number.NaN, dy: undefined, width: 0, height: 0, current: null });
    expect(Number.isFinite(out.x)).toBe(true);
    expect(Number.isFinite(out.y)).toBe(true);
    expect(clampSigned(-9)).toBe(-1);
    expect(clampSigned(9)).toBe(1);
  });
});

describe("الرد على الصوت مش رفاهية بصرية", () => {
  it("البديل من غير WebGL بيتحرك مع الصوت", () => {
    const rest = fallbackFrame({ look: { glow: 0.35 }, levels: { mic: 0, assistant: 0 } });
    const loud = fallbackFrame({ look: { glow: 0.35 }, levels: { mic: 0.9, assistant: 0 } });
    expect(loud.scale).toBeGreaterThan(rest.scale + 0.1);
    expect(loud.glow).toBeGreaterThan(rest.glow);
    expect(loud.opacity).toBeGreaterThan(rest.opacity);
    expect(loud.halo).toBeGreaterThan(0.5);
  });

  it("صوت المساعد بيتفرّق عن صوت المتصل", () => {
    expect(fallbackFrame({ levels: { mic: 0.1, assistant: 0.8 } }).speaking).toBe(true);
    expect(fallbackFrame({ levels: { mic: 0.8, assistant: 0.1 } }).speaking).toBe(false);
  });

  it("السكوت بيرجّع الشكل لسكونه", () => {
    const rest = fallbackFrame({ levels: { mic: 0, assistant: 0 } });
    expect(rest.scale).toBe(1);
    expect(rest.halo).toBe(0);
  });

  it("تقليل الحركة بيوقف الدوران والتشويه ويسيب الاستجابة للصوت", () => {
    const quiet = orbLook({ state: "live", mic: 0, reduced: true });
    const loud = orbLook({ state: "live", mic: 1, reduced: true });
    expect(loud.spin).toBe(0);
    expect(loud.distortion).toBeLessThan(0.05);
    expect(loud.scale).toBeGreaterThan(quiet.scale);
    expect(loud.glow).toBeGreaterThan(quiet.glow);
  });
});
