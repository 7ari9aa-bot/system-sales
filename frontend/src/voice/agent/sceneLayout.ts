/**
 * Scene layering contract for the full-screen voice stage.
 *
 * Two layers, deliberately decoupled:
 *  - AMBIENT (backdrop glow/nebula, star field, swirling disc, edge rim):
 *    sized and placed from the VIEWPORT only. It never reads the orb
 *    anchor, so opening the visual decks cannot shrink the environment —
 *    the stars keep covering the whole screen while the orb gets small.
 *  - ORB UNIT (blob, wireframe shell, orbits/moons, close particle shell,
 *    ripples): sized and placed from the page's orb anchor, so it alone
 *    shrinks and rises when a deck opens.
 *
 * Pure functions, no three.js, so the contract is unit-testable.
 */

/** Camera: fov 35 at z=10 (see agentScene). World height at z=0. */
export const WORLD_HEIGHT = 2 * 10 * Math.tan((17.5 * Math.PI) / 180)

export type AmbientLayout = {
  /** Backdrop glow centre, CSS px from canvas top-left. Fixed. */
  centerX: number
  centerY: number
  /** Backdrop glow radius, CSS px. Viewport-derived, anchor-free. */
  glowRadiusPx: number
  /** World-space half extents of the viewport at z=0. */
  halfW: number
  halfH: number
  /** Scale for the ambient swirling disc (world units). */
  discScale: number
  /** Disc centre height in world units (fixed, slightly below centre). */
  discY: number
}

/**
 * Ambient placement from viewport size alone. There is intentionally no
 * anchor parameter: nothing in the environment may depend on where the
 * orb currently sits or how big it is.
 */
export function ambientLayout(width: number, height: number): AmbientLayout {
  const w = Math.max(1, width)
  const h = Math.max(1, height)
  const halfH = WORLD_HEIGHT / 2
  const halfW = halfH * (w / h)
  return {
    centerX: w / 2,
    // The approved default composition sits a touch below centre (54%).
    centerY: h * 0.54,
    glowRadiusPx: Math.max(w, h) * 0.62,
    halfW,
    halfH,
    // Disc particles span r=1.9..6.5 in local units; scale so the disc
    // reaches past the wider screen edge on landscape and still fills a
    // portrait phone vertically.
    discScale: Math.max(halfW, halfH * 0.82) * 0.19,
    discY: -WORLD_HEIGHT * 0.04,
  }
}

/**
 * Orb-unit scale (world units per local unit) from the anchor box.
 * The blob radius is 1 local unit and renders at 30% of the anchor box,
 * matching the approved look. This is the ONLY scale the deck-open
 * shrink is allowed to move.
 */
export function orbScale(anchorSizePx: number, viewportHeightPx: number): number {
  const perPx = WORLD_HEIGHT / Math.max(1, viewportHeightPx)
  return Math.max(1, anchorSizePx) * 0.3 * perPx
}

/**
 * Ripple expansion compensation: ripples live in the orb unit, so when
 * the orb shrinks they would shrink too. Grow them back toward a
 * constant on-screen reach (capped) so a voice peak still washes across
 * the screen with the deck open.
 */
export function rippleReach(anchorSizePx: number, viewportHeightPx: number): number {
  const base = orbScale(anchorSizePx, viewportHeightPx)
  return Math.min(1.9, Math.max(1, 1.15 / Math.max(0.05, base)))
}
