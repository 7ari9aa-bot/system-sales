import React, { useMemo } from "react";
import { encodeQr } from "./qrCode";

// ISO/IEC 15420: المواصفة القياسية لتوليد وقراءة باركود EAN-13
const EAN_L = [
  "0001101", "0011001", "0010011", "0111101", "0100011",
  "0110001", "0101111", "0111011", "0110111", "0001011",
];
const EAN_G = [
  "0100111", "0110011", "0011011", "0100001", "0011101",
  "0111001", "0000101", "0010001", "0001001", "0010111",
];
const EAN_R = [
  "1110010", "1100110", "1101100", "1000010", "1011100",
  "1001110", "1010000", "1000100", "1001000", "1110100",
];
const EAN_PARITY = [
  "LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
  "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL",
];

// ISO/IEC 15417: جدول عروض خطوط وفراغات Code 128 (107 رمزًا)
const CODE128_WIDTHS = [
  "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
  "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
  "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
  "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
  "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
  "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
  "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
  "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
  "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
  "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
  "114131", "311141", "411131", "211412", "211214", "211232", "2331112",
];

function widthsToBits(w) {
  let res = "";
  for (let i = 0; i < w.length; i++) {
    res += (i % 2 === 0 ? "1" : "0").repeat(Number(w[i]));
  }
  return res;
}

// حساب خانة التحقق لـ EAN-13
export function checkDigitEan13(digits12) {
  let total = 0;
  for (let i = 0; i < 12; i++) {
    total += Number(digits12[i]) * (i % 2 === 1 ? 3 : 1);
  }
  return (10 - (total % 10)) % 10;
}

// ترميز EAN-13 القياسي بـ 95 موديول مع 10 موديولات منطقة صامتة (Quiet Zone) على كل جانب
export function encodeEan13(raw, { quietZone = 10 } = {}) {
  const digits = String(raw ?? "").replace(/\D/g, "");
  let full = "";
  if (digits.length === 12) {
    full = digits + checkDigitEan13(digits);
  } else if (digits.length === 13) {
    if (checkDigitEan13(digits.slice(0, 12)) !== Number(digits[12])) return null;
    full = digits;
  } else {
    return null;
  }

  const parity = EAN_PARITY[Number(full[0])];
  let left = "";
  for (let i = 0; i < 6; i++) {
    const d = Number(full[i + 1]);
    left += (parity[i] === "L" ? EAN_L : EAN_G)[d];
  }
  let right = "";
  for (let i = 7; i < 13; i++) {
    const d = Number(full[i]);
    right += EAN_R[d];
  }

  // 101 guard + 42 bits + 01010 center guard + 42 bits + 101 end guard = 95 bits
  const core = `101${left}01010${right}101`;
  const quiet = "0".repeat(quietZone);
  const pattern = `${quiet}${core}${quiet}`;
  return { full, pattern, core, quietZone };
}

// ISO/IEC 15417 Code 128 (Subset B) للأكواد الأبجدية الرقمية (SKUs)
export function encodeCode128B(raw, { quietZone = 10 } = {}) {
  const str = String(raw ?? "").trim() || "ITEM";
  let checkSum = 104; // Start B index
  const values = [104];

  for (let i = 0; i < str.length; i++) {
    const code = str.charCodeAt(i);
    const val = code >= 32 && code <= 126 ? code - 32 : 0;
    values.push(val);
    checkSum += (i + 1) * val;
  }
  values.push(checkSum % 103);
  values.push(106); // Stop index

  const core = values.map((v) => widthsToBits(CODE128_WIDTHS[v])).join("");
  const quiet = "0".repeat(quietZone);
  const pattern = `${quiet}${core}${quiet}`;
  return { full: str, pattern, core, quietZone };
}

// UPC-A: 11 رقمًا + خانة تحقق (أوزان 3,1 من الشمال). هو EAN-13 بصفر قيادي، فنفس النمط.
export function checkDigitUpcA(digits11) {
  let total = 0;
  for (let i = 0; i < 11; i++) {
    total += Number(digits11[i]) * (i % 2 === 0 ? 3 : 1);
  }
  return (10 - (total % 10)) % 10;
}

export function encodeUpcA(raw, { quietZone = 10 } = {}) {
  const digits = String(raw ?? "").replace(/\D/g, "");
  let full = "";
  if (digits.length === 11) {
    full = digits + checkDigitUpcA(digits);
  } else if (digits.length === 12) {
    if (checkDigitUpcA(digits.slice(0, 11)) !== Number(digits[11])) return null;
    full = digits;
  } else {
    return null;
  }
  const ean = encodeEan13(`0${full.slice(0, 11)}`, { quietZone });
  return ean ? { ...ean, full } : null;
}

/**
 * Which symbology a label actually gets. The shop's setting
 * (`print.barcode_format`) wins when the code can be encoded in it; a code
 * that cannot (letters in EAN-13, a 13-digit code in UPC-A) falls back to
 * Code-128, and the dialogs warn about the fallback instead of hiding it.
 * "auto" (setting unknown) keeps the old shape-based choice.
 */
export function resolveBarcodeFormat(code, format = "auto") {
  if (format === "qr") return encodeQr(code) ? "qr" : "code128";
  if (format === "code128") return "code128";
  if (format === "ean13") return encodeEan13(code) ? "ean13" : "code128";
  if (format === "upc_a") return encodeUpcA(code) ? "upc_a" : "code128";
  return encodeEan13(code) ? "ean13" : "code128";
}

// النص النهائي المعروض تحت الباركود (يكمل الـ 13 رقم لـ EAN-13 بخانة التحقق)
export function getBarcodeDisplayText(code, format = "auto") {
  const raw = String(code ?? "").trim();
  if (!raw) return "—";
  const resolved = resolveBarcodeFormat(raw, format);
  if (resolved === "ean13") return encodeEan13(raw).full;
  if (resolved === "upc_a") return encodeUpcA(raw).full;
  return raw;
}

/**
 * مكون رسم باركود حقيقي هندسيًا كـ SVG:
 * - يدعم ترميز EAN-13 القياسي (ISO/IEC 15420) مع علامات الحراسة ومنطقة هدوء 10-موديول.
 * - يدعم ترميز Code 128 القياسي (ISO/IEC 15417 Subset B) للأكواد الأبجدية والأرقام غير المكونة من 12-13 رقم.
 * - `format` هي صيغة المحل المختارة (print.barcode_format): Code-128 / EAN-13 / UPC-A / QR.
 *   الكود اللي ما ينفعش يترمّز بالصيغة المختارة بيرجع Code-128 (والحوار بيحذّر).
 * - قابل للمسح الفيزيائي بقارئ الباركود (Laser / CCD / Mobile Camera).
 * - دقة متجهة فائقة على الطابعات الحرارية (Thermal Label Printers) وطابعات الليزر.
 */
export default function BarcodeBars({ code, className, quietZone = 10, format = "auto" }) {
  const resolved = useMemo(() => resolveBarcodeFormat(code, format), [code, format]);
  const qr = useMemo(() => (resolved === "qr" ? encodeQr(code) : null), [resolved, code]);
  const isEan = resolved === "ean13" || resolved === "upc_a";
  const encoded = useMemo(() => {
    if (resolved === "ean13") return encodeEan13(code, { quietZone });
    if (resolved === "upc_a") return encodeUpcA(code, { quietZone });
    return encodeCode128B(code, { quietZone });
  }, [resolved, code, quietZone]);

  const displayTextEarly = getBarcodeDisplayText(code, format);
  if (qr) {
    const quiet = 4;
    const total = qr.size + quiet * 2;
    return (
      <div className={className ?? "flex h-9 w-full max-w-[150px] items-center justify-center overflow-hidden"}>
        <svg
          viewBox={`0 0 ${total} ${total}`}
          className="h-full max-h-full w-auto"
          preserveAspectRatio="xMidYMid meet"
          shapeRendering="crispEdges"
          role="img"
          aria-label={`باركود QR ${displayTextEarly}`}
        >
          <rect width={total} height={total} fill="#ffffff" />
          {qr.modules.map((row, r) =>
            row.map((bit, c) =>
              bit ? <rect key={`${r}-${c}`} x={c + quiet} y={r + quiet} width={1} height={1} fill="#000000" /> : null,
            ),
          )}
        </svg>
      </div>
    );
  }

  const pattern = encoded.pattern;
  const totalModules = pattern.length;
  const height = 36;
  const guardHeight = 36;
  const dataHeight = isEan ? 30 : 36;

  // تحديد هل الموديول علامة حراسة في EAN-13 (لتطويلها قليلاً كما في الملصقات العالمية)
  const isGuard = (i) => {
    if (!isEan) return false;
    const rel = i - quietZone;
    return rel >= 0 && (rel < 3 || (rel >= 45 && rel < 50) || rel >= 92);
  };

  const displayText = displayTextEarly;

  return (
    <div className={className ?? "flex h-9 w-full max-w-[150px] items-center justify-center overflow-hidden"}>
      <svg
        viewBox={`0 0 ${totalModules} ${height}`}
        className="h-full w-full"
        preserveAspectRatio="none"
        shapeRendering="crispEdges"
        role="img"
        aria-label={`باركود ${displayText}`}
      >
        <rect width={totalModules} height={height} fill="#ffffff" />
        {pattern.split("").map((bit, i) => {
          if (bit !== "1") return null;
          const h = isGuard(i) ? guardHeight : dataHeight;
          return (
            <rect
              key={i}
              x={i}
              y={0}
              width={1}
              height={h}
              fill="#000000"
            />
          );
        })}
      </svg>
    </div>
  );
}
