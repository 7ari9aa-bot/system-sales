import SectionCard from "@/cashier/components/ui-kit/SectionCard";
import { STATUS_LABEL, importErrorText } from "@/cashier/api/importCenter";
import { fmtDateTime, fmtInt } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

/**
 * آخر الاستيرادات — the recent-imports list the backend and the query
 * hook always had (`GET /imports/sessions`, useRecentImports) with no
 * surface: a merchant who left mid-import had no way back to the session
 * that was running, or to see what the last file did. Each row reopens
 * its session in the same flow (?s=<id>); figures are the server's own
 * stats, never counted here.
 */
export default function RecentImportsCard({ query, onOpen }) {
  const t = useOptionalT();
  const rows = query?.data ?? [];

  return (
    <SectionCard
      title={t("imp.recent.title", "آخر الاستيرادات")}
      description={t("imp.recent.desc", "افتح أي استيراد سابق لمتابعته أو مراجعة نتيجته.")}
    >
      {query?.isPending ? (
        <p className="text-[13px] text-muted-foreground" role="status">
          {t("imp.recent.loading", "جارٍ تحميل آخر الاستيرادات…")}
        </p>
      ) : query?.isError ? (
        <p className="text-[13px] text-[var(--ds-danger)]" role="alert">
          {importErrorText(query.error)}{" "}
          <button type="button" className="underline" onClick={() => query.refetch()}>
            {t("imp.recent.retry", "إعادة المحاولة")}
          </button>
        </p>
      ) : rows.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          {t("imp.recent.empty", "لا استيرادات سابقة بعد. أول ملف ترفعه سيظهر هنا.")}
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((row) => {
            const applied = Number(row.stats?.applied ?? 0);
            const failed = Number(row.stats?.failed ?? 0);
            return (
              <li key={row.id}>
                <button
                  type="button"
                  onClick={() => onOpen(row.id)}
                  className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-2 py-2.5 text-start hover:bg-muted/50"
                >
                  <span className="min-w-0 flex-1 truncate text-[13px] font-semibold" dir="auto">
                    {row.file_name || t("imp.recent.unnamed", "استيراد بدون اسم ملف")}
                  </span>
                  <span className="rounded-md bg-muted px-1.5 py-0.5 text-[11px] font-semibold text-muted-foreground">
                    {STATUS_LABEL[row.status] ?? row.status}
                  </span>
                  {(applied > 0 || failed > 0) && (
                    <span className="num text-[11.5px] text-muted-foreground">
                      {t("imp.recent.applied", { n: fmtInt(applied), _fallback: "طُبّق {n} صف" })}
                      {failed > 0
                        ? ` • ${t("imp.recent.failed", { n: fmtInt(failed), _fallback: "فشل {n}" })}`
                        : ""}
                    </span>
                  )}
                  <span className="num text-[11.5px] text-muted-foreground">
                    {row.created_at ? fmtDateTime(row.created_at) : "—"}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </SectionCard>
  );
}
