import { ExternalLink, Printer, X } from "lucide-react";
import { Link } from "react-router-dom";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { detailText } from "@/cashier/api/activityAdapter";
import { useActivity } from "@/cashier/api/useActivity";
import { ACTIVITY_TYPES, fmtDateTime, fmtInt, fmtMoneyOrDash } from "@/cashier/lib/format";

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// درج تفاصيل العملية: مين عملها ومين اعتمدها وإمتى، قبل ← بعد، السبب، رابط المستند،
// والعمليات المرتبطة (نفس المستند)، وطباعة قسيمة للعملية الواحدة.
export default function ActivityDetailDrawer({ row, onClose, onActor }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const L = (k, ar, vars) => localize(t, `cashier.activity.${k}`, ar, vars);
  const related = useActivity({ term: row?.doc ?? "" }, { enabled: Boolean(row?.doc) });

  if (!row) return null;
  const kindLabel = localize(t, `cashier.activity.type.${row.type}`, ACTIVITY_TYPES[row.type]?.label ?? row.type);
  const relatedRows = (related.data?.pages ?? [])
    .flatMap((p) => p.rows)
    .filter((r) => r.id !== row.id)
    .slice(0, 8);

  const printSlip = () => {
    const w = window.open("", "_blank", "width=520,height=640");
    if (!w) return;
    const lines = [
      [L("col.operation", "العملية"), kindLabel],
      [L("col.doc", "المستند"), row.doc],
      [L("col.datetime", "التاريخ والوقت"), fmtDateTime(row.date)],
      [L("col.employee", "الموظف"), row.employee || L("unknown", "غير معروف")],
      [L("detail.approver", "المعتمِد"), row.approver || "—"],
      [L("detail.subject", "الموضوع"), row.subject || "—"],
      [L("detail.before", "قبل"), row.before ?? "—"],
      [L("detail.after", "بعد"), row.after ?? "—"],
      [L("col.value", "القيمة"), row.quantity != null ? `${row.quantity}` : fmtMoneyOrDash(row.amount)],
      [L("detail.reason", "السبب"), row.reason || "—"],
      [L("col.details", "التفاصيل"), detailText(row, lang)],
    ];
    w.document.write(
      `<!doctype html><html lang="${lang}" dir="${lang === "en" ? "ltr" : "rtl"}"><head><meta charset="utf-8">` +
        `<title>${esc(L("pageTitle", "سجل العمليات"))}</title>` +
        `<style>body{font-family:system-ui,sans-serif;padding:24px;color:black}h1{font-size:18px}` +
        `table{border-collapse:collapse;width:100%}td{border:1px solid silver;padding:6px 8px;font-size:13px}` +
        `td:first-child{background:whitesmoke;font-weight:600;width:35%}</style></head><body>` +
        `<h1>${esc(L("pageTitle", "سجل العمليات"))} — ${esc(row.doc)}</h1><table>` +
        lines.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("") +
        `</table></body></html>`,
    );
    w.document.close();
    w.focus();
    w.print();
  };

  const field = (label, value) => (
    <div className="flex items-baseline justify-between gap-3 border-b border-border py-1.5 last:border-0">
      <dt className="shrink-0 text-[11px] text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-end text-[12.5px] font-medium text-foreground">{value}</dd>
    </div>
  );

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label={kindLabel}>
      <button type="button" aria-label={L("detail.close", "إغلاق")} className="absolute inset-0 cursor-pointer bg-black/35" onClick={onClose} />
      <aside className="absolute inset-y-0 end-0 flex w-full max-w-[400px] flex-col border-s border-border bg-surface-subtle shadow-xl">
        <header className="flex items-center gap-2 border-b border-border bg-accent-soft px-3.5 py-2.5">
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-[14px] font-bold text-foreground">{kindLabel}</h2>
            <p className="num truncate text-[11.5px] text-muted-foreground">{row.doc} • {fmtDateTime(row.date)}</p>
          </div>
          {row.severity === "exception" ? (
            <span className="shrink-0 rounded-full bg-destructive px-2 py-0.5 text-[10.5px] font-bold text-white">
              {L("detail.exception", "استثناء")}
            </span>
          ) : null}
          <button type="button" onClick={onClose} aria-label={L("detail.close", "إغلاق")}
            className="min-h-9 min-w-9 cursor-pointer rounded-md p-1.5 hover:bg-accent-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </header>

        <div className="scroll-slim min-h-0 flex-1 overflow-y-auto px-3.5 py-2">
          <p className="py-1 text-[12.5px] leading-6 text-foreground">{detailText(row, lang)}</p>
          <dl>
            {field(L("col.employee", "الموظف"),
              row.employeeId ? (
                <button type="button" className="cursor-pointer font-semibold text-primary hover:underline"
                  onClick={() => onActor(row.employeeId)}>
                  {row.employee || L("unknown", "غير معروف")}
                </button>
              ) : (row.employee || L("unknown", "غير معروف")))}
            {field(L("detail.approver", "المعتمِد"), row.approver || "—")}
            {field(L("detail.subject", "الموضوع"), row.subject || "—")}
            {field(L("col.value", "القيمة"),
              row.quantity != null
                ? L("pieces", "{n} قطعة", { n: fmtInt(row.quantity) })
                : fmtMoneyOrDash(row.amount))}
            {row.valuePct != null ? field(L("detail.pct", "النسبة"), `${row.valuePct}%`) : null}
            {field(L("detail.reason", "السبب"), row.reason || "—")}
          </dl>

          {row.before != null || row.after != null ? (
            <table className="mt-3 w-full border-collapse text-[12px]">
              <thead>
                <tr className="bg-pill text-pill-foreground">
                  <th className="px-2 py-1.5 text-start font-semibold">{L("detail.before", "قبل")}</th>
                  <th className="px-2 py-1.5 text-start font-semibold">{L("detail.after", "بعد")}</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border border-border bg-accent-soft">
                  <td className="num break-all px-2 py-1.5">{row.before ?? "—"}</td>
                  <td className="num break-all px-2 py-1.5 font-semibold">{row.after ?? "—"}</td>
                </tr>
              </tbody>
            </table>
          ) : null}

          <h3 className="mt-4 text-[12px] font-bold text-foreground">{L("detail.related", "عمليات مرتبطة بنفس المستند")}</h3>
          {related.isLoading ? (
            <p role="status" className="py-2 text-[12px] text-muted-foreground">{L("loading", "جارٍ تحميل العمليات…")}</p>
          ) : relatedRows.length === 0 ? (
            <p className="py-2 text-[12px] text-muted-foreground">{L("detail.noRelated", "لا توجد عمليات أخرى على نفس المستند.")}</p>
          ) : (
            <ul className="divide-y divide-border">
              {relatedRows.map((r) => (
                <li key={r.id} className="flex items-baseline justify-between gap-2 py-1.5 text-[12px]">
                  <span className="min-w-0 truncate">
                    {localize(t, `cashier.activity.type.${r.type}`, ACTIVITY_TYPES[r.type]?.label ?? r.type)}
                    {" • "}{detailText(r, lang)}
                  </span>
                  <span className="num shrink-0 text-muted-foreground">{fmtDateTime(r.date)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <footer className="flex gap-2 border-t border-border bg-accent-soft px-3.5 py-2.5">
          {row.link ? (
            <Link to={row.link}
              className="inline-flex min-h-10 flex-1 items-center justify-center gap-1.5 rounded-lg bg-primary px-3 text-[12.5px] font-bold text-white hover:bg-primary/90 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
              <ExternalLink className="h-4 w-4" aria-hidden="true" />
              {L("detail.openDoc", "فتح المستند")}
            </Link>
          ) : null}
          <button type="button" onClick={printSlip}
            className="inline-flex min-h-10 flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-border bg-surface-subtle px-3 text-[12.5px] font-semibold hover:border-primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
            <Printer className="h-4 w-4" aria-hidden="true" />
            {L("detail.printSlip", "طباعة القسيمة")}
          </button>
        </footer>
      </aside>
    </div>
  );
}
