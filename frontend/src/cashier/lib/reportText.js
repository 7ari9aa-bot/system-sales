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
