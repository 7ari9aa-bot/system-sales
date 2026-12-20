import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  LayoutDashboard,
  Loader2,
  Lock,
  MessagesSquare,
  Package,
  ShoppingBag,
  Users,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import useApplicationPlanGate from "@/hooks/useApplicationPlanGate";
import { BRAND_MARKETING_APPLICATION } from "@/lib/planGate";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { snippetLabel } from "./GlobalSearch";
import { groupHits, hrefForRow, matchPages, palettePages } from "./commandPaletteModel";

const PER_GROUP = 5;
const ENTITY_ICONS = {
  product: Package,
  customer: Users,
  order: ShoppingBag,
  conversation: MessagesSquare,
};

/**
 * لوحة الأوامر والبحث الشامل (Ctrl/Cmd+K): صفحات وإجراءات من فهرس
 * التنقل نفسه، ونتائج حقيقية من GET /search مجمّعة حسب النوع
 * (منتجات، عملاء، طلبات وفواتير، محادثات) — الخادم يفرض صلاحية كل
 * مجموعة، فلا تظهر نتيجة لا يملك المستخدم حق فتحها. لا «أخيرة» ولا
 * «متكررة» مخترعة: بلا بحث تظهر الصفحات فقط.
 */
export default function CommandPalette() {
  const t = useT();
  const { lang } = useI18n();
  const navigate = useNavigate();
  const { user, activeApp } = useAuth();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const seqRef = useRef(0);

  const apparel = activeApp?.vertical === "apparel";
  const marketingGate = useApplicationPlanGate({
    enabled: apparel && open,
    cacheKey: activeApp?.workspace_id || activeApp?.tenant_id || activeApp?.id,
    applicationKey: BRAND_MARKETING_APPLICATION,
    locale: lang,
  });

  useEffect(() => {
    function onKey(event) {
      // event.code is the physical key: on an Arabic layout Ctrl+K
      // reports key «ن», so key === "k" never fired there.
      if (
        (event.ctrlKey || event.metaKey) &&
        (event.code === "KeyK" || event.key?.toLowerCase() === "k")
      ) {
        event.preventDefault();
        setOpen((value) => !value);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!open) {
      setQ("");
      setHits(null);
      setError("");
      setBusy(false);
    }
  }, [open]);

  useEffect(() => {
    const term = q.trim();
    const seq = ++seqRef.current;
    if (!open || term.length < 2) {
      setHits(null);
      setBusy(false);
      setError("");
      return undefined;
    }
    setBusy(true);
    setError("");
    const controller = new AbortController();
    const id = window.setTimeout(() => {
      api(`/search?q=${encodeURIComponent(term)}&per_group=${PER_GROUP}`, {
        signal: controller.signal,
      })
        .then((rows) => {
          if (seqRef.current === seq) setHits(Array.isArray(rows) ? rows : []);
        })
        .catch((requestError) => {
          if (requestError?.name === "AbortError" || seqRef.current !== seq) return;
          setHits([]);
          // Never the raw server/validation message: the palette speaks
          // one friendly فصحى line whatever the failure was.
          setError(t("search.loadError", "تعذّر البحث الآن."));
        })
        .finally(() => {
          if (seqRef.current === seq) setBusy(false);
        });
    }, 200);
    return () => {
      window.clearTimeout(id);
      controller.abort();
    };
  }, [q, open, attempt, t]);

  const pages = useMemo(
    () =>
      matchPages(
        palettePages({
          t,
          apparel,
          marketingGate,
          isPlatformAdmin: Boolean(user?.is_platform_admin),
        }),
        q,
      ),
    [t, apparel, marketingGate, user?.is_platform_admin, q],
  );
  const groups = useMemo(() => groupHits(hits, PER_GROUP), [hits]);
  const term = q.trim();
  const nothingFound =
    term.length >= 2 && !busy && !error && hits !== null && groups.length === 0 && pages.length === 0;

  function pick(row) {
    setOpen(false);
    navigate(hrefForRow(row));
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        className="top-[18%] max-w-xl translate-y-0 gap-0 overflow-hidden p-0"
        aria-describedby={undefined}
      >
        <DialogTitle className="sr-only">{t("search.palette.title", "البحث والتنقل")}</DialogTitle>
        <Command shouldFilter={false} loop>
          <CommandInput
            value={q}
            onValueChange={setQ}
            maxLength={200}
            placeholder={t(
              "search.palette.placeholder",
              "ابحث عن منتج أو عميل أو طلب أو صفحة…",
            )}
            aria-label={t("search.palette.title", "البحث والتنقل")}
            className="pr-10"
          />
          <CommandList className="max-h-[min(60dvh,480px)]" aria-busy={busy}>
            {error ? (
              <div className="px-4 py-6 text-[13px] text-destructive" role="alert">
                <span>{error}</span>
                <button
                  type="button"
                  onClick={() => setAttempt((value) => value + 1)}
                  className="ms-2 font-semibold text-primary hover:underline"
                >
                  {t("common.retry", "حاول مرة أخرى")}
                </button>
              </div>
            ) : nothingFound ? (
              <CommandEmpty>{t("search.noResults")}</CommandEmpty>
            ) : (
              <>
                {term.length === 1 && (
                  <div className="px-4 pt-3 text-[12.5px] text-muted-foreground">
                    {t(
                      "search.palette.hint",
                      "اكتب حرفين على الأقل للبحث في المنتجات والعملاء والطلبات والمحادثات.",
                    )}
                  </div>
                )}
                {busy && (
                  <div
                    className="flex items-center gap-2 px-4 py-3 text-[12.5px] text-muted-foreground"
                    role="status"
                  >
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {t("search.loading", "جارٍ البحث…")}
                  </div>
                )}
                {pages.length > 0 && (
                  <CommandGroup heading={t("search.group.pages", "الصفحات والإجراءات")}>
                    {pages.map((page, index) => (
                      <CommandItem
                        key={`page-${index}-${page.to}`}
                        value={`page ${index} ${page.to} ${page.label}`}
                        onSelect={() => pick({ kind: "page", page })}
                        data-testid={page.locked ? "palette-page-locked" : undefined}
                      >
                        <LayoutDashboard className="text-muted-foreground" />
                        <span className="min-w-0 flex-1 truncate">{page.label}</span>
                        {page.planLabel ? (
                          <span
                            className="shrink-0 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-[11px] font-semibold"
                            style={
                              page.planColor
                                ? {
                                    backgroundColor: page.planColor.bg,
                                    color: page.planColor.fg,
                                    borderColor: page.planColor.border,
                                  }
                                : undefined
                            }
                          >
                            {page.planLabel}
                          </span>
                        ) : null}
                        {page.locked ? (
                          <Lock
                            className="h-3.5 w-3.5 shrink-0 text-muted-foreground"
                            style={page.planColor ? { color: page.planColor.fg } : undefined}
                            aria-label={t("channels.planLocked", "متاح في خطة {plan}").replace(
                              "{plan}",
                              page.planLabel || "",
                            )}
                          />
                        ) : null}
                      </CommandItem>
                    ))}
                  </CommandGroup>
                )}
                {groups.map((group) => {
                  const Icon = ENTITY_ICONS[group.type];
                  return (
                    <CommandGroup
                      key={group.type}
                      heading={t(`search.group.${group.type}`, group.type)}
                    >
                      {group.items.map((hit) => (
                        <CommandItem
                          key={`${hit.entity_type}-${hit.entity_id}`}
                          value={`${hit.entity_type} ${hit.entity_id} ${hit.title}`}
                          onSelect={() => pick({ kind: "hit", hit })}
                        >
                          <Icon className="text-muted-foreground" />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate font-medium">
                              <bdi>{hit.title}</bdi>
                            </span>
                            {hit.snippet && (
                              <span className="block truncate text-[11.5px] text-muted-foreground">
                                <bdi>{snippetLabel(hit, t)}</bdi>
                              </span>
                            )}
                          </span>
                          <span
                            className={cn(
                              "shrink-0 whitespace-nowrap rounded-full bg-muted px-2 py-0.5",
                              "text-[10.5px] text-muted-foreground",
                            )}
                          >
                            {t(`search.type.${hit.entity_type}`, hit.entity_type)}
                          </span>
                        </CommandItem>
                      ))}
                      {group.capped && (
                        <div className="px-2 py-1.5 text-[11px] text-muted-foreground">
                          {t("search.resultsCapped", {
                            n: group.items.length,
                            _fallback: "أول {n} نتيجة — ضيّق البحث لنتائج أدق",
                          })}
                        </div>
                      )}
                    </CommandGroup>
                  );
                })}
              </>
            )}
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
