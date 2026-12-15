/**
 * Shared helpers for the settings redesign (shop pages, worker 2).
 *
 * Every control on these pages writes through an endpoint that already exists:
 * registry keys go through POST /settings/bulk, branches through the hierarchy
 * endpoints, discount rules through /pricing/discount-rules. Nothing here
 * invents a backend. A control with no backend is not rendered at all — the
 * mapping table in the build log names each one and why.
 *
 * Save rule (research §4.5): autosave every toggle/dropdown/stepper/text-on-blur
 * with a quiet inline "✓ تم الحفظ"; explicit save only for the receipt/tax
 * group and for the manager-PIN change.
 */
import React from "react";
import { api } from "@/lib/api";
import { useOptionalT } from "@/lib/i18n";

/** The till payment methods, in the order the owner reads them. */
export const PAYMENT_METHODS = [
  { value: "cash", label: "كاش", labelKey: "rd.receipt.payCash" },
  { value: "card", label: "كارت (شبكة / فيزا)", labelKey: "rd.receipt.payCard" },
  { value: "wallet", label: "محفظة إلكترونية", labelKey: "rd.receipt.payWallet" },
];

/** How a currency code reads on a receipt line. */
export function currencyLabel(code, lang = "ar") {
  if (lang === "en") return code || "";
  if (code === "EGP") return "ج.م";
  if (code === "SAR") return "ر.س";
  return code || "";
}

/** Round to one decimal: the receipt prints tax as 86.0, never 85.96. */
export function round1(n) {
  return Math.round(n * 10) / 10;
}

/**
 * A money amount the way the printed receipt writes it: grouped, two
 * decimals, a plain space, then the currency sign — "700.00 ج.م", the same
 * shape the till's fmtMoney prints. (The preview used to show "700.0" and
 * "450ج.م" glued, neither of which the customer ever sees.)
 */
export function formatReceiptMoney(n, currency, lang = "ar") {
  const amount = (Number(n) || 0).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  const sign = currencyLabel(currency, lang);
  return sign ? `${amount} ${sign}` : amount;
}

/**
 * The payment methods the till actually takes. An empty
 * `pos.payment_methods` is not "nothing": the till falls back to the
 * profile's methods, and a shop with neither takes cash only
 * (backend PosService._enabled_methods). The settings page mirrors that
 * floor — cash on — instead of showing every method off.
 */
export function effectivePaymentMethods(methods) {
  return Array.isArray(methods) && methods.length > 0 ? methods : ["cash"];
}

/**
 * An ISO date (a discount's ends_on) read the Arabic way: "31 ديسمبر 2026".
 * Latin digits, Arabic month, parsed at UTC noon so no timezone can shift
 * the day — unambiguous whatever locale the browser renders date inputs in.
 */
export function formatArabicDate(iso, lang = "ar") {
  if (!iso || typeof iso !== "string") return "";
  const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return "";
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12));
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat(lang === "en" ? "en-GB" : "ar-EG-u-nu-latn", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(d);
}

/**
 * The tax on a receipt example, from the price the customer sees.
 *
 * Inclusive (the default in Egypt/Saudi: the shelf price is the price paid):
 * tax is extracted — 700 incl 14% carries 86.0 tax. Exclusive: tax is added
 * on top — 700 excl 14% is 798.0. Rate 0 (not VAT-registered) means no tax.
 * Pure, so the preview maths is testable without a browser.
 */
export function receiptTax({ total, rate, inclusive }) {
  const r = Number(rate) || 0;
  const t = Number(total) || 0;
  if (r === 0) return { tax: 0, total: t, inclusive: Boolean(inclusive) };
  if (inclusive) {
    return { tax: round1(t - t / (1 + r / 100)), total: t, inclusive: true };
  }
  return { tax: round1((t * r) / 100), total: round1(t + (t * r) / 100), inclusive: false };
}

/**
 * Every branch the tenant has, flattened, carrying its workspace name.
 * The hierarchy API lists workspaces first, then locations per workspace;
 * a workspace whose locations fail to load contributes nothing instead of
 * failing the whole page.
 */
export async function loadShopBranches(apiFn = api) {
  const res = await apiFn("/hierarchy/workspaces");
  const workspaces = Array.isArray(res?.items) ? res.items : [];
  let partialError = null;
  const perWorkspace = await Promise.all(
    workspaces.map(async (w) => {
      try {
        const locs = await apiFn(`/hierarchy/workspaces/${w.id}/locations`);
        return (Array.isArray(locs?.items) ? locs.items : []).map((l) => ({
          ...l,
          workspaceId: w.id,
          workspaceName: w.name,
        }));
      } catch (e) {
        // Swallowing this made a load failure read as "branch not found".
        partialError = partialError || e;
        return [];
      }
    }),
  );
  const rows = perWorkspace.flat();
  if (partialError) rows.partialError = partialError;
  return rows;
}

/**
 * Registry keys, loaded once and saved one key at a time.
 *
 * `keys` is the page's key list; `defaults` fills in what the server has never
 * stored (an unset key has no effective row). `saveKey` posts exactly one key
 * to POST /settings/bulk and reports the quiet "✓ تم الحفظ" through `saved`,
 * which clears itself — the failure path is loud instead: `error` stays until
 * the next successful save. All keys used here are `validated` (none is
 * approval-required), so no change-request path is needed.
 */
export function useBulkSettings(keys, defaults = {}) {
  const t = useOptionalT();
  const keyList = React.useMemo(() => [...keys].sort(), [keys]);
  const [values, setValues] = React.useState({});
  const [original, setOriginal] = React.useState({});
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [saved, setSaved] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  // See useRegistryAutosave: no save before a successful load, ever —
  // a failed load left defaults on screen and the first blur overwrote
  // the server's real values with them.
  const [loaded, setLoaded] = React.useState(false);
  const seqRef = React.useRef({});
  const timer = React.useRef(null);
  const originalRef = React.useRef({});
  React.useEffect(() => {
    originalRef.current = original;
  }, [original]);

  React.useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  const flashSaved = React.useCallback((message) => {
    setSaved(message || t("rd.shop.savedCheck", "✓ تم الحفظ"));
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setSaved(""), 2500);
  }, [t]);

  React.useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    api(`/settings/effective?keys=${keyList.join(",")}`)
      .then((eff) => {
        if (!alive) return;
        const next = {};
        for (const key of keyList) {
          const v = eff?.[key]?.value;
          next[key] = v === undefined ? defaults[key] : v;
        }
        setValues(next);
        setOriginal(next);
        setLoaded(true);
        setLoading(false);
      })
      .catch((e) => {
        if (!alive) return;
        setError(e?.message || t("rd.common.loadSettingsError", "تعذّر تحميل الإعدادات."));
        setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [keyList.join(",")]);

  const setValue = React.useCallback((key, value) => {
    setValues((prev) => ({ ...prev, [key]: value }));
  }, []);

  const saveKey = React.useCallback(
    async (key, value) => {
      if (!loaded) return false;
      const seq = (seqRef.current[key] = (seqRef.current[key] || 0) + 1);
      setSaving(true);
      setError("");
      try {
        await api("/settings/bulk", {
          method: "POST",
          body: { scope: "tenant", settings: { [key]: value } },
        });
        if (seqRef.current[key] !== seq) return true;
        setOriginal((prev) => ({ ...prev, [key]: value }));
        setValues((prev) => ({ ...prev, [key]: value }));
        flashSaved();
        return true;
      } catch (e) {
        // A refused save must not leave the new value on screen as if it were
        // in force: a permission toggle/text that failed server-side kept
        // showing the unsaved state until reload. Revert to the last value
        // the server actually holds.
        setValues((prev) => ({ ...prev, [key]: originalRef.current[key] }));
        setError(e?.message || t("rd.common.saveError", "تعذّر الحفظ — جرّب تاني."));
        return false;
      } finally {
        setSaving(false);
      }
    },
    [flashSaved, t, loaded],
  );

  const saveKeys = React.useCallback(
    async (changes) => {
      if (!loaded) return false;
      setSaving(true);
      setError("");
      try {
        await api("/settings/bulk", {
          method: "POST",
          body: { scope: "tenant", settings: changes },
        });
        setOriginal((prev) => ({ ...prev, ...changes }));
        setValues((prev) => ({ ...prev, ...changes }));
        flashSaved();
        return true;
      } catch (e) {
        setValues((prev) => {
          const next = { ...prev };
          for (const key of Object.keys(changes)) next[key] = originalRef.current[key];
          return next;
        });
        setError(e?.message || t("rd.common.saveError", "تعذّر الحفظ — جرّب تاني."));
        return false;
      } finally {
        setSaving(false);
      }
    },
    [flashSaved, t, loaded],
  );

  const reset = React.useCallback(() => {
    setValues({ ...original });
  }, [original]);

  const dirty = React.useMemo(
    () => JSON.stringify(values) !== JSON.stringify(original),
    [values, original],
  );

  return {
    values,
    original,
    loading,
    loaded,
    error,
    saved,
    saving,
    dirty,
    setValue,
    saveKey,
    saveKeys,
    reset,
  };
}
