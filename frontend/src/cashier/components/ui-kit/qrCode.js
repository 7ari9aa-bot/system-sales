/**
 * Minimal QR encoder (ISO/IEC 18004): byte mode, error-correction level M,
 * versions 1-10 (up to 213 UTF-8 bytes — far beyond any SKU/barcode).
 *
 * Written in-house because the label printer must honour the shop's
 * `print.barcode_format = qr` choice (deep-audit D-04) and no QR library is
 * in the bundle. The mask is chosen by the standard penalty rules; any mask
 * is a valid symbol as long as the format information names it, which is
 * what scanners read.
 */

// [total codewords, EC codewords per block, [[block count, data codewords per block], ...]]
const VERSIONS_M = [
  null,
  [26, 10, [[1, 16]]],
  [44, 16, [[1, 28]]],
  [70, 26, [[1, 44]]],
  [100, 18, [[2, 32]]],
  [134, 24, [[2, 43]]],
  [172, 16, [[4, 27]]],
  [196, 18, [[4, 31]]],
  [242, 22, [[2, 38], [2, 39]]],
  [292, 22, [[3, 36], [2, 37]]],
  [346, 26, [[4, 43], [1, 44]]],
];
const ALIGNMENT = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];
const REMAINDER_BITS = [0, 0, 7, 7, 7, 7, 7, 0, 0, 0, 0];

// GF(256) with primitive polynomial x^8+x^4+x^3+x^2+1 (0x11D), generator 2.
const GF_EXP = new Array(512);
const GF_LOG = new Array(256);
{
  let x = 1;
  for (let i = 0; i < 255; i += 1) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i += 1) GF_EXP[i] = GF_EXP[i - 255];
}
const gfMul = (a, b) => (a === 0 || b === 0 ? 0 : GF_EXP[GF_LOG[a] + GF_LOG[b]]);

function rsGenerator(degree) {
  let poly = [1];
  for (let i = 0; i < degree; i += 1) {
    const next = new Array(poly.length + 1).fill(0);
    for (let j = 0; j < poly.length; j += 1) {
      next[j] ^= gfMul(poly[j], GF_EXP[i]);
      next[j + 1] ^= poly[j];
    }
    poly = next;
  }
  return poly; // coefficients, highest degree last
}

function rsRemainder(data, ecLength) {
  const gen = rsGenerator(ecLength);
  const result = new Array(ecLength).fill(0);
  for (const byte of data) {
    const factor = byte ^ result.shift();
    result.push(0);
    for (let i = 0; i < ecLength; i += 1) {
      result[i] ^= gfMul(gen[ecLength - 1 - i], factor);
    }
  }
  return result;
}

function dataCodewords(bytes, version) {
  const [, , groups] = VERSIONS_M[version];
  const capacity = groups.reduce((s, [count, len]) => s + count * len, 0);
  const bits = [];
  const push = (value, length) => {
    for (let i = length - 1; i >= 0; i -= 1) bits.push((value >>> i) & 1);
  };
  push(0b0100, 4); // byte mode
  push(bytes.length, version >= 10 ? 16 : 8);
  for (const b of bytes) push(b, 8);
  const capacityBits = capacity * 8;
  push(0, Math.min(4, capacityBits - bits.length)); // terminator
  while (bits.length % 8) bits.push(0);
  const out = [];
  for (let i = 0; i < bits.length; i += 8) {
    out.push(bits.slice(i, i + 8).reduce((acc, bit) => (acc << 1) | bit, 0));
  }
  for (let pad = 0xec; out.length < capacity; pad ^= 0xec ^ 0x11) out.push(pad);
  return out;
}

function interleavedCodewords(bytes, version) {
  const [, ecLength, groups] = VERSIONS_M[version];
  const data = dataCodewords(bytes, version);
  const blocks = [];
  let at = 0;
  for (const [count, len] of groups) {
    for (let i = 0; i < count; i += 1) {
      const block = data.slice(at, at + len);
      at += len;
      blocks.push({ data: block, ec: rsRemainder(block, ecLength) });
    }
  }
  const out = [];
  const maxData = Math.max(...blocks.map((b) => b.data.length));
  for (let i = 0; i < maxData; i += 1) for (const b of blocks) if (i < b.data.length) out.push(b.data[i]);
  for (let i = 0; i < ecLength; i += 1) for (const b of blocks) out.push(b.ec[i]);
  return out;
}

const MASKS = [
  (r, c) => (r + c) % 2 === 0,
  (r) => r % 2 === 0,
  (r, c) => c % 3 === 0,
  (r, c) => (r + c) % 3 === 0,
  (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
  (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
  (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
  (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
];

function formatBits(mask) {
  const data = mask; // EC level M = 00, so the 5 data bits are 00 + mask
  let rem = data;
  for (let i = 0; i < 10; i += 1) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
  return ((data << 10) | rem) ^ 0x5412;
}

function versionBits(version) {
  let rem = version;
  for (let i = 0; i < 12; i += 1) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
  return (version << 12) | rem;
}

function buildMatrix(version, codewords, mask) {
  const size = version * 4 + 17;
  const modules = Array.from({ length: size }, () => new Array(size).fill(null));
  const set = (r, c, v) => {
    if (r >= 0 && r < size && c >= 0 && c < size) modules[r][c] = v;
  };

  // Finder patterns with separators.
  const finder = (top, left) => {
    for (let dr = -1; dr <= 7; dr += 1) {
      for (let dc = -1; dc <= 7; dc += 1) {
        const inCore = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
        const onEdge = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6 && (dr === 0 || dr === 6 || dc === 0 || dc === 6);
        set(top + dr, left + dc, onEdge || inCore ? 1 : 0);
      }
    }
  };
  finder(0, 0);
  finder(0, size - 7);
  finder(size - 7, 0);

  // Timing patterns.
  for (let i = 8; i < size - 8; i += 1) {
    set(6, i, i % 2 === 0 ? 1 : 0);
    set(i, 6, i % 2 === 0 ? 1 : 0);
  }

  // Alignment patterns (skipping the three finder corners).
  const centers = ALIGNMENT[version];
  for (const r of centers) {
    for (const c of centers) {
      if ((r === centers[0] && c === centers[0]) || (r === centers[0] && c === centers[centers.length - 1]) || (r === centers[centers.length - 1] && c === centers[0])) continue;
      for (let dr = -2; dr <= 2; dr += 1) {
        for (let dc = -2; dc <= 2; dc += 1) {
          set(r + dr, c + dc, Math.max(Math.abs(dr), Math.abs(dc)) !== 1 ? 1 : 0);
        }
      }
    }
  }

  // Reserve format information areas (filled after masking) and the dark module.
  for (let i = 0; i < 9; i += 1) {
    if (modules[8][i] === null) modules[8][i] = 0;
    if (modules[i][8] === null) modules[i][8] = 0;
  }
  for (let i = 0; i < 8; i += 1) {
    modules[8][size - 1 - i] = 0;
    modules[size - 1 - i][8] = 0;
  }
  modules[size - 8][8] = 1; // dark module

  // Version information for versions 7+.
  if (version >= 7) {
    const bits = versionBits(version);
    for (let i = 0; i < 18; i += 1) {
      const bit = (bits >>> i) & 1;
      modules[Math.floor(i / 3)][size - 11 + (i % 3)] = bit;
      modules[size - 11 + (i % 3)][Math.floor(i / 3)] = bit;
    }
  }

  // Data placement: two-column zigzag from the bottom right, skipping column 6.
  const bits = [];
  for (const byte of codewords) for (let i = 7; i >= 0; i -= 1) bits.push((byte >>> i) & 1);
  for (let i = 0; i < REMAINDER_BITS[version]; i += 1) bits.push(0);
  let bitIndex = 0;
  let upward = true;
  for (let col = size - 1; col > 0; col -= 2) {
    if (col === 6) col -= 1;
    for (let step = 0; step < size; step += 1) {
      const row = upward ? size - 1 - step : step;
      for (const c of [col, col - 1]) {
        if (modules[row][c] !== null) continue;
        let bit = bitIndex < bits.length ? bits[bitIndex] : 0;
        bitIndex += 1;
        if (MASKS[mask](row, c)) bit ^= 1;
        modules[row][c] = bit;
      }
    }
    upward = !upward;
  }

  // Format information (both copies).
  const fmt = formatBits(mask);
  const fmtBit = (i) => (fmt >>> i) & 1;
  const firstCopy = [
    [8, 0], [8, 1], [8, 2], [8, 3], [8, 4], [8, 5], [8, 7], [8, 8],
    [7, 8], [5, 8], [4, 8], [3, 8], [2, 8], [1, 8], [0, 8],
  ];
  firstCopy.forEach(([r, c], i) => {
    modules[r][c] = fmtBit(14 - i);
  });
  for (let i = 0; i < 8; i += 1) modules[8][size - 1 - i] = fmtBit(14 - i);
  for (let i = 0; i < 7; i += 1) modules[size - 7 + i][8] = fmtBit(6 - i);
  modules[size - 8][8] = 1;

  return modules;
}

function penalty(modules) {
  const size = modules.length;
  let score = 0;
  const lines = [...modules, ...modules[0].map((_, c) => modules.map((row) => row[c]))];
  for (const line of lines) {
    let run = 1;
    for (let i = 1; i <= size; i += 1) {
      if (i < size && line[i] === line[i - 1]) {
        run += 1;
      } else {
        if (run >= 5) score += 3 + (run - 5);
        run = 1;
      }
    }
    const text = line.join("");
    for (let i = 0; i + 11 <= size; i += 1) {
      const window = text.slice(i, i + 11);
      if (window === "10111010000" || window === "00001011101") score += 40;
    }
  }
  for (let r = 0; r < size - 1; r += 1) {
    for (let c = 0; c < size - 1; c += 1) {
      const v = modules[r][c];
      if (v === modules[r][c + 1] && v === modules[r + 1][c] && v === modules[r + 1][c + 1]) score += 3;
    }
  }
  const dark = modules.flat().filter(Boolean).length;
  const percent = (dark * 100) / (size * size);
  score += Math.floor(Math.abs(percent - 50) / 5) * 10;
  return score;
}

/**
 * Encode `text` as a QR symbol. Returns { version, size, modules } with
 * modules[row][col] in {0,1} (no quiet zone), or null when the text is too
 * long for version 10-M byte mode.
 */
export function encodeQr(text) {
  const bytes = [...new TextEncoder().encode(String(text ?? ""))];
  if (!bytes.length) return null;
  for (let version = 1; version <= 10; version += 1) {
    const [, , groups] = VERSIONS_M[version];
    const capacity = groups.reduce((s, [count, len]) => s + count * len, 0);
    const needed = 2 + bytes.length + (version >= 10 ? 1 : 0);
    if (needed > capacity) continue;
    const codewords = interleavedCodewords(bytes, version);
    let best = null;
    for (let mask = 0; mask < 8; mask += 1) {
      const modules = buildMatrix(version, codewords, mask);
      const score = penalty(modules);
      if (!best || score < best.score) best = { score, modules, mask };
    }
    return { version, size: best.modules.length, modules: best.modules, mask: best.mask };
  }
  return null;
}
