/**
 * Signup phone/WhatsApp validation — the client half of the server rule
 * (`validate_mobile_phone` in backend/app/core/contact_norm.py).
 *
 * The shop-data step used to accept "123": nothing checked the number on
 * either side. A signup phone must be a real MOBILE for its dial code —
 * Egyptian mobile for +20 (010/011/012/015 + 8 digits), Saudi mobile for
 * +966 (5 + 8 digits) — because it is the owner's WhatsApp/contact number,
 * not a landline. A dial code in the number names its own country whatever
 * the shop's country is; a national number is read in the shop's country.
 * Arabic-Indic digits are accepted, as owners type them.
 */

const MARKETS = {
  EG: { code: "20", national: /^0?1[0125]\d{8}$/, exampleAr: "01012345678", exampleEn: "+20 1012345678" },
  SA: { code: "966", national: /^0?5\d{8}$/, exampleAr: "0512345678", exampleEn: "+966 512345678" },
  AE: { code: "971", national: /^0?5\d{8}$/, exampleAr: "0501234567", exampleEn: "+971 501234567" },
  QA: { code: "974", national: /^[3567]\d{7}$/, exampleAr: "33123456", exampleEn: "+974 33123456" },
};

const ARABIC_DIGITS = { "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9", "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9" };

function mobileE164(market, national) {
  if (!market.national.test(national)) return null;
  return `+${market.code}${national.replace(/^0/, "")}`;
}

/**
 * @returns {{ok: boolean, e164: string|null, error: string|null}}
 */
export function validatePhone(raw, country = "EG", locale = "ar") {
  const shopMarket = MARKETS[country] || MARKETS.EG;
  const fail = () => ({
    ok: false,
    e164: null,
    error:
      locale === "en"
        ? `Enter a valid mobile number, e.g. ${shopMarket.exampleEn}`
        : `أدخل رقم هاتف صحيحًا (رقم موبايل واتساب)، مثال: ${shopMarket.exampleAr}`,
  });

  const value = String(raw ?? "")
    .replace(/[٠-٩۰-۹]/g, (d) => ARABIC_DIGITS[d])
    .replace(/[\s().\-–—]/g, "");
  if (!value) return fail();

  if (value.startsWith("+") || value.startsWith("00")) {
    const digits = value.startsWith("+") ? value.slice(1) : value.slice(2);
    if (!/^\d+$/.test(digits)) return fail();
    // Longest calling code first, so +966… is never read as +9…
    const markets = Object.values(MARKETS).sort((a, b) => b.code.length - a.code.length);
    for (const market of markets) {
      if (digits.startsWith(market.code)) {
        const e164 = mobileE164(market, digits.slice(market.code.length));
        return e164 ? { ok: true, e164, error: null } : fail();
      }
    }
    return /^[1-9]\d{7,14}$/.test(digits) ? { ok: true, e164: `+${digits}`, error: null } : fail();
  }

  if (!/^\d+$/.test(value)) return fail();
  const direct = mobileE164(shopMarket, value);
  if (direct) return { ok: true, e164: direct, error: null };
  if (value.startsWith(shopMarket.code)) {
    const withCode = mobileE164(shopMarket, value.slice(shopMarket.code.length));
    if (withCode) return { ok: true, e164: withCode, error: null };
  }
  return fail();
}
