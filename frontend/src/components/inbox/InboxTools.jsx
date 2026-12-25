import React, { useEffect, useRef, useState } from "react";
import { BadgeCheck, MessageSquareQuote, PackageSearch, ShieldQuestion } from "lucide-react";
import { api } from "@/lib/api";
import { translate } from "@/lib/i18n";
import { formatCurrency } from "@/lib/regional";

/**
 * The FIHRIST tools that sit beside a conversation (inbox completion):
 * saved replies that fill the composer, a product card from the catalog,
 * and the customer's marketing-consent state. None of them sends anything
 * by itself — a saved reply waits in the composer for a person, the
 * product card needs an explicit confirm, and consent only records what
 * staff attest. Cards are warm-tinted, sized to their task, and scroll
 * (thin) only when their content overflows.
 */

const btnClass =
  "inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[var(--warm-border-strong)] bg-[var(--warm-bg)] px-2.5 py-1 text-[12px] font-medium text-[var(--warm-text-strong)] transition-colors hover:bg-[var(--warm-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 dark:border-border dark:bg-card dark:text-foreground";
const panelClass =
  "absolute end-0 top-full z-40 mt-1.5 w-[min(340px,90vw)] rounded-2xl border border-[var(--warm-border-strong)] bg-[var(--warm-bg-soft)] p-3 shadow-xl dark:border-border dark:bg-card";
const inputClass =
  "w-full rounded-lg border border-[var(--warm-border-strong)] bg-white/70 px-3 py-2 text-[13px] outline-none focus:border-primary dark:border-border dark:bg-background";

function useOutsideClose(open, onClose) {
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => event.key === "Escape" && onClose();
    const onClick = (event) => {
      if (ref.current && !ref.current.contains(event.target)) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open, onClose]);
  return ref;
}

/** Pure filter for the picker (title, shortcut or body), channel-scoped. */
export function filterSavedReplies(items, query, channel) {
  const q = (query || "").trim().toLowerCase().replace(/^\//, "");
  return (items || []).filter((item) => {
    if (channel && item.channels?.length && !item.channels.includes(channel)) return false;
    if (!q) return true;
    return [item.title, item.shortcut || "", item.body].some((field) =>
      field.toLowerCase().includes(q)
    );
  });
}

export function SavedReplyPicker({ conversation, channel, lang = "ar", onInsert }) {
  const t = React.useCallback((key, vars) => translate(lang, key, vars), [lang]);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const ref = useOutsideClose(open, () => setOpen(false));

  const load = async () => {
    setError("");
    try {
      const data = await api(`/inbox/saved-replies?channel=${encodeURIComponent(channel || "")}`);
      setItems(data.items || []);
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
      setItems([]);
    }
  };

  const pick = async (item) => {
    try {
      const used = await api(`/inbox/saved-replies/${item.id}/use`, {
        method: "POST",
        body: { customer_name: conversation?.customer || null },
      });
      onInsert?.(used.body);
      setOpen(false);
      setQuery("");
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    }
  };

  const visible = filterSavedReplies(items, query, channel);
  return (
    <span className="relative" ref={ref}>
      <button
        type="button"
        data-testid="saved-reply-picker"
        aria-expanded={open}
        className={btnClass}
        onClick={() => {
          setOpen((value) => !value);
          if (!open && items === null) void load();
        }}
      >
        <MessageSquareQuote className="h-3.5 w-3.5" />
        {t("inboxTools.savedReplies.pick")}
      </button>
      {open && (
        <div className={panelClass} role="dialog" aria-label={t("inboxTools.savedReplies")}>
          <input
            ref={(el) => el?.focus({ preventScroll: true })}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("inboxTools.savedReplies.search")}
            aria-label={t("inboxTools.savedReplies.search")}
            className={inputClass}
          />
          {error && (
            <p role="alert" className="mt-2 text-[12px] text-destructive">
              {error}
            </p>
          )}
          <div className="scrollbar-thin mt-2 max-h-64 overflow-y-auto">
            {items === null ? (
              <p role="status" className="py-3 text-center text-[12.5px] text-muted-foreground">
                {t("inboxTools.loading")}
              </p>
            ) : visible.length === 0 ? (
              <p className="py-3 text-center text-[12.5px] leading-5 text-muted-foreground">
                {t("inboxTools.savedReplies.none")}
              </p>
            ) : (
              visible.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => void pick(item)}
                  className="block w-full rounded-xl px-2.5 py-2 text-start transition-colors hover:bg-[var(--warm-hover)] dark:hover:bg-surface"
                >
                  <span className="flex items-center gap-2 text-[13px] font-semibold">
                    {item.title}
                    {item.shortcut && (
                      <span dir="ltr" className="rounded bg-[var(--warm-chip)] px-1.5 py-0.5 text-[10.5px] font-medium text-[var(--warm-text)] dark:bg-surface">
                        /{item.shortcut}
                      </span>
                    )}
                  </span>
                  <span className="mt-0.5 line-clamp-2 block text-[12px] leading-5 text-muted-foreground">
                    {item.body}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </span>
  );
}

export function ProductCardPicker({ conversation, lang = "ar", onSent }) {
  const t = React.useCallback((key, vars) => translate(lang, key, vars), [lang]);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [selected, setSelected] = useState(null); // {product, variant}
  const [note, setNote] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);
  const ref = useOutsideClose(open, () => setOpen(false));

  useEffect(() => {
    if (!open) return undefined;
    const q = query.trim();
    if (q.length < 2) {
      setResults([]);
      return undefined;
    }
    setSearching(true);
    const timer = setTimeout(async () => {
      try {
        const data = await api(`/products/page?q=${encodeURIComponent(q)}&status=active&limit=12`);
        setResults(data.items || []);
      } catch (e) {
        setError(e?.message || t("inboxTools.error"));
        setResults([]);
      } finally {
        setSearching(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [open, query, t]);

  const send = async () => {
    if (!selected || sending) return;
    setSending(true);
    setError("");
    try {
      await api(`/conversations/${conversation.id}/product-card`, {
        method: "POST",
        body: { variant_id: selected.variant.id, lang, note: note.trim() || null },
      });
      setSent(true);
      onSent?.();
      setTimeout(() => {
        setOpen(false);
        setSent(false);
        setSelected(null);
        setNote("");
        setQuery("");
      }, 900);
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    } finally {
      setSending(false);
    }
  };

  return (
    <span className="relative" ref={ref}>
      <button
        type="button"
        data-testid="product-card-picker"
        aria-expanded={open}
        className={btnClass}
        onClick={() => setOpen((value) => !value)}
      >
        <PackageSearch className="h-3.5 w-3.5" />
        {t("inboxTools.productCard")}
      </button>
      {open && (
        <div className={panelClass} role="dialog" aria-label={t("inboxTools.productCard")}>
          {sent ? (
            <p role="status" className="flex items-center gap-2 py-2 text-[13px] font-semibold text-[var(--warm-success)]">
              <BadgeCheck className="h-4 w-4" /> {t("inboxTools.productCard.sent")}
            </p>
          ) : (
            <>
              <input
                ref={(el) => el?.focus({ preventScroll: true })}
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setSelected(null);
                }}
                placeholder={t("inboxTools.productCard.search")}
                aria-label={t("inboxTools.productCard.search")}
                className={inputClass}
              />
              {error && (
                <p role="alert" className="mt-2 text-[12px] text-destructive">
                  {error}
                </p>
              )}
              <div className="scrollbar-thin mt-2 max-h-72 overflow-y-auto">
                {searching ? (
                  <p role="status" className="py-3 text-center text-[12.5px] text-muted-foreground">
                    {t("inboxTools.loading")}
                  </p>
                ) : query.trim().length < 2 ? (
                  <p className="py-3 text-center text-[12.5px] text-muted-foreground">
                    {t("inboxTools.productCard.empty")}
                  </p>
                ) : results.length === 0 ? (
                  <p className="py-3 text-center text-[12.5px] text-muted-foreground">
                    {t("inboxTools.productCard.noResults")}
                  </p>
                ) : (
                  results.map((product) => (
                    <div key={product.id} className="border-b border-[var(--warm-divider)] py-2 last:border-0 dark:border-border">
                      <div className="flex items-center gap-2.5">
                        {product.images?.[0]?.url ? (
                          <img src={product.images[0].url} alt="" className="h-10 w-10 shrink-0 rounded-lg object-cover" />
                        ) : (
                          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[var(--warm-chip)] text-[var(--warm-text)] dark:bg-surface">
                            <PackageSearch className="h-4 w-4" />
                          </span>
                        )}
                        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold">{product.title}</span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {(product.variants || []).map((variant) => {
                          const label =
                            Object.values(variant.option_values || {}).filter(Boolean).join(" / ") ||
                            variant.sku ||
                            product.title;
                          const active = selected?.variant.id === variant.id;
                          return (
                            <button
                              key={variant.id}
                              type="button"
                              aria-pressed={active}
                              onClick={() => setSelected({ product, variant })}
                              className={
                                "rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors " +
                                (active
                                  ? "border-primary bg-primary text-primary-foreground"
                                  : "border-[var(--warm-border-strong)] bg-white/70 hover:bg-[var(--warm-hover)] dark:border-border dark:bg-background")
                              }
                            >
                              {label} · {formatCurrency(Number(variant.price || 0))}
                              {variant.stock != null && (
                                <span className="opacity-75">
                                  {" "}· {variant.stock > 0 ? t("inboxTools.productCard.available") : t("inboxTools.productCard.out")}
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))
                )}
              </div>
              {selected && (
                <div className="mt-2 grid gap-2 border-t border-[var(--warm-divider)] pt-2 dark:border-border">
                  <input
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    placeholder={t("inboxTools.productCard.note")}
                    aria-label={t("inboxTools.productCard.note")}
                    className={inputClass}
                  />
                  <button
                    type="button"
                    disabled={sending}
                    onClick={() => void send()}
                    className="rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground disabled:opacity-60"
                  >
                    {sending ? t("inboxTools.loading") : t("inboxTools.productCard.send")}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </span>
  );
}

const CONSENT_METHODS = ["in_chat", "in_store", "phone", "website", "other"];

export function ConsentChip({ conversation, lang = "ar" }) {
  const t = React.useCallback((key, vars) => translate(lang, key, vars), [lang]);
  const [state, setState] = useState(null);
  const [open, setOpen] = useState(false);
  const [method, setMethod] = useState("in_chat");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ref = useOutsideClose(open, () => setOpen(false));
  const conversationId = conversation?.id;

  useEffect(() => {
    if (!conversationId) return undefined;
    let live = true;
    setState(null);
    api(`/conversations/${conversationId}/consent`)
      .then((data) => live && setState(data))
      .catch(() => live && setState({ granted: false, status: null, unknown: true }));
    return () => {
      live = false;
    };
  }, [conversationId]);

  if (!conversationId) return null;
  const label = state?.granted
    ? t("inboxTools.consent.granted")
    : state?.status === "revoked"
      ? t("inboxTools.consent.revoked")
      : t("inboxTools.consent.none");

  const record = async (granted) => {
    setBusy(true);
    setError("");
    try {
      const data = await api(`/conversations/${conversationId}/consent`, {
        method: "POST",
        body: { granted, method },
      });
      setState(data);
      setOpen(false);
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="relative" ref={ref}>
      <button
        type="button"
        data-testid="consent-chip"
        aria-expanded={open}
        title={t("inboxTools.consent.desc")}
        className={btnClass}
        onClick={() => setOpen((value) => !value)}
      >
        {state?.granted ? (
          <BadgeCheck className="h-3.5 w-3.5 text-[var(--warm-success)]" />
        ) : (
          <ShieldQuestion className="h-3.5 w-3.5" />
        )}
        {state === null ? t("inboxTools.loading") : label}
      </button>
      {open && (
        <div className={panelClass} role="dialog" aria-label={t("inboxTools.consent")}>
          <p className="text-[12px] leading-5 text-muted-foreground">{t("inboxTools.consent.desc")}</p>
          <label className="mt-2 block text-[12.5px] font-medium">
            {t("inboxTools.consent.method")}
            <select
              value={method}
              onChange={(event) => setMethod(event.target.value)}
              className={inputClass + " mt-1"}
            >
              {CONSENT_METHODS.map((value) => (
                <option key={value} value={value}>
                  {t(`inboxTools.consent.method.${value}`)}
                </option>
              ))}
            </select>
          </label>
          {error && (
            <p role="alert" className="mt-2 text-[12px] text-destructive">
              {error}
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void record(true)}
              className="flex-1 rounded-xl bg-primary px-3 py-2 text-[12.5px] font-semibold text-primary-foreground disabled:opacity-60"
            >
              {t("inboxTools.consent.record")}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void record(false)}
              className="flex-1 rounded-xl border border-[var(--warm-border-strong)] bg-white/70 px-3 py-2 text-[12.5px] font-semibold disabled:opacity-60 dark:border-border dark:bg-background"
            >
              {t("inboxTools.consent.revoke")}
            </button>
          </div>
        </div>
      )}
    </span>
  );
}

export function InboxToolsRow({ conversation, channel, lang, onInsert }) {
  if (!conversation?.id) return null;
  return (
    <>
      <SavedReplyPicker conversation={conversation} channel={channel} lang={lang} onInsert={onInsert} />
      <ProductCardPicker conversation={conversation} lang={lang} />
      <ConsentChip conversation={conversation} lang={lang} />
    </>
  );
}

