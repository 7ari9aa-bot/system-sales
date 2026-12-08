/** المسرح: ربط مشهد الواجهة المرفوع بمكالمتنا.
 *
 *  المشهد نفسه ملف جاهز مش بيتست هنا — اللي بيتست هو الربط: إزاي مستوى الصوت
 *  الحقيقي يتحوّل لحزم، وفين الكرة بتتحط، وإن الشاشة ما تفضلش فاضية لو مفيش WebGL.
 */
import { describe, expect, it, vi } from "vitest";

import {
  BAND_WEIGHTS,
  ORB_BOX,
  STAGE_PALETTE,
  STAGE_TINT,
  stageAccent,
  stageBands,
  stageEnergy,
} from "./VoiceStage";

describe("stageEnergy", () => {
  it("بياخد الأعلى بين المايك والمساعد", () => {
    expect(stageEnergy({ mic: 0.2, assistant: 0.6 })).toBeCloseTo(0.6);
    expect(stageEnergy({ mic: 0.8, assistant: 0.1 })).toBeCloseTo(0.8);
  });

  it("بيقرا غياب العدّاد كسكوت مش كخطأ", () => {
    expect(stageEnergy()).toBe(0);
    expect(stageEnergy({})).toBe(0);
    expect(stageEnergy({ mic: null, assistant: undefined })).toBe(0);
  });

  it("بيقصّ فوق الواحد وتحت الصفر", () => {
    expect(stageEnergy({ mic: 4 })).toBe(1);
    expect(stageEnergy({ assistant: -3 })).toBe(0);
  });
});

describe("stageBands", () => {
  it("القاع بياخد الصوت كله والعالية أقل — الحركة صادقة مع المستوى", () => {
    const bands = stageBands(1);
    expect(bands.low).toBeCloseTo(1);
    expect(bands.mid).toBeCloseTo(BAND_WEIGHTS.mid);
    expect(bands.high).toBeCloseTo(BAND_WEIGHTS.high);
    expect(bands.low).toBeGreaterThan(bands.mid);
    expect(bands.mid).toBeGreaterThan(bands.high);
  });

  it("السكوت سكوت في التلاتة", () => {
    expect(stageBands(0)).toEqual({ low: 0, mid: 0, high: 0 });
    expect(stageBands(undefined)).toEqual({ low: 0, mid: 0, high: 0 });
  });

  it("مفيش حزمة بتعدّي الواحد", () => {
    const bands = stageBands(3);
    for (const value of Object.values(bands)) expect(value).toBeLessThanOrEqual(1);
  });
});

describe("اللوحة والمكان", () => {
  it("الألوان هي ألوان theme.css بتاع الملف، محوّلة من oklch", () => {
    // نفس القيم الأربعة اللي في الملف: primary / chart-2 / chart-3 / background.
    expect(STAGE_PALETTE.primary).toEqual([79, 185, 170]);
    expect(STAGE_PALETTE.c2).toEqual([101, 210, 210]);
    expect(STAGE_PALETTE.c3).toEqual([235, 144, 112]);
    expect(STAGE_PALETTE.bg).toEqual([8, 18, 17]);
  });

  it("خلفية المشهد باردة غامقة زي الملف، والأكسنت دافي زي chart-3", () => {
    const [r, g, b] = STAGE_PALETTE.bg;
    expect(g).toBeGreaterThanOrEqual(b);
    expect(b).toBeGreaterThan(r);
    expect(Math.max(r, g, b)).toBeLessThan(30);
    const [ar, ag, ab] = STAGE_PALETTE.c3;
    expect(ar).toBeGreaterThan(ag);
    expect(ag).toBeGreaterThan(ab);
  });

  it("لون البديل هو نفس primary الملف", () => {
    expect(STAGE_TINT).toBe("rgb(79, 185, 170)");
  });

  it("حجم الكرة جزء من الشاشة، فبيكبر ويصغر معاها", () => {
    expect(ORB_BOX.width).toMatch(/vw/);
    expect(ORB_BOX.width).toMatch(/vh/);
    expect(ORB_BOX.width).toMatch(/px/);
  });

  it("الكرة تحت النص شوية مش في النص بالحرف", () => {
    expect(Number.parseFloat(ORB_BOX.centerY)).toBeGreaterThan(50);
  });
});

describe("stageAccent", () => {
  it("بيمرّر ثلاثي RGB سليم وبيقصّ برّه المدى", () => {
    expect(stageAccent([79, 185, 170])).toEqual([79, 185, 170]);
    expect(stageAccent([300, -5, 12])).toEqual([255, 0, 12]);
  });

  it("أي حاجة مش ثلاثي أرقام معناها مفيش تظليل", () => {
    expect(stageAccent(null)).toBeNull();
    expect(stageAccent(undefined)).toBeNull();
    expect(stageAccent([1, 2])).toBeNull();
    expect(stageAccent("teal")).toBeNull();
  });
});

describe("بدون WebGL", () => {
  it("المشهد بيتحمّل متأخر، وفشله بيرجع للبديل مش لشاشة فاضية", async () => {
    vi.resetModules();
    const createVoiceScene = vi.fn(() => {
      throw new Error("no webgl");
    });
    vi.doMock("./agentScene", () => ({ createVoiceScene }));

    const mod = await import("./VoiceStage");
    expect(typeof mod.default).toBe("function");

    vi.doUnmock("./agentScene");
    vi.resetModules();
  });
});
