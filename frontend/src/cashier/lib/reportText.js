/** Localize a reports/activity string through the app dictionary, with the
 *  Arabic original as fallback so pure view functions (and tests calling
 *  them without a translator) keep rendering exactly what they did. */
export function localize(t, key, arabic, vars) {
  if (!t) {
    return vars
      ? arabic.replace(/\{(\w+)\}/g, (_, k) => (vars[k] != null ? String(vars[k]) : `{${k}}`))
      : arabic;
  }
  return vars ? t(key, { ...vars, _fallback: arabic }) : t(key, arabic);
}

/** The factory warehouse name the system itself creates ("Main", bootstrapped in
 *  inventory balances) is not a name the owner chose, so in Arabic it reads as what it
 *  is -- the main branch -- instead of untranslated English in the middle of a report
 *  (live review). A name the owner actually gave a branch is shown as given. */
const FACTORY_BRANCH_NAMES = new Set(["main", "main branch", "main warehouse"]);
export function branchLabel(name, t) {
  const text = String(name ?? "").trim();
  if (!text) return "";
  return FACTORY_BRANCH_NAMES.has(text.toLowerCase())
    ? localize(t, "cashier.reports.mainBranch", "الفرع الرئيسي")
    : text;
}
