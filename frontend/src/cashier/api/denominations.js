/**
 * EGP denomination counting (عدّ الفئات): the cashier counts pieces per
 * face value and the total is derived — never typed twice. Mirrors
 * backend pos/tender.py::parse_denominations; the server re-derives and
 * refuses a mismatch, this only keeps the screen honest while counting.
 * Money is integer piasters throughout.
 */
export const EGP_DENOMINATIONS = [
  { face: "200", minor: 20000 },
  { face: "100", minor: 10000 },
  { face: "50", minor: 5000 },
  { face: "20", minor: 2000 },
  { face: "10", minor: 1000 },
  { face: "5", minor: 500 },
  { face: "1", minor: 100 },
  { face: "0.50", minor: 50 },
  { face: "0.25", minor: 25 },
];

/** {face: piecesText} -> total in piasters, or null when a row is unreadable. */
export function denominationTotalMinor(counts) {
  let total = 0;
  for (const { face, minor } of EGP_DENOMINATIONS) {
    const raw = String(counts?.[face] ?? "").trim();
    if (raw === "") continue;
    if (!/^\d+$/.test(raw)) return null;
    const pieces = Number(raw);
    if (!Number.isSafeInteger(pieces) || pieces > 100000) return null;
    total += pieces * minor;
  }
  return total;
}

/** True when the cashier actually counted something (any row filled). */
export function hasDenominationCount(counts) {
  return EGP_DENOMINATIONS.some(({ face }) => String(counts?.[face] ?? "").trim() !== "");
}

/** Wire shape {face: pieces} with zero/empty rows dropped, or undefined. */
export function denominationWire(counts) {
  if (!hasDenominationCount(counts)) return undefined;
  const out = {};
  for (const { face } of EGP_DENOMINATIONS) {
    const pieces = Number(String(counts?.[face] ?? "").trim() || 0);
    if (pieces > 0) out[face] = pieces;
  }
  return Object.keys(out).length ? out : { "1": 0 };
}

/** Stored counts {face: pieces} -> display rows, largest first, zeros dropped. */
export function denominationRows(stored) {
  if (!stored) return [];
  return EGP_DENOMINATIONS.filter(({ face }) => Number(stored[face]) > 0).map(
    ({ face, minor }) => ({
      face,
      pieces: Number(stored[face]),
      totalMinor: Number(stored[face]) * minor,
    }),
  );
}
