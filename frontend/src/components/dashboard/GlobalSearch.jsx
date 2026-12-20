import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Search, Users, ShoppingBag, Package, Loader2, X, Pencil, MessagesSquare } from "lucide-react";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const ENTITY_ICONS = { customer: Users, order: ShoppingBag, product: Package, conversation: MessagesSquare };

/**
 * Matched-only snippet: the backend lists EVERY matched variant
 * («SKU · بيج · M، SKU · بيج · L، …»). Rendering that whole string in a
 * truncated one-liner clipped it mid-variant with no sign anything was
 * hidden (live15). Show the first two variants whole and count the rest
 * as +N; the full list stays in the title tooltip.
 */
export function snippetSummary(snippet, max = 2) {
  const parts = String(snippet ?? "").split("، ").map((x) => x.trim()).filter(Boolean);
  return { shown: parts.slice(0, max), extra: Math.max(0, parts.length - max) };
}

/**
 * A result opens the entity itself, not the unfiltered list it came from
 * (review team 2: a product hit landed on inventory, a customer hit on the
 * customers list, and the searched-for row had to be found again).
 * Backend groups: products, customers, orders, conversations — each
 * permission-gated server-side, so a hit here is one the caller may open.
 */
export function hrefForHit(item) {
  const id = encodeURIComponent(String(item?.entity_id ?? ""));
  if (item?.entity_type === "product" && id) return `/cashier/products/${id}/edit`;
  if (item?.entity_type === "customer" && id) return `/customers?customer=${id}`;
  if (item?.entity_type === "order" && id) return `/orders?order=${id}`;
  if (item?.entity_type === "conversation" && id) return `/inbox?conversation=${id}`;
  return "/dashboard";
}

/** البحث الشامل — بحث الـbackend الحقيقي (GET /search) بدل البحث
 *  المحلي في نسخ الكيانات. النتيجة بتفتح الشاشة المناسبة. */
/**
 * A conversation snippet carries the channel code («whatsapp · +20…»);
 * render the channel's name, never the raw code, in either language.
 */
export function snippetLabel(hit, t) {
  const snippet = String(hit?.snippet ?? "");
  if (hit?.entity_type !== "conversation" || !snippet) return snippet;
  const [channel, ...rest] = snippet.split(" · ");
  const name = t(`search.channel.${channel}`, channel);
  return rest.length ? `${name} · ${rest.join(" · ")}` : name;
}

export default function GlobalSearch({ autoFocus, className, onPick }) {
  const t = useT();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [hits, setHits] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const wrapRef = useRef(null);
  const seqRef = useRef(0);

  useEffect(() => {
    function handler(e) {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  useEffect(() => {
    const term = q.trim();
    const seq = ++seqRef.current;
    if (term.length < 2) {
      setHits(null);
      setBusy(false);
      setError("");
      return;
    }
    setBusy(true);
    // Keep the previous results on screen while the new query runs
    // (spinner shows it is refreshing): clearing them flashed an empty
    // "loading" box on every keystroke and results vanished/reappeared.
    setError("");
    // Cancel the superseded request on the wire, not only ignore its answer.
    const controller = new AbortController();
    const id = window.setTimeout(() => {
      api(`/search?q=${encodeURIComponent(term)}&limit=8`, { signal: controller.signal })
        .then((rows) => {
          if (seqRef.current === seq) setHits(Array.isArray(rows) ? rows : []);
        })
        .catch((requestError) => {
          if (requestError?.name === "AbortError" || seqRef.current !== seq) return;
          setHits([]);
          setError(requestError?.message || t("search.loadError", "Could not search right now."));
        })
        .finally(() => {
          if (seqRef.current === seq) setBusy(false);
        });
    }, 250);
    return () => {
      window.clearTimeout(id);
      controller.abort();
    };
  }, [q, attempt, t]);

  const flat = useMemo(() => hits ?? [], [hits]);
  // New hits can be shorter than the highlighted index (hover/keys on the
  // previous list): clamp, or Enter picks undefined and aria points nowhere.
  useEffect(() => {
    if (active > 0 && active >= flat.length) setActive(Math.max(0, flat.length - 1));
  }, [active, flat.length]);

  function pick(item) {
    navigate(hrefForHit(item));
    setOpen(false);
    setQ("");
    setActive(0);
    onPick?.();
  }

  const listRef = useRef(null);
  useEffect(() => {
    listRef.current?.querySelector(`[data-active="true"]`)?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  function onKey(e) {
    if (e.key === "Escape") { setOpen(false); return; }
    if (!open || flat.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => (a + 1) % flat.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => (a - 1 + flat.length) % flat.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      pick(flat[active]);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  }

  return (
    <div className={cn("relative", className)} ref={wrapRef}>
      <div className="flex h-9 items-center gap-3 rounded-lg border border-border bg-surface px-3 text-muted-foreground focus-within:border-primary/50">
        <Search className="h-4 w-4 shrink-0" />
        <input
          role="combobox"
          aria-expanded={open && q.trim().length >= 1}
          aria-controls="global-search-listbox"
          aria-activedescendant={open && flat[active] ? `global-search-opt-${active}` : undefined}
          aria-autocomplete="list"
          value={q}
          autoFocus={autoFocus}
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
            setActive(0);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKey}
          placeholder={t("header.search")}
          aria-label={t("header.search")}
          className="h-full min-w-0 flex-1 bg-transparent text-[13px] text-foreground outline-hidden placeholder:text-muted-foreground"
        />
        {busy && <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />}
        {!busy && q && (
          <button type="button" aria-label={t("search.clear", "مسح البحث")} onClick={() => { setQ(""); setHits(null); }} className="shrink-0 rounded-full p-1 text-muted-foreground hover:text-foreground">
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {open && q.trim().length === 1 && (
        <div className="absolute inset-x-0 top-full z-50 mt-2 rounded-xl border border-border bg-popover p-1.5 shadow-lg">
          <div className="px-2.5 py-3 text-[12.5px] text-muted-foreground">{t("search.minChars", "اكتب حرفين على الأقل للبحث.")}</div>
        </div>
      )}
      {open && q.trim().length >= 2 && (
        <div ref={listRef} id="global-search-listbox" role="listbox" aria-label={t("header.search")} className="absolute inset-x-0 top-full z-50 mt-2 max-h-80 overflow-y-auto rounded-xl border border-border bg-popover p-1.5 shadow-lg animate-fade-in scrollbar-thin" aria-busy={busy}>
          {error ? (
            <div className="px-2.5 py-3 text-[12.5px] text-destructive" role="alert">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => setAttempt((value) => value + 1)}
                className="ml-2 text-primary hover:underline"
              >
                {t("common.retry", "Retry")}
              </button>
            </div>
          ) : flat.length === 0 ? (
            <div className="px-2.5 py-3 text-[12.5px] text-muted-foreground">
              {busy ? (
                <span className="flex items-center gap-2" role="status">
                  <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                  {t("search.loading", "جارٍ البحث…")}
                </span>
              ) : t("search.noResults")}
            </div>
          ) : (
            <>
              <div className="px-2.5 pb-1 pt-2 text-[11px] font-semibold text-muted-foreground">
                {flat.length >= 8
                  ? t("search.resultsCapped", { n: flat.length, _fallback: "أول {n} نتيجة — ضيّق البحث لنتائج أدق" })
                  : t("search.resultsCount", { n: flat.length, _fallback: "{n} نتيجة" })}
              </div>
              {flat.map((hit, i) => {
              const Icon = ENTITY_ICONS[hit.entity_type] || Search;
              return (
                <button
                  key={`${hit.entity_type}-${hit.entity_id}`}
                  id={`global-search-opt-${i}`}
                  data-active={i === active ? "true" : undefined}
                  role="option"
                  aria-selected={i === active}
                  type="button"
                  onClick={() => pick(hit)}
                  onMouseEnter={() => setActive(i)}
                  className={cn(
                    "flex w-full items-center gap-3 rounded-lg px-2.5 py-1.5 text-start",
                    i === active ? "bg-surface" : "",
                  )}
                >
                  <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1">
                    <span className="flex min-w-0 items-center gap-2">
                      <span className="truncate text-[12.5px] font-medium">{hit.title}</span>
                      <span className="shrink-0 whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-[10.5px] font-normal text-muted-foreground">
                        {t(`search.type.${hit.entity_type}`, hit.entity_type)}
                      </span>
                    </span>
                    {hit.snippet && (() => {
                      const { shown, extra } = hit.entity_type === "product"
                        ? snippetSummary(hit.snippet)
                        : { shown: [snippetLabel(hit, t)], extra: 0 };
                      return (
                        <span
                          className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11.5px] leading-relaxed text-muted-foreground"
                          title={snippetLabel(hit, t)}
                        >
                          {hit.entity_type === "product" && (
                            <span className="shrink-0 whitespace-nowrap font-semibold">{t("search.matchedOnly", "المطابق فقط:")}</span>
                          )}
                          <span className="min-w-0 break-words"><bdi>{shown.join("، ")}</bdi></span>
                          {extra > 0 && (
                            <span className="shrink-0 whitespace-nowrap rounded-full bg-muted px-1.5 py-px text-[10.5px] font-bold" dir="ltr">
                              {t("search.moreVariants", { n: extra, _fallback: `+${extra}` })}
                            </span>
                          )}
                        </span>
                      );
                    })()}
                  </span>
                  <span className="flex shrink-0 items-center gap-1 whitespace-nowrap text-[11px] font-semibold text-primary">
                    <Pencil className="h-3 w-3" />
                    {hit.entity_type === "product" ? t("search.editProduct", "تعديل المنتج") : t("search.open", "فتح")}
                  </span>
                </button>
              );
              })}
            </>
          )}
        </div>
      )}
    </div>
  );
}
