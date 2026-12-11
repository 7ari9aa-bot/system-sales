import { FileSearch, Loader2, Search, TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/cashier/components/ui/badge";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import { fmtDateTime, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

// شريط البحث عن الفاتورة الأصلية: رقم الفاتورة أو باركود أو هاتف العميل.
export default function ExchangeInvoiceSearch({ term, onTermChange, onSubmit, error, invoice, matches, onPick, onClear, quickPicks = [], searching = false }) {
  const t = useOptionalT();
  const [open, setOpen] = useState(false);
  const showList = open && !invoice && term.trim().length >= 2;

  return (
    <div className="rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-2.5 py-1.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-3">
        <span className="inline-flex items-center gap-1.5 text-[13px] font-bold text-muted-foreground">
          <FileSearch className="h-4 w-4" aria-hidden="true" />
          {t("cashier.search.originalInvoice", "الفاتورة الأصلية")}
        </span>

        <div className="relative min-w-[220px] flex-1 sm:max-w-[300px]">
          <Input
            value={term}
            onChange={(e) => {
              onTermChange(e.target.value);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onBlur={() => setTimeout(() => setOpen(false), 120)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                onSubmit();
                setOpen(false);
              }
            }}
            placeholder={t("cashier.search.placeholder", "رقم الفاتورة أو اسم الصنف أو لونه أو كوده")}
            className="num h-8 pe-8 text-[12px] font-semibold"
            aria-label={t("cashier.search.title", "بحث عن الفاتورة الأصلية")}
          />
          {term && (
            <button
              type="button"
              onClick={() => {
                onClear();
                setOpen(true);
              }}
              aria-label={t("cashier.search.clear", "مسح البحث")}
              className="absolute end-1.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}

          {showList && (
            <ul className="absolute start-0 top-full z-20 mt-1 max-h-56 w-full overflow-y-auto scroll-slim rounded-lg border border-border bg-popover p-1 shadow-lg">
              {searching && matches.length === 0 ? (
                <li className="flex items-center gap-2 px-2 py-2 text-[12px] font-semibold text-muted-foreground" role="status">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  {t("cashier.search.searching", "جارٍ البحث عن الفاتورة…")}
                </li>
              ) : matches.length === 0 ? (
                <li className="px-2 py-2 text-start">
                  <span className="block text-[12px] font-bold text-foreground">{t("cashier.search.noMatches", "لا توجد فاتورة مطابقة لبحثك")}</span>
                  <span className="block text-[11px] text-muted-foreground">{t("cashier.search.noMatchesHint", "اتأكد من رقم الفاتورة أو اسم الصنف ولونه، أو امسح البحث وشوف الفواتير الأخيرة.")}</span>
                  <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { onClear(); setOpen(true); }} className="mt-1 text-[11px] font-bold text-primary underline">{t("cashier.search.clear", "مسح البحث")}</button>
                </li>
              ) : matches.map((inv) => (
                <li key={inv.id}>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => {
                      onPick(inv);
                      setOpen(false);
                    }}
                    className="flex w-full items-center justify-between gap-3 rounded-md px-2 py-1.5 text-start transition-colors hover:bg-accent"
                  >
                    <span className="min-w-0">
                      <span className="num block text-[12px] font-bold">{inv.number}</span>
                      <span className="num block text-[10px] text-muted-foreground">
                        {inv.customerName} • {fmtDateTime(inv.date)}
                      </span>
                    </span>
                    <span className="num shrink-0 text-[11px] font-semibold">{fmtMoney(inv.total)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <Button size="sm" className="h-8 gap-1.5" onClick={onSubmit} disabled={searching}>
          {searching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
          {t("cashier.search.button", "بحث")}
        </Button>

        {invoice && (
          <>
            <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md bg-accent/60 px-2 py-1 text-[11px]">
              <span className="num font-bold text-foreground">{invoice.number}</span>
              <span className="text-muted-foreground">
                {t("cashier.search.customer", "العميل:")} <span className="font-semibold text-foreground">{invoice.customerName}</span>
              </span>
              {invoice.customerPhone ? <span className="num text-muted-foreground">{invoice.customerPhone}</span> : null}
              <span className="num text-muted-foreground">{fmtDateTime(invoice.date)}</span>
              <span className="num font-semibold text-foreground">{fmtMoney(invoice.total)}</span>
              <Badge variant="secondary" className="num">
                {t("cashier.shared.piecesCount", { n: fmtInt(invoice.pieces), _fallback: "{n} قطعة" })}
              </Badge>
            </span>
            <Button variant="ghost" size="sm" className="h-8 text-[12px] text-muted-foreground" onClick={onClear}>
              <X className="h-3.5 w-3.5" />
              {t("cashier.search.changeInvoice", "تغيير الفاتورة")}
            </Button>
          </>
        )}

        {!invoice && !error && (
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
            <span>{t("cashier.search.hint", "ابحث برقم الفاتورة أو اسم الصنف ولونه أو هاتف العميل أو امسح باركود قطعة من الفاتورة.")}</span>
            {quickPicks.length > 0 && (
              <span className="flex flex-wrap items-center gap-1">
                <span className="font-semibold">{t("cashier.search.recentReady", "فواتير أخيرة جاهزة للإرجاع:")}</span>
                {quickPicks.map((inv) => (
                  <button
                    key={inv.id}
                    type="button"
                    onClick={() => onPick(inv)}
                    title={t("cashier.search.customerPieces", { name: inv.customerName, n: inv.pieces, _fallback: "{name} — {n} قطعة" })}
                    className="num rounded-md border border-border bg-muted/60 px-1.5 py-0.5 font-bold text-foreground transition-colors hover:border-primary hover:bg-accent"
                  >
                    {inv.number}
                  </button>
                ))}
              </span>
            )}
          </span>
        )}

        {error && (
          <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-rose-600">
            <TriangleAlert className="h-3.5 w-3.5" />
            {error}
          </span>
        )}
      </div>
    </div>
  );
}