// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cappedDpr, startCanvasLoop, MAX_CANVAS_DPR } from './canvasMotion';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('canvasMotion', () => {
  it('caps DPR for decorative canvases', () => {
    vi.stubGlobal('devicePixelRatio', 3);
    expect(cappedDpr()).toBe(MAX_CANVAS_DPR);
    vi.stubGlobal('devicePixelRatio', 1);
    expect(cappedDpr()).toBe(1);
  });

  it('reduced motion draws one static frame and never schedules rAF', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    const raf = vi.fn();
    vi.stubGlobal('requestAnimationFrame', raf);
    const draw = vi.fn();
    const stop = startCanvasLoop(document.createElement('canvas'), draw);
    expect(draw).toHaveBeenCalledTimes(1);
    expect(raf).not.toHaveBeenCalled();
    stop();
  });

  it('pauses offscreen / hidden and resumes on return', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }));
    let ioCallback;
    vi.stubGlobal('IntersectionObserver', class {
      constructor(cb) { ioCallback = cb; }
      observe() {}
      disconnect() {}
    });
    const frames = [];
    vi.stubGlobal('requestAnimationFrame', (cb) => frames.push(cb));
    vi.stubGlobal('cancelAnimationFrame', () => {});
    const draw = vi.fn();
    const stop = startCanvasLoop(document.createElement('canvas'), draw);
    expect(frames).toHaveLength(1);
    frames.shift()(); // one frame -> schedules next
    expect(draw).toHaveBeenCalledTimes(1);
    expect(frames).toHaveLength(1);
    ioCallback([{ isIntersecting: false }]); // scrolled away: cancel, no new frame
    frames.shift()(); // the already-queued callback is cancelled in a real browser; simulate drain
    ioCallback([{ isIntersecting: true }]); // back on screen: loop resumes
    expect(frames.length).toBeGreaterThan(0);
    stop();
  });
});
