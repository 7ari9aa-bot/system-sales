/**
 * Structured working hours shared by the shop page and the branch page.
 *
 * One week shape everywhere: { sat: {closed, open, close}, ... } with
 * "HH:MM" 24h times. The shop stores its week as the Arabic policy text the
 * customer agent already reads (PUT /ai/store-policies/hours); a branch
 * stores the same week as JSON. Legacy free text is parsed when it clearly
 * says a range ("من 9 الصبح لحد 10 بالليل", "9:00 - 22:00", per-day lines);
 * anything else is reported unparsed so the page can preserve it visibly
 * instead of silently dropping what the owner wrote.
 */
export const WEEK_DAYS = [
  { key: "sat", ar: "السبت" },
  { key: "sun", ar: "الأحد" },
  { key: "mon", ar: "الاثنين" },
  { key: "tue", ar: "الثلاثاء" },
  { key: "wed", ar: "الأربعاء" },
  { key: "thu", ar: "الخميس" },
  { key: "fri", ar: "الجمعة" },
];

export function blankWeek() {
  const week = {};
  for (const d of WEEK_DAYS) week[d.key] = { closed: true, open: "", close: "" };
  return week;
}

/** Sensible first-run week: a shop with no saved hours is not "closed
 * every day" — Sat–Thu 09:00–22:00, Friday closed, owner edits from there. */
export function defaultWeek() {
  const week = {};
  for (const d of WEEK_DAYS) {
    week[d.key] = d.key === "fri"
      ? { closed: true, open: "", close: "" }
      : { closed: false, open: "09:00", close: "22:00" };
  }
  return week;
}

/** Branch JSON ({sat:{open,close}|{closed:true}}) -> editor week, or null = inherits. */
export function weekFromBranchHours(hours) {
  if (!hours || Object.keys(hours).length === 0) return null;
  const week = blankWeek();
  for (const d of WEEK_DAYS) {
    const spec = hours[d.key];
    if (spec && !spec.closed && spec.open && spec.close) {
      week[d.key] = { closed: false, open: spec.open, close: spec.close };
    }
  }
  return week;
}

/** Editor week -> branch JSON. Every day is stated, so "own hours, all
 * closed" can never be confused with {} = "follows the shop". */
export function branchHoursPayload(week) {
  const payload = {};
  for (const d of WEEK_DAYS) {
    const day = week[d.key];
    payload[d.key] = day.closed
      ? { closed: true }
      : { open: day.open, close: day.close };
  }
  return payload;
}

/** Arabic errors naming the day; empty array = the week may be saved. */
const DAY_EN = { sat: "Saturday", sun: "Sunday", mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday" };

export function validateWeek(week, lang = "ar") {
  const errors = [];
  for (const d of WEEK_DAYS) {
    const day = week[d.key];
    if (!day || day.closed) continue;
    const name = lang === "en" ? DAY_EN[d.key] : d.ar;
    if (!day.open || !day.close) {
      errors.push(lang === "en"
        ? `${name} is open with no times — enter opening and closing times or mark it “Closed”.`
        : `يوم ${d.ar} مفتوح من غير مواعيد — اكتب وقت الفتح ووقت الإغلاق أو علّمه «مغلق».`);
    } else if (day.close === day.open) {
      // close < open is an overnight close (12:00–02:00, common in Egypt):
      // valid, and formatHoursText says so. Only equal times are nonsense.
      errors.push(lang === "en"
        ? `${name}: opening and closing times cannot be the same.`
        : `يوم ${d.ar}: وقت الفتح ووقت الإغلاق ماينفعش يكونوا نفس الوقت.`);
    }
  }
  return errors;
}

function fmtTime(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  const period = h < 12 ? "صباحاً" : "مساءً";
  const hour12 = h % 12 === 0 ? 12 : h % 12;
  return m ? `${hour12}:${String(m).padStart(2, "0")} ${period}` : `${hour12} ${period}`;
}

/** Editor week -> the Arabic policy text the agent/out-of-hours reply reads. */
export function formatHoursText(week) {
  const lines = WEEK_DAYS.map((d) => {
    const day = week[d.key];
    return day.closed
      ? `${d.ar}: مغلق`
      : `${d.ar}: من ${fmtTime(day.open)} إلى ${fmtTime(day.close)}${day.close < day.open ? " (بعد منتصف الليل)" : ""}`;
  });
  return `ساعات العمل:\n${lines.join("\n")}`;
}

const DAY_ALIASES = [
  ["sat", ["السبت", "saturday", "sat"]],
  ["sun", ["الأحد", "الاحد", "sunday", "sun"]],
  ["mon", ["الاثنين", "الإثنين", "monday", "mon"]],
  ["tue", ["الثلاثاء", "tuesday", "tue"]],
  ["wed", ["الأربعاء", "الاربعاء", "wednesday", "wed"]],
  ["thu", ["الخميس", "thursday", "thu"]],
  ["fri", ["الجمعة", "الجمعه", "friday", "fri"]],
];

function to24(hour, minute, hint) {
  let h = Number(hour);
  const m = Number(minute || 0);
  if (h > 23 || m > 59) return null;
  const evening = /بالليل|مساء|م(?![\u0600-\u06FF])|pm/i.test(hint || "");
  const morning = /الصبح|صباح|ص(?![\u0600-\u06FF])|am/i.test(hint || "");
  if (evening && h < 12) h += 12;
  if (morning && h === 12) h = 0;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

/** One "from X to Y" range in a fragment, or null. */
function parseRange(text) {
  const normalized = text.replace(/[٠-٩]/g, (c) => "٠١٢٣٤٥٦٧٨٩".indexOf(c));
  const match = normalized.match(
    /(\d{1,2})(?::(\d{2}))?\s*(الصبح|صباحاً|صباحا|بالليل|مساءً|مساءا|am|pm)?\s*(?:إلى|الى|لحد|حتى|-|–|—|to)\s*(\d{1,2})(?::(\d{2}))?\s*(الصبح|صباحاً|صباحا|بالليل|مساءً|مساءا|am|pm)?/i,
  );
  if (!match) return null;
  // No period hint on the close and it reads earlier than the open
  // ("9 لحد 10" with الصبح on the open): the close is evening, the way
  // every shop owner means it.
  let closeHint = match[6] || "";
  if (!closeHint && match[3] && Number(match[4]) <= Number(match[1])) closeHint = "بالليل";
  const open = to24(match[1], match[2], match[3]);
  const close = to24(match[4], match[5], closeHint);
  if (!open || !close || close === open) return null; // close<open = overnight
  return { closed: false, open, close };
}

/**
 * Legacy free text -> editor week.
 * Returns { week, parsed } — parsed=false means "we could not read this
 * honestly; keep showing the original text until the owner replaces it".
 * A single range with no day named applies to every day except a day the
 * text calls closed (الجمعة إجازة / مغلق).
 */
export function parseHoursText(text) {
  const raw = String(text || "").trim();
  if (!raw) return { week: defaultWeek(), parsed: true };
  const week = blankWeek();
  const lines = raw.split(/\n|؛|;/).map((l) => l.trim()).filter(Boolean);
  let matchedDays = 0;
  for (const line of lines) {
    const dayEntry = DAY_ALIASES.find(([, aliases]) =>
      aliases.some((a) => line.toLowerCase().includes(a.toLowerCase())),
    );
    if (!dayEntry) continue;
    const [key] = dayEntry;
    if (/مغلق|إجازة|اجازة|closed/i.test(line)) {
      week[key] = { closed: true, open: "", close: "" };
      matchedDays += 1;
      continue;
    }
    const range = parseRange(line);
    if (range) {
      week[key] = range;
      matchedDays += 1;
    }
  }
  if (matchedDays > 0) return { week, parsed: true };
  const range = parseRange(raw);
  if (!range) return { week: blankWeek(), parsed: false };
  for (const d of WEEK_DAYS) week[d.key] = { ...range };
  for (const [key, aliases] of DAY_ALIASES) {
    const mentioned = aliases.some((a) => raw.toLowerCase().includes(a.toLowerCase()));
    if (mentioned && /مغلق|إجازة|اجازة|closed/i.test(raw)) {
      week[key] = { closed: true, open: "", close: "" };
    }
  }
  return { week, parsed: true };
}
