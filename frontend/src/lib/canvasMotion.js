// Decorative-canvas motion budget, shared by the marketing canvases:
// - devicePixelRatio capped (a 3x phone was painting 9x the pixels for a
//   background blur of dots),
// - the rAF loop pauses while the canvas is offscreen or the tab hidden
//   (both canvases used to run for the whole session, even scrolled past),
// - prefers-reduced-motion gets one static frame, no loop at all.
export const MAX_CANVAS_DPR = 1.5;

export function cappedDpr() {
  return Math.min(window.devicePixelRatio || 1, MAX_CANVAS_DPR);
}

export function prefersReducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/**
 * Run `draw` on rAF only while `canvas` is on screen and the tab visible.
 * Returns a stop function. With reduced motion, draws exactly one frame.
 */
export function startCanvasLoop(canvas, draw) {
  if (prefersReducedMotion()) {
    draw();
    return () => {};
  }
  let raf = null;
  let onScreen = true;
  const tick = () => {
    raf = null;
    draw();
    schedule();
  };
  const schedule = () => {
    if (raf === null && onScreen && !document.hidden) raf = requestAnimationFrame(tick);
  };
  const pause = () => {
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
  };
  const onVisibility = () => (document.hidden ? pause() : schedule());
  document.addEventListener('visibilitychange', onVisibility);
  let observer = null;
  if (typeof IntersectionObserver !== 'undefined') {
    observer = new IntersectionObserver(([entry]) => {
      onScreen = entry.isIntersecting;
      if (onScreen) schedule();
      else pause();
    });
    observer.observe(canvas);
  }
  schedule();
  return () => {
    pause();
    document.removeEventListener('visibilitychange', onVisibility);
    observer?.disconnect();
  };
}
