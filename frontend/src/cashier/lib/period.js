/**
 * Report periods on REAL dates. `now` is a parameter so the rule is testable.
 * The shop's day is the Cairo calendar day: a shift opened at 00:30 local time belongs to that local
 * day even though its UTC date is the day before.
 */
export const SHOP_TZ = "Africa/Cairo";
export const PERIOD_DAYS = { today: 1, "7d": 7, "30d": 30 };

/** The shop (Cairo) calendar day "YYYY-MM-DD" of an instant — log date filters use this, never the UTC slice. */
export const shopDayKey = (iso, tz = SHOP_TZ) => dayKey(new Date(iso), tz);
const dayKey = (date, tz = SHOP_TZ) => new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
const dayNumber = (key) => Math.floor(Date.parse(`${key}T00:00:00Z`) / 86_400_000);

/** The shop calendar day ("2026-10-21") an instant falls on, in shop time.
 * The ONE day-cut for every log filter: slicing the ISO string cuts the day
 * in UTC, so a 01:00 Cairo invoice landed in yesterday. Naive = UTC. */
export function shopDayOf(iso, tz = SHOP_TZ) {
  if (!iso) return "";
  const text = String(iso);
  const d = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/.test(text) ? text : `${text}Z`);
  return Number.isNaN(d.getTime()) ? "" : dayKey(d, tz);
}

/** The shop's calendar date ("2026-10-21") for an instant. NOT toISOString(): that is the UTC date, which is
 * still yesterday between 00:00 and 03:00 in Cairo, so "today" would be wrong every night. */
export const shopToday = (now = new Date(), tz = SHOP_TZ) => dayKey(now, tz);

/** True when the instant falls in the last `days` shop days, today included. Unknown period = 7 days. */
export function inShopPeriod(isoInstant, period = "7d", now = new Date(), tz = SHOP_TZ) {
  const when = new Date(isoInstant);
  if (Number.isNaN(when.getTime())) return false;
  const days = PERIOD_DAYS[period] ?? 7;
  const age = dayNumber(dayKey(now, tz)) - dayNumber(dayKey(when, tz));
  return age >= 0 && age < days;
}

/** [since, until] shop dates ("YYYY-MM-DD", inclusive) for a report period: today and the days before it. */
export function periodRange(period = "7d", now = new Date(), tz = SHOP_TZ) {
  const days = PERIOD_DAYS[period] ?? 7;
  const until = dayKey(now, tz);
  const since = new Date(Date.parse(`${until}T00:00:00Z`) - (days - 1) * 86_400_000).toISOString().slice(0, 10);
  return { since, until };
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
export const MAX_RANGE_DAYS = 366;
const shiftDay = (key, days) =>
  new Date(Date.parse(`${key}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
const validDay = (key) => DATE_RE.test(key ?? "") && !Number.isNaN(Date.parse(`${key}T00:00:00Z`))
  && shiftDay(key, 0) === key;

/**
 * The report range on screen: a preset (today/7d/30d) or the owner's custom
 * [from, to] shop dates, inclusive both ends. A custom range that is
 * incomplete, backwards or longer than a year is clamped to something real
 * instead of silently querying nothing: backwards swaps, over-long keeps
 * the most recent MAX_RANGE_DAYS ending at `to`.
 */
export function resolveRange(period = "7d", custom = {}, now = new Date(), tz = SHOP_TZ) {
  if (period === "custom" && validDay(custom.from) && validDay(custom.to)) {
    let [since, until] = custom.from <= custom.to ? [custom.from, custom.to] : [custom.to, custom.from];
    let days = dayNumber(until) - dayNumber(since) + 1;
    if (days > MAX_RANGE_DAYS) {
      since = shiftDay(until, -(MAX_RANGE_DAYS - 1));
      days = MAX_RANGE_DAYS;
    }
    return { since, until, days };
  }
  const { since, until } = periodRange(period === "custom" ? "7d" : period, now, tz);
  return { since, until, days: dayNumber(until) - dayNumber(since) + 1 };
}

/** The equal-length range immediately before `range`: the comparison basis. */
export function previousRange(range) {
  const until = shiftDay(range.since, -1);
  return { since: shiftDay(until, -(range.days - 1)), until, days: range.days };
}

/** True when the instant's shop day falls inside the inclusive range. */
export function inRange(isoInstant, range, tz = SHOP_TZ) {
  const when = new Date(isoInstant);
  if (Number.isNaN(when.getTime()) || !range) return false;
  const key = dayKey(when, tz);
  return key >= range.since && key <= range.until;
}

/** "18 ديسمبر 2026" — Arabic month, Western digits, for a shop date key. */
export function arabicDay(key, lang = "ar") {
  if (!validDay(key)) return key ?? "";
  return new Intl.DateTimeFormat(lang === "en" ? "en-GB" : "ar-EG-u-nu-latn", {
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  }).format(new Date(`${key}T12:00:00Z`));
}

/** "18 – 24 ديسمبر 2026" / full both ends when the month differs. */
export function rangeLabel(range, lang = "ar") {
  if (!range) return "";
  if (range.since === range.until) return arabicDay(range.since, lang);
  const [sy, sm] = range.since.split("-");
  const [uy, um] = range.until.split("-");
  if (sy === uy && sm === um) {
    const startDay = Number(range.since.slice(8));
    return `${startDay} – ${arabicDay(range.until, lang)}`;
  }
  return `${arabicDay(range.since, lang)} – ${arabicDay(range.until, lang)}`;
}
