/** مسرح المكالمة: المشهد ثلاثي الأبعاد اللي جا من كود الواجهة المرفوع.
 *
 *  الفصل عن `VoiceScreen` مقصود: الشاشة مسؤولة عن الحالة والنصوص والأزرار، والمسرح
 *  مسؤول عن البكسل. المشهد نفسه (`agentScene.ts`) ملف جاهز مش بيخص المشروع، فالتعديل
 *  فيه بيبقى صعب — عشان كده كل ربط بيتنا (المستويات، المؤشر، مكان الكرة، البديل)
 *  عايش هنا.
 *
 *  المستوى اللي عندنا رقم واحد لكل قناة (مايك / مساعد) من العدّاد الحقيقي، والمشهد
 *  عايز ثلاث حزم. الحزم مش مقاسة بتحليل ترددات — مش موجود في مسارنا — فبتتشتق من
 *  نفس المستوى بأوزان ثابتة: الحركة بتفضل صادقة مع الصوت، والتفريق بين الترددات
 *  تقريب بصري مش قياس.
 */
import React from "react";

import VoiceOrb from "../orb/VoiceOrb";

/** ألوان الملف المرفوع نفسه، من `theme.css` بتاعه بعد تحويل oklch لـRGB.
 *
 *  المشهد بيرسم خلفيته وكورته من الأربعة دول، فالمطلوب إن الشاشة تطلع بنفس ألوان
 *  الـzip مش بلوحة المشروع القديمة:
 *  primary   oklch(0.72 0.1 183)   → (79, 185, 170)
 *  chart-2   oklch(0.8 0.1 195)    → (101, 210, 210)
 *  chart-3   oklch(0.74 0.12 40)   → (235, 144, 112)
 *  background oklch(0.17 0.015 190) → (8, 18, 17)
 */
export const STAGE_PALETTE = {
  primary: [79, 185, 170],
  c2: [101, 210, 210],
  c3: [235, 144, 112],
  bg: [8, 18, 17],
};

/** لون البديل (لما مفيش WebGL) بياخد نفس لون الملف الأساسي بدل لون المشهد القديم. */
export const STAGE_TINT = `rgb(${STAGE_PALETTE.primary.join(", ")})`;

/** أوزان الحزم من المستوى الواحد: القاع بياخد الصوت كله، والعالية أقل. */
export const BAND_WEIGHTS = { low: 1, mid: 0.72, high: 0.45 };

/** مستوى المشهد من قراءة العدّاد: الأعلى بين المايك والمساعد، لأنه اللي بيتكلم. */
export function stageEnergy(levels = {}) {
  const mic = Number(levels?.mic) || 0;
  const assistant = Number(levels?.assistant) || 0;
  return Math.max(0, Math.min(1, Math.max(mic, assistant)));
}

export function stageBands(energy, weights = BAND_WEIGHTS) {
  const value = Math.max(0, Math.min(1, Number(energy) || 0));
  return {
    low: Math.min(1, value * weights.low),
    mid: Math.min(1, value * weights.mid),
    high: Math.min(1, value * weights.high),
  };
}

/** مكان الكرة على الشاشة، كجزء من العرض/الارتفاع.
 *
 *  نفس المكان اللي اتوافق عليه بصريًا: الكرة في النص مايلة لتحت شوية، وحجمها جزء
 *  من الشاشة مش رقم ثابت — عشان تفضل معقولة على الموبايل والشاشة الكبيرة.
 */
export const ORB_BOX = {
  // المشهد بيرسم الكرة بقطر = ٦٠٪ من صندوق المرساة، فالصندوق ده أوسع من الكرة
  // نفسها. المقاس ده بيرجّع الكرة لنفس اللي اتوافق عليه بصريًا (~٣٥٠ بكسل على
  // شاشة ١٣٦٦) بدل ما تطلع صغيرة لأن ارتفاع الشاشة حدّ الصندوق.
  width: "min(72vw, 76vh, 640px)",
  centerY: "54%",
};

/** الكرة وهي صغيرة فوق الكروت (المساعد البصري): نفس المرساة، مقاس ومكان
 *  تانيين، والانتقال بينهم CSS على المرساة نفسها — المشهد بيقرأ المرساة
 *  كل فريم، فالكرة بتتحرك بسلاسة. المرساة دي بتحرّك وحدة الكرة بس؛
 *  المحيط (نجوم/توهج/قرص) طبقة مستقلة بحجم الشاشة في agentScene، فمش
 *  بيصغر معاها — ده كان طلب حامد بالحرف. */
export const ORB_BOX_COMPACT = {
  // Slightly smaller and higher than the wide-card era: the portrait cards
  // below need the vertical room, and the search pill must clear the orb.
  width: "min(34vw, 33vh, 300px)",
  centerY: "19.5%",
};

/** لون تظليل المحيط من الـdeck المركّز: ثلاثي RGB سليم أو لا شيء. */
export function stageAccent(accent) {
  if (!Array.isArray(accent) || accent.length !== 3) return null;
  const rgb = accent.map((v) => Math.max(0, Math.min(255, Number(v) || 0)));
  return rgb;
}

export default function VoiceStage({
  state = "idle",
  meter = null,
  onTap = null,
  className = "",
  compact = false,
  accent = null,
  focusNonce = 0,
}) {
  const hostRef = React.useRef(null);
  const canvasRef = React.useRef(null);
  const anchorRef = React.useRef(null);
  const pulseRef = React.useRef(0);
  const accentRef = React.useRef(null);
  accentRef.current = stageAccent(accent);
  const [failed, setFailed] = React.useState(false);

  // الكارت المركّز اتغيّر (أو المساعد ركّز على كارت): الكرة تنبض مرة
  // واحدة كأنها بصّت عليه، من غير ما ده يلمس المكالمة.
  const focusSeenRef = React.useRef(focusNonce);
  React.useEffect(() => {
    if (focusNonce !== focusSeenRef.current) {
      focusSeenRef.current = focusNonce;
      if (focusNonce) pulseRef.current = Math.max(pulseRef.current, 0.85);
    }
  }, [focusNonce]);

  const tap = React.useCallback(() => {
    pulseRef.current = 1;
    onTap?.();
  }, [onTap]);

  React.useEffect(() => {
    const host = hostRef.current;
    const canvas = canvasRef.current;
    const anchorEl = anchorRef.current;
    if (!host || !canvas || !anchorEl || failed) return undefined;

    let disposed = false;
    let scene = null;

    // الأرقام اللي بتتنعّم بين الفريمات؛ المشهد بيقرأها كل فريم ومش بيعيد رسم React.
    let level = 0;
    let low = 0;
    let mid = 0;
    let high = 0;
    let pulse = 0;
    let hover = 0;
    const pointer = { x: -9999, y: -9999 };

    const onMove = (event) => {
      pointer.x = event.clientX;
      pointer.y = event.clientY;
    };
    const onLeave = () => {
      pointer.x = -9999;
      pointer.y = -9999;
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("pointerdown", onMove, { passive: true });
    document.addEventListener("pointerleave", onLeave);

    let reduce = null;
    try {
      reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)") ?? null;
    } catch {
      reduce = null;
    }

    const read = () => {
      const energy = stageEnergy(meter?.read?.() ?? {});
      const bands = stageBands(energy);
      // الطلوع سريع والنزول بطيء: الصوت بيبان فورًا والسكوت بيرتاح.
      level += (energy - level) * (energy > level ? 0.35 : 0.1);
      low += (bands.low - low) * 0.25;
      mid += (bands.mid - mid) * 0.25;
      high += (bands.high - high) * 0.25;
      pulse = Math.max(pulse, pulseRef.current);
      pulseRef.current = 0;
      pulse *= 0.93;

      const box = canvas.getBoundingClientRect();
      const rect = anchorEl.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const radius = Math.max(1, rect.width * 0.3);
      const dx = pointer.x - cx;
      const dy = pointer.y - cy;
      const dist = Math.hypot(dx, dy) || 1;
      const near = Math.max(0, Math.min(1, 1 - (dist - radius) / (radius * 1.5)));
      hover += (near - hover) * 0.1;
      const onScreen = pointer.x > -9000;

      return {
        level,
        low,
        mid,
        high,
        pulse,
        hover,
        hoverX: dx / dist,
        hoverY: -dy / dist,
        tiltX: onScreen && box.width ? (pointer.x / box.width) * 2 - 1 : 0,
        tiltY: onScreen && box.height ? (pointer.y / box.height) * 2 - 1 : 0,
        anchorX: cx - box.left,
        anchorY: cy - box.top,
        anchorSize: rect.width,
        calm: Boolean(reduce?.matches),
        accent: accentRef.current,
      };
    };

    // three بيتحمّل مع شاشة المكالمة، مش مع الصفحة كلها.
    import("./agentScene")
      .then(({ createVoiceScene }) => {
        if (disposed) return;
        try {
          scene = createVoiceScene(canvas, STAGE_PALETTE, read);
        } catch {
          setFailed(true);
          return;
        }
        // المشهد بيدير حلقة الرسم بتاعته وبيقرأ `read` كل فريم، فمفيش حلقة تانية هنا.
      })
      .catch(() => {
        // مفيش three أو مفيش WebGL: البديل بيرسم نفس الحالة من غير GPU.
        if (!disposed) setFailed(true);
      });

    return () => {
      disposed = true;
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerdown", onMove);
      document.removeEventListener("pointerleave", onLeave);
      scene?.dispose?.();
      scene = null;
    };
  }, [failed, meter]);

  if (failed) {
    // نفس البديل المستخدم قبل كده: بيقرا العدّاد الحقيقي وبيتحرك مع الصوت.
    // وهو صغير (الكروت مفتوحة) بيتحبس في نفس صندوق المرساة المصغّر.
    if (compact) {
      return (
        <div
          data-testid="voice-stage-compact-fallback"
          className="absolute left-1/2 -translate-x-1/2 -translate-y-1/2 transition-[width,top] duration-700 ease-out motion-reduce:transition-none"
          style={{ width: ORB_BOX_COMPACT.width, height: ORB_BOX_COMPACT.width, top: ORB_BOX_COMPACT.centerY }}
        >
          <VoiceOrb state={state} meter={meter} className="h-full w-full" forceFallback tint={STAGE_TINT} />
        </div>
      );
    }
    return (
      <VoiceOrb
        state={state}
        meter={meter}
        className={className}
        forceFallback
        tint={STAGE_TINT}
      />
    );
  }

  const box = compact ? ORB_BOX_COMPACT : ORB_BOX;

  return (
    <div
      ref={hostRef}
      data-testid="voice-stage"
      data-state={state}
      className={className || "absolute inset-0"}
      onPointerDown={tap}
    >
      <canvas
        ref={canvasRef}
        aria-hidden="true"
        className="absolute inset-0 h-full w-full"
      />
      <div
        ref={anchorRef}
        aria-hidden="true"
        data-testid="voice-stage-anchor"
        data-compact={compact ? "true" : "false"}
        className="pointer-events-none absolute left-1/2 -translate-x-1/2 -translate-y-1/2 transition-[width,height,top] duration-700 ease-out motion-reduce:transition-none"
        style={{ width: box.width, height: box.width, top: box.centerY }}
      />
    </div>
  );
}
