/** الكرة ثلاثية الأبعاد ككومبوننت React.
 *
 *  المسؤولية هنا هي العمر فقط: تعمل المشهد لما تفتح، تقرأ الصوت كل فريم، وتقفله لما تقفل.
 *  القرارات البصرية كلها في looks.js، والرسم في voiceOrbScene.js — والاتنين بيتستوا لوحدهم.
 *
 *  المشهد بيتعمل مرة واحدة لكل مكالمة. الحالة بتوصل من `stateRef` جوه حلقة الرسم، مش
 *  كاعتماد في useEffect — وإلا كان كل تغيير حالة هيدمّر المشهد ويبنيه من أول وجديد.
 */
import React from "react";
import { dragDelta, fallbackFrame, orbLook } from "./looks";

/** هل المتصفح يقدر يرسم WebGL فعلاً؟ في jsdom (الاختبارات) الجواب لا، فبنقع على بديل CSS. */
export function supportsWebgl(doc = typeof document !== "undefined" ? document : undefined) {
  if (!doc?.createElement) return false;
  try {
    const canvas = doc.createElement("canvas");
    const context =
      canvas.getContext("webgl2") || canvas.getContext("webgl") || canvas.getContext("experimental-webgl");
    return Boolean(context);
  } catch {
    return false;
  }
}

export function prefersReducedMotion(win = typeof window !== "undefined" ? window : undefined) {
  try {
    return Boolean(win?.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  } catch {
    return false;
  }
}

/** بديل لما WebGL مش متاح: نفس اللون، وبيتحرك مع الصوت الحقيقي من غير GPU.
 *
 *  كان ثابت بالكامل (نفس الحجم ونفس الإضاءة مهما اتكلم المتصل)، فالجهاز اللي مفيهوش
 *  WebGL كان بيشوف دايرة ميتة. دلوقتي بيقرا نفس العدّاد كل فريم ويكتب الستايل
 *  مباشرة — من غير setState، عشان ٢٠ قراءة في الثانية ما تعيدش رسم الشجرة.
 */
function OrbFallback({ look, meter, tint = "" }) {
  // `tint` بييجي من المسرح اللي بيستخدم ألوان ملف الواجهة المرفوع؛ من غيره اللون
  // القديم بتاع المشهد الدافي زي ما هو.
  const color = tint || `hsl(${look.hue} 72% 55%)`;
  const ref = React.useRef(null);
  const ringRef = React.useRef(null);

  React.useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    // Idle circle (sidebar dock, no live meter): static paint. A 60fps
    // rAF loop rewriting a 150px-blur box-shadow every frame taxed the
    // whole dashboard's control feel even with no call running
    // (HAMED 2026-12-25: التحكم تقيل). Animate only with a real meter.
    if (!meter?.read) return undefined;
    if (typeof requestAnimationFrame !== "function") return undefined;
    let raf = 0;
    let alive = true;
    let lastPaint = 0;
    let lastKey = "";
    const step = (now = 0) => {
      if (!alive) return;
      raf = requestAnimationFrame(step);
      // ~30fps is plenty for a glow; skip hidden tabs entirely.
      if (now - lastPaint < 33 || (typeof document !== "undefined" && document.hidden)) return;
      lastPaint = now;
      const levels = meter.read() ?? { mic: 0, assistant: 0 };
      const frame = fallbackFrame({ look, levels });
      // Quantised key: identical frames write no style at all, so a
      // silent call costs no repaint.
      const key = `${frame.scale.toFixed(2)}|${frame.opacity.toFixed(2)}|${frame.glow.toFixed(2)}|${frame.halo.toFixed(2)}|${frame.speaking}`;
      if (key === lastKey) return;
      lastKey = key;
      node.style.transform = `scale(${frame.scale.toFixed(3)})`;
      node.style.opacity = frame.opacity.toFixed(3);
      node.style.boxShadow = `0 0 ${(60 + frame.glow * 90).toFixed(0)}px ${(12 + frame.halo * 28).toFixed(0)}px ${color}${frame.speaking ? "88" : "55"}`;
      node.dataset.energy = frame.halo.toFixed(2);
      // الحلقة اللي بتطلع من الكرة مع قمم الصوت — نفس حلقات الـripples اللي
      // المشهد الثلاثي بيرسمها حوالين الكرة الكبيرة: بتكبر وتوضح لما حد يتكلم.
      const ring = ringRef.current;
      if (ring) {
        ring.style.transform = `scale(${(1 + frame.halo * 0.28).toFixed(3)})`;
        ring.style.opacity = (0.25 + frame.halo * 0.55).toFixed(2);
      }
    };
    raf = requestAnimationFrame(step);
    return () => {
      alive = false;
      if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(raf);
    };
  }, [look, meter, color]);

  return (
    <div
      data-testid="voice-orb-fallback"
      data-mode={look.mode}
      aria-hidden
      className="relative grid h-full w-full place-items-center"
    >
      <div
        ref={ringRef}
        data-testid="voice-orb-halo-ring"
        aria-hidden
        className="pointer-events-none absolute inset-[4%] rounded-full border"
        style={{ borderColor: color, opacity: 0.25 }}
      />
      <div
        ref={ref}
        data-testid="voice-orb-fallback-core"
        className="h-[76%] w-[76%] rounded-full"
        style={{
          background: `radial-gradient(circle at 35% 30%, ${color}, rgba(22,13,8,0.35) 72%)`,
          boxShadow: `0 0 90px 20px ${color}55`,
          opacity: 0.5 + look.glow * 0.5,
        }}
      />
    </div>
  );
}

export default function VoiceOrb({
  state = "idle",
  meter = null,
  className = "",
  forceFallback = false,
  tint = "",
}) {
  const hostRef = React.useRef(null);
  const canvasRef = React.useRef(null);
  const stateRef = React.useRef(state);
  stateRef.current = state;

  const [webgl, setWebgl] = React.useState(() => !forceFallback && supportsWebgl());
  const reduced = React.useMemo(() => prefersReducedMotion(), []);
  const staticLook = React.useMemo(() => orbLook({ state, reduced }), [state, reduced]);

  React.useEffect(() => {
    if (!webgl) return undefined;
    const host = hostRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas) return undefined;

    let scene = null;
    let raf = 0;
    let last = 0;
    let alive = true;
    let detach = () => {};

    // الاستيراد متأخر عن قصد: three بيتحمّل مع شاشة المكالمة، مش مع الصفحة كلها.
    import("./voiceOrbScene")
      .then(({ createOrbScene }) => {
        if (!alive) return;
        const rect = host.getBoundingClientRect();
        scene = createOrbScene({
          canvas,
          width: rect.width || 320,
          height: rect.height || 320,
          reducedMotion: reduced,
        });

        const step = (now) => {
          if (!alive) return;
          const delta = last ? (now - last) / 1000 : 0;
          last = now;
          const levels = meter?.read?.() ?? { mic: 0, assistant: 0 };
          const live = orbLook({
            state: stateRef.current,
            mic: levels.mic,
            assistant: levels.assistant,
            reduced,
          });
          scene.setTarget({
            hue: live.hue,
            energy: live.emissive,
            distortion: live.distortion,
            spin: live.spin,
            scale: live.scale,
            glow: live.glow,
          });
          scene.frame(delta);
          raf = requestAnimationFrame(step);
        };
        raf = requestAnimationFrame(step);

        const onResize = () => {
          const box = host.getBoundingClientRect();
          scene?.resize(box.width || 320, box.height || 320);
        };
        // الماوس بيأثر على المشهد من أي مكان في الصفحة، مش على الكانفس بس:
        // التحريك بيلف الكاميرا (parallax)، والسحب بيلفها أكتر ويفضل ماسك لفة لحد ما تسيب.
        let dragging = false;
        let anchor = { x: 0, y: 0 };
        let drag = { x: 0, y: 0 };

        const onPointer = (event) => {
          const box = host.getBoundingClientRect();
          scene?.setPointer(
            ((event.clientX - box.left) / Math.max(1, box.width)) * 2 - 1,
            ((event.clientY - box.top) / Math.max(1, box.height)) * 2 - 1
          );
          if (!dragging) return;
          drag = dragDelta({
            dx: event.clientX - anchor.x,
            dy: event.clientY - anchor.y,
            width: box.width,
            height: box.height,
            current: drag,
          });
          anchor = { x: event.clientX, y: event.clientY };
          scene?.setDrag(drag.x, drag.y);
        };
        const onDown = (event) => {
          dragging = true;
          anchor = { x: event.clientX, y: event.clientY };
        };
        const onUp = () => {
          dragging = false;
          drag = { x: 0, y: 0 };
          scene?.releaseDrag();
        };

        window.addEventListener("resize", onResize);
        window.addEventListener("pointermove", onPointer);
        window.addEventListener("pointerdown", onDown);
        window.addEventListener("pointerup", onUp);
        window.addEventListener("pointercancel", onUp);
        detach = () => {
          window.removeEventListener("resize", onResize);
          window.removeEventListener("pointermove", onPointer);
          window.removeEventListener("pointerdown", onDown);
          window.removeEventListener("pointerup", onUp);
          window.removeEventListener("pointercancel", onUp);
        };
      })
      .catch(() => {
        // مشكلة في تحميل three أو في سياق WebGL: بنقع على البديل بدل شاشة فاضية.
        if (alive) setWebgl(false);
      });

    return () => {
      alive = false;
      cancelAnimationFrame(raf);
      detach();
      scene?.dispose();
      scene = null;
    };
  }, [webgl, meter, reduced]);

  return (
    // `relative` قبل `className` كان بيغلب `absolute inset-0` اللي الشاشة بتبعته (نفس الخصيصة،
    // والكسب للّي في الـCSS مش لترتيب الكلاس)، فالكرة كانت تقع في التدفق العادي كشريط
    // ارتفاعه ارتفاع الكانفس الافتراضي (١٥٠ بكسل) فوق الشاشة، والباقي أسود فاضي.
    <div ref={hostRef} className={className || "relative h-full w-full"} data-testid="voice-orb" data-mode={staticLook.mode}>
      {webgl ? (
        <canvas ref={canvasRef} className="h-full w-full" aria-hidden />
      ) : (
        <OrbFallback look={staticLook} meter={meter} tint={tint} />
      )}
    </div>
  );
}
