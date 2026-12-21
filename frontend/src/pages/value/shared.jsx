import React, { useEffect, useMemo, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import { Search } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { shopCurrencyCode } from "@/cashier/lib/format";

/**
 * Shared pieces for the customer-value pages (store credit, gift cards,
 * loyalty + RFM, consent centre). Each function keeps its own independent
 * page; this plain function nav is how they reach each other, the same
 * shape the settings function pages use. All figures come from the
 * server — nothing is computed or invented here.
 */

export const inputClass =
  "w-full rounded-xl border border-border bg-background px-3 py-2 text-[13.5px] outline-none focus:border-primary";

export function useL() {
  const { lang } = useI18n();
  return (ar, en) => (lang === "ar" ? ar : en);
}

const PAGES = [
  { to: "/value/credit", ar: "رصيد المتجر", en: "Store credit" },
  { to: "/value/gift", ar: "بطاقات الهدايا", en: "Gift cards" },
  { to: "/value/loyalty", ar: "الولاء وتصنيف العملاء", en: "Loyalty and RFM" },
  { to: "/value/consents", ar: "مركز الموافقات وملف العميل", en: "Consent centre and profile" },
];

export function CustomerValueNav() {
  const L = useL();
  return (
    <nav aria-label={L("صفحات رصيد العملاء وولائهم", "Customer value pages")} className="flex flex-wrap gap-2">
      {PAGES.map((page) => (
        <NavLink
          key={page.to}
          to={page.to}
          className={({ isActive }) =>
            cn(
              "rounded-xl border px-3.5 py-2 text-[13px] font-semibold transition-colors",
              isActive
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border bg-card text-foreground hover:border-primary"
            )
          }
        >
          {L(page.ar, page.en)}
        </NavLink>
      ))}
    </nav>
  );
}

export function ErrorNote({ error }) {
  if (!error) return null;
  return (
    <p role="alert" className="rounded-xl border border-destructive/40 bg-destructive/5 px-4 py-3 text-[13px] text-destructive">
      {error}
    </p>
  );
}

/** Pick a real customer by name/phone search; the server resolves the rest. */
export function CustomerPicker({ value, onChange }) {
  const L = useL();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setResults([]);
      return undefined;
    }
    const timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ limit: "20", search: q });
        const data = await api(`/customers?${params.toString()}`);
        setResults(data.items || []);
      } catch {
        setResults([]);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  if (value) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-border bg-surface px-3 py-2">
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
          {value.name}
          {value.phone ? <span className="text-muted-foreground"> — <bdi>{value.phone}</bdi></span> : null}
        </span>
        <button
          type="button"
          onClick={() => onChange(null)}
          className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary"
        >
          {L("تغيير العميل", "Change customer")}
        </button>
      </div>
    );
  }

  return (
    <div>
      <span className="relative block">
        <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={L("ابحث باسم العميل أو رقم هاتفه", "Search by customer name or phone")}
          aria-label={L("ابحث عن عميل", "Search for a customer")}
          className={`${inputClass} ps-9`}
        />
      </span>
      {results.length > 0 && (
        <ul className="mt-2 flex flex-col gap-2">
          {results.map((customer) => (
            <li key={customer.id}>
              <button
                type="button"
                onClick={() => onChange(customer)}
                className="flex w-full items-center gap-3 rounded-xl border border-border px-3 py-2 text-start hover:border-primary"
              >
                <span className="min-w-0 flex-1 truncate text-[13px]">{customer.name}</span>
                {customer.phone && (
                  <span className="text-[12.5px] text-muted-foreground"><bdi>{customer.phone}</bdi></span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function moneyText(value, currency) {
  return `${Number(value || 0).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency || ""}`.trim();
}

/** The merchant's own currency for a money write, or undefined while the
 *  session has not named it yet (the server then uses the tenant's). */
export function merchantCurrency() {
  return shopCurrencyCode() || undefined;
}

function freshAttemptKey() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return `ui-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

/**
 * One idempotency key per attempt: stable while the same form values are
 * retried (a lost response replays instead of moving money twice), new
 * when the values change, and rotated after a success so the next
 * identical operation is a new movement, not a replay.
 *
 * Keys are remembered per signature for the life of the form: editing
 * the amount away and back after a lost response returns to the SAME
 * key, so the retry replays the original movement instead of minting a
 * second gift card whose predecessor's code is already lost. Only a
 * confirmed success (the rotate call) forgets a signature's key.
 */
export function useAttemptKey(signature) {
  const keysBySignature = useRef(new Map());
  const [nonce, setNonce] = useState(0);
  const key = useMemo(() => {
    if (!keysBySignature.current.has(signature)) {
      keysBySignature.current.set(signature, freshAttemptKey());
    }
    return keysBySignature.current.get(signature);
    // nonce forces a fresh key after rotate() forgets the signature
  }, [signature, nonce]);
  const rotate = () => {
    keysBySignature.current.delete(signature);
    setNonce((n) => n + 1);
  };
  return [key, rotate];
}

/** Pick a real product variant by name/SKU search, for a restock return. */
export function VariantPicker({ value, onChange }) {
  const L = useL();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setResults([]);
      return undefined;
    }
    const timer = setTimeout(async () => {
      try {
        const data = await api(`/products/page?q=${encodeURIComponent(q)}&status=active&limit=20`);
        setResults(data.items || []);
      } catch {
        setResults([]);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  if (value) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-border bg-surface px-3 py-2">
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{value.label}</span>
        <button
          type="button"
          onClick={() => onChange(null)}
          className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary"
        >
          {L("تغيير الصنف", "Change item")}
        </button>
      </div>
    );
  }

  return (
    <div>
      <span className="relative block">
        <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={L("ابحث باسم المنتج أو رمز الصنف", "Search by product name or SKU")}
          aria-label={L("ابحث عن صنف", "Search for an item")}
          className={`${inputClass} ps-9`}
        />
      </span>
      {results.length > 0 && (
        <ul className="mt-2 flex flex-col gap-2">
          {results.flatMap((product) =>
            (product.variants || [])
              .filter((variant) => variant.is_active)
              .map((variant) => {
                const options = Object.values(variant.option_values || {})
                  .filter(Boolean)
                  .join(" / ");
                const label = options ? `${product.title} — ${options}` : product.title;
                return (
                  <li key={variant.id}>
                    <button
                      type="button"
                      onClick={() => onChange({ id: variant.id, label })}
                      className="flex w-full items-center gap-3 rounded-xl border border-border px-3 py-2 text-start hover:border-primary"
                    >
                      <span className="min-w-0 flex-1 truncate text-[13px]">{label}</span>
                      {variant.sku && (
                        <span className="text-[12.5px] text-muted-foreground" dir="ltr">
                          {variant.sku}
                        </span>
                      )}
                    </button>
                  </li>
                );
              })
          )}
        </ul>
      )}
    </div>
  );
}
