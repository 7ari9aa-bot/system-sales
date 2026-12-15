/**
 * The redesign's registry autosave.
 *
 * Every toggle/select on the new pages writes its key the moment it moves
 * (autosave, quiet "✓ تم الحفظ") through the existing POST /settings/bulk —
 * the same endpoint the registry pages already save through. No approval-
 * gated keys live here (billing.auto_renew and friends need a change
 * request, so they are not on the new pages at all), and no dead keys
 * (brand_color / default_language / fiscal_year_start_month have no reader).
 */
import React from "react";
import { api } from "@/lib/api";
import { useSaveFeedback } from "@/components/settings/redesign/SettingsSaveFeedback";
import { useOptionalLang } from "@/lib/i18n";

/** The registry keys the redesign pages write. Kept in one place so a new
 * control cannot silently add a key without a backend reader. */
export const REDESIGN_REGISTRY_KEYS = Object.freeze([
  "notifications.low_stock_alert",
  "notifications.order_received",
  "notifications.digest_mode",
  "notifications.email_enabled",
  "inventory.low_stock_threshold",
  "team.session_timeout_minutes",
  "catalog.barcode_auto_generate",
  "einvoice.eta_enabled",
  "einvoice.prices_include_vat",
  "einvoice.vat_category",
  "einvoice.default_payment_method",
  "einvoice.split_payment_rule",
  "einvoice.unit_code",
  "einvoice.delivery_mode",
  "einvoice.warn_hours_before_deadline",
]);

/** Flatten a /settings/effective answer ({key: {value}}) to plain values. */
export function effectiveValues(eff) {
  const out = {};
  for (const [key, resolved] of Object.entries(eff || {})) {
    out[key] = resolved?.value;
  }
  return out;
}

/** Write one key now. The caller reports the outcome; a failure is thrown,
 * never swallowed into a fake "saved". */
export async function saveRegistryKey(apiFn, key, value) {
  await apiFn("/settings/bulk", {
    method: "POST",
    body: { scope: "tenant", settings: { [key]: value } },
  });
}

/**
 * Load the effective values for `keys` and save one key at a time.
 * Returns { values, loading, error, savedKey, saveKey, setLocal }.
 * `saveKey` writes through the bulk endpoint and only then updates the
 * local value, so the screen never shows a value the server refused.
 */
/**
 * The owner-facing save error: the server's Arabic message when it sent
 * one, otherwise a plain Arabic retry line — never raw English, never
 * silent (finding 6).
 */
export function saveErrorMessage(err, lang = "ar") {
  const message = String(err?.message || "").trim();
  const arabic = /[\u0600-\u06FF]/.test(message);
  // Server message in the UI's own language passes through; the other
  // language's raw text never reaches the owner (finding 6, both ways).
  if (message && (lang === "en" ? !arabic : arabic)) return message;
  return lang === "en"
    ? "It didn't save. Try again, and if the problem continues, contact support."
    : "ما اتحفظش. جرّب تاني، ولو استمرت المشكلة كلّم الدعم.";
}

export function useRegistryAutosave(keys) {
  const lang = useOptionalLang();
  const { notifySaved, notifySaveError } = useSaveFeedback();
  // Memoize on the joined string: callers pass inline array literals, and
  // re-loading the effective values on every render would loop forever.
  const keyString = (keys || []).join(",");
  const keyList = React.useMemo(
    () => [...new Set(keyString.split(",").filter(Boolean))],
    [keyString]
  );
  const [values, setValues] = React.useState({});
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [savedKey, setSavedKey] = React.useState("");
  const [savingKey, setSavingKey] = React.useState("");
  // Loaded means the server's real values are on screen. Until then (still
  // loading, or the load FAILED) a save would write defaults/blanks over
  // real values, so saveKey refuses — controls also disable on !loaded.
  const [loaded, setLoaded] = React.useState(false);
  const seqRef = React.useRef({});

  React.useEffect(() => {
    let alive = true;
    setLoading(true);
    api(`/settings/effective?keys=${keyList.join(",")}`)
      .then((eff) => {
        if (alive) {
          setValues(effectiveValues(eff));
          setLoaded(true);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (alive) {
          setError(err?.message || "");
          setLoading(false);
        }
      });
    return () => {
      alive = false;
    };
  }, [keyList]);

  const valuesRef = React.useRef({});
  React.useEffect(() => {
    valuesRef.current = values;
  }, [values]);

  const saveKey = React.useCallback(async (key, value) => {
    if (!loaded) throw new Error("settings-not-loaded");
    const previous = valuesRef.current[key];
    const seq = (seqRef.current[key] = (seqRef.current[key] || 0) + 1);
    setSavingKey(key);
    setError("");
    try {
      await saveRegistryKey(api, key, value);
      // A newer save of the same key superseded this one: its answer wins,
      // an out-of-order response must not resurrect the older value.
      if (seqRef.current[key] !== seq) return;
      setValues((prev) => ({ ...prev, [key]: value }));
      setSavedKey(key);
      // Visible from any scroll position — the page-top notice alone
      // confirmed saves the owner never saw.
      notifySaved();
    } catch (err) {
      // A local draft (setLocal) must not stay on screen as the saved value
      // when the server refused it — revert to what the server holds.
      if (seqRef.current[key] === seq) {
        setValues((prev) => ({ ...prev, [key]: previous }));
      }
      setError(saveErrorMessage(err, lang));
      notifySaveError(saveErrorMessage(err, lang));
      throw err;
    } finally {
      if (seqRef.current[key] === seq) setSavingKey("");
    }
  }, [notifySaved, notifySaveError, lang, loaded]);

  const setLocal = React.useCallback((key, value) => {
    setValues((prev) => ({ ...prev, [key]: value }));
  }, []);

  return { values, loading, loaded, error, savedKey, savingKey, saveKey, setLocal };
}
