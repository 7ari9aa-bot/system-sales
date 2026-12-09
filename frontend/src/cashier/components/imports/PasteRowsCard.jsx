import { useMemo, useState } from "react";
import { ClipboardPaste, Loader2 } from "lucide-react";
import SectionCard from "@/cashier/components/ui-kit/SectionCard";
import { previewPaste } from "@/cashier/lib/pastePreview";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

// اللصق المباشر: التاجر بياخد خلاياه من Excel ويلزقها هنا. المعاينة فورية (أعمدة مفهومة، سعر مش
// رقم، SKU مكرر) وبعدها الصفوف بتبقى جلسة استيراد عادية — نفس المراجعة والتحقق والتنفيذ.
export default function PasteRowsCard({ busy, error, onPaste }) {
  const [text, setText] = useState("");
  const [local, setLocal] = useState("");
  const preview = useMemo(() => previewPaste(text), [text]);
  const message = local || error;

  function submit() {
    setLocal("");
    if (!preview.ready) {
      setLocal(preview.problems[0]?.message ?? "الصق الصفوف الأول");
      return;
    }
    if (preview.problems.length) {
      setLocal(`توجد ${preview.problems.length} مشكلة في اللصق. صحّحها أو ارفع الملف إن كان أسهل.`);
      return;
    }
    onPaste(text);
  }

  return (
    <SectionCard
      title="أو الصق الصفوف من ملف Excel"
      description="انسخ الخلايا مع سطر العناوين والصقها هنا: اسم المنتج، المقاس، اللون، السعر، كود الصنف (SKU)، الكمية"
    >
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={5}
        spellCheck={false}
        aria-label="الصق صفوف المنتجات"
        placeholder={"اسم المنتج\tالمقاس\tاللون\tالسعر\tSKU\tالكمية\nتيشيرت قطن\tM\tأسود\t250\tTEE-M\t4"}
        className="w-full resize-y rounded-xl border border-border bg-background px-3 py-2 font-mono text-[12px] leading-6 text-foreground outline-none transition-[border-color,box-shadow] focus:border-primary focus:shadow-[0_0_0_3px_rgba(232,118,26,.15)]"
      />

      <div className="mt-3 overflow-hidden rounded-none border border-border">
          <div className="flex flex-wrap items-center justify-between gap-[3px] border-b border-border bg-background px-3 py-2 text-[12px] text-muted-foreground">
            <span>
              {preview.rows.length} سطر · {preview.productCount} منتج ·{" "}
              {preview.problems.length ? `${preview.problems.length} مشكلة` : "لا توجد مشاكل ظاهرة"}
            </span>
            <span className="text-muted-foreground">الأعمدة المفهومة: {preview.columns?.length ?? 0}</span>
          </div>
          <div className="overflow-auto scroll-slim" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
            <table className="w-full border-collapse text-[12px]">
              <thead className="sticky top-0 z-10 bg-card text-muted-foreground">
                <tr>
                  <th className="h-8 px-2.5 py-0 text-right font-semibold">سطر</th>
                  <th className="h-8 px-2.5 py-0 text-right font-semibold">المنتج</th>
                  <th className="h-8 px-2.5 py-0 text-right font-semibold">كود الصنف (SKU)</th>
                  <th className="h-8 px-2.5 py-0 text-right font-semibold">لون / مقاس</th>
                  <th className="h-8 px-2.5 py-0 text-right font-semibold">السعر</th>
                  <th className="h-8 px-2.5 py-0 text-right font-semibold">الكمية</th>
                </tr>
              </thead>
              <tbody>
                {preview.rows.slice(0, 50).map((row) => (
                  <tr key={row.line} className="border-t border-[#f2eee9]">
                    <td className="h-[34px] px-2.5 py-0 text-muted-foreground">{row.line}</td>
                    <td className="h-[34px] px-2.5 py-0">{row.title || "—"}</td>
                    <td className="h-[34px] px-2.5 py-0">{row.sku || "—"}</td>
                    <td className="h-[34px] px-2.5 py-0">{[row.color, row.size].filter(Boolean).join(" / ") || "—"}</td>
                    <td className="h-[34px] px-2.5 py-0">{row.price || "—"}</td>
                    <td className="h-[34px] px-2.5 py-0">{row.quantity || "—"}</td>
                  </tr>
                ))}
                <TableFillerRows
                  rowCount={Math.min(preview.rows.length, 50)}
                  columns={5}
                  rowClassName="border-t border-[#f2eee9] text-[#a9a29a]/70"
                />
              </tbody>
            </table>
          </div>
      </div>

      {preview.problems.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1 rounded-xl border border-[#f2ddb6] bg-[#fdf3e4] px-3 py-2 text-[12px] text-[#96631a]">
          {preview.problems.slice(0, 6).map((problem) => (
            <li key={`${problem.line}-${problem.message}`}>
              سطر {problem.line}: {problem.message}
            </li>
          ))}
          {preview.problems.length > 6 && <li>و{preview.problems.length - 6} مشكلة كمان…</li>}
        </ul>
      )}

      {message && <p className="mt-3 text-[12px] font-semibold text-[#B42318]">{message}</p>}

      <div className="mt-4 flex flex-wrap items-center gap-[3px]">
        <button
          type="button"
          onClick={submit}
          disabled={busy || !preview.ready}
          className="inline-flex h-11 items-center gap-[3px] rounded-xl border px-5 text-[14px] font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-50 border-primary bg-[#A94C08] text-white hover:border-[#8F4006] hover:bg-[#8F4006]"
        >
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ClipboardPaste className="h-4 w-4" />}
          {busy ? "جاري التحويل…" : "حوّلها لمراجعة الاستيراد"}
        </button>
        <button
          type="button"
          onClick={() => setText("")}
          className="inline-flex h-11 items-center gap-[3px] rounded-xl border px-4 text-[13px] font-semibold transition-colors border-border bg-card text-foreground hover:border-primary hover:text-primary"
        >
          مسح
        </button>
      </div>
    </SectionCard>
  );
}
