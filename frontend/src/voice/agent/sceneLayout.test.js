/** Scene layering contract: the environment is viewport-sized and the
 *  orb unit alone follows the anchor. Regression guard for HAMED's
 *  report that opening the decks shrank the whole environment and left
 *  the rest of the screen dead. */
import { describe, expect, it } from "vitest";

import { ambientLayout, orbScale, rippleReach, WORLD_HEIGHT } from "./sceneLayout";

describe("ambientLayout", () => {
  it("takes no anchor input: same viewport, same environment, deck or not", () => {
    // The function signature is the guarantee — there is no anchor
    // parameter for a future edit to wire the shrink back through.
    expect(ambientLayout.length).toBe(2);
    expect(ambientLayout(1920, 1080)).toEqual(ambientLayout(1920, 1080));
  });

  it("glow covers the viewport instead of hugging the orb", () => {
    const amb = ambientLayout(1920, 1080);
    expect(amb.centerX).toBe(960);
    expect(amb.centerY).toBeCloseTo(1080 * 0.54);
    // Radius reaches past the corners' neighbourhood, far beyond the
    // compact orb box (320px) that used to size it.
    expect(amb.glowRadiusPx).toBeGreaterThan(1000);
  });

  it("star field half-extents span the whole screen on desktop and phone", () => {
    const desktop = ambientLayout(1920, 1080);
    expect(desktop.halfH).toBeCloseTo(WORLD_HEIGHT / 2);
    expect(desktop.halfW).toBeCloseTo((WORLD_HEIGHT / 2) * (1920 / 1080));
    const phone = ambientLayout(390, 844);
    expect(phone.halfW).toBeCloseTo((WORLD_HEIGHT / 2) * (390 / 844));
    expect(phone.halfH).toBeCloseTo(WORLD_HEIGHT / 2);
  });

  it("disc still fills a portrait phone vertically", () => {
    const phone = ambientLayout(390, 844);
    // Disc particles reach r=6.5 local units.
    expect(6.5 * phone.discScale).toBeGreaterThan(phone.halfH * 0.8);
    const desktop = ambientLayout(1920, 1080);
    expect(6.5 * desktop.discScale).toBeGreaterThan(desktop.halfW);
  });
});

describe("orbScale", () => {
  it("shrinks with the anchor — this is the only thing that shrinks", () => {
    const full = orbScale(640, 1080);
    const compact = orbScale(320, 1080);
    expect(compact).toBeCloseTo(full / 2);
    expect(full).toBeGreaterThan(0);
  });
});

describe("rippleReach", () => {
  it("compensates the compact orb so voice ripples still wash wide", () => {
    expect(rippleReach(320, 1080)).toBeGreaterThan(rippleReach(640, 1080));
    expect(rippleReach(640, 1080)).toBeGreaterThanOrEqual(1);
    expect(rippleReach(40, 1080)).toBeLessThanOrEqual(1.9);
  });
});
