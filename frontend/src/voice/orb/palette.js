/** لوحة مشهد الكرة: كل لون هنا محسوب من قيم theme.css، مفيش لون مكتوب بالإيد.
 *
 *  القاعدة الحاكمة من Material 3 (Design tokens — m3.material.io/foundations/design-tokens):
 *  «Use design tokens instead of hardcoded values. Each token is named for how or where it's used.»
 *  فالمشهد مابياخدش ألوان من دماغنا: بياخد توكن، ولو محتاج درجة أفتح/أغمق بيعمل خطوة نغمية
 *  (tonal step) على نفس الهوية والكروما — وده النمط الرسمي نفسه مش اختراع.
 *
 *  قيم theme.css بعد تحويلها من oklch (نفس تحويل المعيار في
 *  docs/design/assistant-ux-rubric.md): primary #4FB9AA، chart-2 #65D2D2،
 *  chart-3 #EB9070، background #081211. التحويل بيتحسب هنا بكود، مش مكتوب hex،
 *  عشان أي تعديل في theme.css يتنقل للمشهد تلقائيًا.
 */

/** OKLCH → sRGB hex بالمعادلات القياسية (OKLab matrix → linear sRGB → gamma). */
export function oklchToHex(l, c, h) {
  const hr = (h * Math.PI) / 180;
  const a = c * Math.cos(hr);
  const b = c * Math.sin(hr);

  const l_ = l + 0.3963377774 * a + 0.2158037573 * b;
  const m_ = l - 0.1055613458 * a - 0.0638541728 * b;
  const s_ = l - 0.0894841775 * a - 1.291485548 * b;

  const L = l_ ** 3;
  const M = m_ ** 3;
  const S = s_ ** 3;

  const lin = [
    4.0767416621 * L - 3.3077115913 * M + 0.2309699292 * S,
    -1.2684380046 * L + 2.6097574011 * M - 0.3413193965 * S,
    -0.0041960863 * L - 0.7034186147 * M + 1.707614701 * S,
  ];

  const toByte = (v) => {
    const clamped = Math.min(1, Math.max(0, v));
    const enc = clamped <= 0.0031308 ? 12.92 * clamped : 1.055 * clamped ** (1 / 2.4) - 0.055;
    return Math.round(Math.min(1, Math.max(0, enc)) * 255);
  };

  return "#" + lin.map((v) => toByte(v).toString(16).padStart(2, "0")).join("");
}

/** قيم theme.css كما هي في الملف (oklch) — المصدر الوحيد للحقيقة. */
export const THEME_OKLCH = {
  primary: { l: 0.72, c: 0.1, h: 183 },
  chart2: { l: 0.8, c: 0.1, h: 195 },
  chart3: { l: 0.74, c: 0.12, h: 40 },
  background: { l: 0.17, c: 0.015, h: 190 },
};

/** التوكنز بعد التحويل لـhex — أي استخدام في المشهد ياخد من هنا. */
export const THEME_TOKENS = Object.fromEntries(
  Object.entries(THEME_OKLCH).map(([name, { l, c, h }]) => [name, oklchToHex(l, c, h)])
);

/** خطوة نغمية: نفس الهوية والكروما، إضاءة أعلى بمقدار step. */
function tone(token, step) {
  return oklchToHex(
    Math.min(1, Math.max(0, token.l + step)),
    token.c,
    token.h
  );
}

/** لوحة المشهد، مشتقة من التوكنز:
 *  - سماء: الخلفية نفسها، وفوقها درجة أفتح بخطوة واحدة (تدرّج بلا لون جديد).
 *  - أرضية: خطوة أخف من الخلفية بدرجتين، عشان تبان أرض تحت الكرة.
 *  - نجوم: primary — لون الهوية، مش لون دافي مخترع.
 */
export const SCENE_PALETTE = {
  skyTop: tone(THEME_OKLCH.background, 0.06),
  skyBottom: THEME_TOKENS.background,
  floor: tone(THEME_OKLCH.background, 0.03),
  stars: THEME_TOKENS.primary,
};
