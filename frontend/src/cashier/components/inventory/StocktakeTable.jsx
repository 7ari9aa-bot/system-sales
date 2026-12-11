import { useEffect, useRef, useState } from "react";
import { BadgeCheck, FileSpreadsheet, Save, XCircle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import { Input } from "@/cashier/components/ui/input";
import SectionCard from "@/cashier/components/ui-kit/SectionCard";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import { colorHex } from "@/cashier/lib/uiConstants";
import { changedCounts, commitDecision, countsToSave, diffOf, parseCount, sheetTotals, stocktakeErrorMessage } from "@/cashier/api/stocktakeAdapter";
import { scanRefusal, scanToCount } from "@/cashier/lib/stocktakeScan";
// createCountQueue is used by the count queue below; without this import the whole stocktake
// screen died on "createCountQueue is not defined" before a single row could be listed.
import { createCountQueue } from "@/cashier/api/stocktakeQueue";
import { useApproveStocktake, useCancelStocktake, useSaveCounts } from "@/cashier/api/useStocktake";
import { arabicCount, fmtInt } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { cn } from "@/cashier/lib/utils";
import { TableFillerRows } from "@/lib/tableDensity";

const SIGNED = (n) => (n > 0 ? `+${fmtInt(n)}` : fmtInt(n));

// جدول الجرد: يقارن الكمية وقت بدء الجرد بما عدّه الموظف. الخلية الفارغة = لم تُعدّ بعد (وليست صفرًا).
export default function StocktakeTable({ sheet, known = [] }) {
  // typed text per variant; undefined = untouched, "" = cleared (not counted)
  const [typed, setTyped] = useState({});
  const [diffOnly, setDiffOnly] = useState(false);
  const [scan, setScan] = useState("");
  const [scanMsg, setScanMsg] = useState("");
  const scanRef = useRef(null);
  // Scans are saved on their own so an hour of counting is never lost with the tab. They are
  // gathered for a couple of seconds first: one request per scan would fight the scanner. The
  // queue owns its timer, and a manual save or an approve DRAINS it (see stocktakeQueue), so the
  // same line can never be saved twice.
  const queue = useRef(null);
  const save = useSaveCounts(sheet.id);
  const approve = useApproveStocktake(sheet.id);
  const cancel = useCancelStocktake(sheet.id);
  const open = sheet.status === "OPEN";

  // a refetch brings the server's version: drop what was typed once it is saved
  useEffect(() => setTyped({}), [sheet.rows]);

  const parsed = {};
  const bad = new Set();
  for (const r of sheet.rows) {
    if (typed[r.id] === undefined) continue;
    try {
      parsed[r.id] = parseCount(typed[r.id]);
    } catch {
      bad.add(r.id);
    }
  }
  const rows = sheet.rows.map((r) => (r.id in parsed ? { ...r, actual: parsed[r.id] } : r));
  const totals = sheetTotals(rows);
  const pending = changedCounts(rows, sheet);
  const visible = diffOnly ? rows.filter((r) => (diffOf(r) ?? 0) !== 0) : rows;
  const busy = save.isPending || approve.isPending || cancel.isPending;

  // the latest typed rows, so a scan-triggered save never leaves them behind
  const pendingRef = useRef(pending);
  pendingRef.current = pending;

  // The queue is built once and reads the latest typed rows through the ref, so a scan-triggered
  // save never leaves them behind.
  if (!queue.current) {
    queue.current = createCountQueue({
      merge: (queuedCounts) => countsToSave(pendingRef.current, queuedCounts),
      onSave: (counts) => save.mutateAsync(counts),
      onError: (e) => toast.error(stocktakeErrorMessage(e)),
    });
  }

  /**
   * Save everything that is waiting, INCLUDING the request a scan already started.
   *
   * `drain()` alone emptied the queue and returned at once, so pressing Save or Approve while a
   * scan-triggered request was still on the wire could reach the server first, and the count it
   * depended on landed afterwards against a sheet that had already been closed. `flushAndWait`
   * awaits the in-flight save, then sends what is still queued, and says whether it all landed.
   */
  const saveNow = async () => {
    if (bad.size) {
      toast.error("صحّح الكميات المحددة بالأحمر أولًا");
      return false;
    }
    if (!open) {
      toast.error("هذه الجردة معتمدة أو ملغاة، لا يمكن حفظ عدّ جديد");
      return false;
    }
    // A failure is reported by the queue's own onError, once, with the server's message.
    return queue.current.flushAndWait();
  };

  function queueSave(variantId, qty) {
    if (!open) return; // an approved or cancelled sheet takes no counts
    queue.current.push(variantId, qty);
  }

  /**
   * A typed count is saved when the piece is FINISHED, not when the sheet is: the server stamps
   * ``counted_at`` on the save, so holding an hour of typing until "Save" recorded an hour of
   * counts as if they were all taken at the end. Blur (or Enter, which blurs) commits the line.
   */
  function commitTyped(variantId, raw) {
    if (!open) return;
    const line = sheet.rows.find((r) => r.id === variantId);
    const decision = commitDecision(raw, line?.actual ?? null);
    if (!decision.send) return; // still being typed, or the server already holds this figure
    queueSave(variantId, decision.qty);
  }

  // Leaving the screen must not leave a timer behind that fires into a component that no longer
  // shows the sheet, and must not drop a count the cashier already took: `dispose` now flushes.
  useEffect(() => () => queue.current?.dispose(), []);

  // An approved or cancelled sheet refuses further counts at the queue itself, not only in the UI.
  useEffect(() => {
    if (!open) queue.current?.close();
  }, [open]);

  // A scanner types the code and presses Enter: the line is found by barcode, SKU, or a unique
  // partial match, and its count goes up by one from whatever is already there.
  function onScan() {
    if (!open) return;
    const out = scanToCount(rows, scan, { known });
    if (out.kind === "hit") {
      setTyped((prev) => ({ ...prev, [out.row.id]: String(out.qty) }));
      queueSave(out.row.id, out.qty);
      setScanMsg(`تم عدّ ${out.row.productName}${out.row.size ? ` مقاس ${out.row.size}` : ""}: ${out.qty}`);
      setScan("");
      scanRef.current?.focus();
      return;
    }
    setScanMsg(scanRefusal(out.kind, scan) ?? "");
  }

  async function onSave() {
    const idle = pending.length === 0 && !queue.current.scheduled && !queue.current.saving;
    if (idle) return toast.info("لا توجد تغييرات للحفظ");
    if (await saveNow()) toast.success("تم حفظ الجرد، يمكن متابعته لاحقًا");
  }

  async function onApprove() {
    if (!(await saveNow())) return;
    approve.mutate(undefined, {
      onSuccess: (r) => toast.success(`تم اعتماد الجرد: عُدّل ${fmtInt(r.adjusted)} بندًا، وتُرك ${fmtInt(r.not_counted)} بندًا لم يُعدّ`),
      onError: (e) => toast.error(stocktakeErrorMessage(e, "approve")),
    });
  }

  function onCancel() {
    cancel.mutate(undefined, {
      onSuccess: () => toast.success("أُلغي الجرد ولم تتغير أي أرصدة"),
      onError: (e) => toast.error(stocktakeErrorMessage(e)),
    });
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { label: "إجمالي الأصناف في الجرد", value: arabicCount(totals.total, { zero: "لا أصناف ومقاسات", one: "صنف ومقاس واحد", two: "صنفان ومقاسان", few: "أصناف ومقاسات", many: "صنفًا ومقاسًا" }) },
          { label: "تم عدّها حتى الآن", value: `${fmtInt(totals.counted)} من ${fmtInt(totals.total)}` },
          { label: "أصناف بها فرق (عجز أو زيادة)", value: arabicCount(totals.withDiff, { zero: "لا أصناف", one: "صنف واحد", two: "صنفان", few: "أصناف", many: "صنفًا" }) },
          { label: "صافي فرق القطع", value: SIGNED(totals.net) },
        ].map((s) => (
          <div key={s.label} className="rounded-xl border border-border rounded-2xl border border-border bg-card shadow-card px-4 py-3 card-soft">
            <p className="text-[11px] text-muted-foreground">{s.label}</p>
            <p className="num mt-1 font-heading text-base font-bold">{s.value}</p>
          </div>
        ))}
      </div>

      <SectionCard
        title={open ? "جرد المخزون الفعلي" : sheet.status === "APPROVED" ? "جرد معتمد" : "جرد ملغى"}
        description={
          open
            ? "أدخل الكمية الفعلية بعد العدّ. الخانة الفارغة تعني أنك لم تعدّ هذا الصنف بعد، ولن يتغير رصيده في النظام."
            : "هذا الجرد مغلق ولا يمكن تعديله."
        }
        noPadding
        action={
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-3 text-xs text-muted-foreground">
              <input type="checkbox" checked={diffOnly} onChange={(e) => setDiffOnly(e.target.checked)} className="h-3.5 w-3.5 accent-orange-500" />
              عرض الأصناف التي بها فرق فقط
            </label>
            <Button
              variant="outline"
              size="sm"
              className="h-8 gap-3"
              onClick={() => {
                exportCsv(
                  "ورقة-الجرد.csv",
                  [
                    { header: "المنتج", key: "productName" },
                    { header: "كود الصنف (SKU)", key: "sku" },
                    { header: "اللون", key: "color" },
                    { header: "المقاس", key: "size" },
                    { header: "الكمية المسجلة في النظام", key: "stock" },
                    { header: "الكمية الفعلية بعد العد", value: (r) => (r.actual === null ? "" : r.actual) },
                    { header: "فرق الكمية", value: (r) => (diffOf(r) === null ? "" : diffOf(r)) },
                  ],
                  rows,
                );
                toast.success("تم تصدير ورقة الجرد بنجاح");
              }}
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              تصدير ملف Excel
            </Button>
          </div>
        }
      >
        {open && (
          <div className="flex flex-wrap items-center gap-3 border-b border-border bg-muted/30 px-4 py-2.5">
            <label htmlFor="stocktake-scan" className="text-xs font-semibold">العد السريع بالباركود:</label>
            <input
              id="stocktake-scan"
              ref={scanRef}
              value={scan}
              onChange={(e) => setScan(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  onScan();
                }
              }}
              placeholder="امسح الباركود أو اكتب الكود…"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="off"
              spellCheck={false}
              className="num h-8 w-56 rounded-md border border-input bg-background px-2 text-center text-[13px] font-semibold outline-none focus:ring-1 focus:ring-ring"
              aria-label="باركود العدّ"
            />
            <Button type="button" size="sm" className="h-8" onClick={onScan} disabled={!scan.trim()}>
              عدّ
            </Button>
            {scanMsg ? (
              <p role="status" className="text-[11px] font-semibold text-muted-foreground">{scanMsg}</p>
            ) : (
              <p className="text-[11px] text-muted-foreground">كل مسح ضوئي يزيد العدد بمقدار واحد، ويتم الحفظ تلقائياً وبشكل فوري.</p>
            )}
          </div>
        )}

        <div className="overflow-auto scroll-slim">
          <table className="w-full min-w-[820px] text-sm">
            <thead className="sticky top-0 z-10">
              <tr className="bg-muted text-xs text-muted-foreground">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">المنتج</th>
                <th className="h-8 px-2.5 py-0 text-start font-semibold">اللون / المقاس</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية وقت بدء الجرد</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">الكمية الفعلية</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">الفرق</th>
                <th className="h-8 px-2.5 py-0 text-center font-semibold">حالة البند</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {visible.map((row, index) => {
                const diff = diffOf(row);
                const invalid = bad.has(row.id);
                return (
                  <tr key={row.id} className={cn("transition-colors", diff !== null && diff !== 0 && "bg-amber-50/40")}>
                    <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                    <td className="h-[34px] px-2.5 py-0 font-medium">{row.productName}</td>
                    <td className="h-[34px] px-2.5 py-0">
                      <span className="flex items-center gap-3 text-xs text-muted-foreground">
                        <ColorSwatch color={row.color} hex={colorHex(row.color)} />
                        <span>{row.size ? `مقاس ${row.size}` : "بدون مقاس"}</span>
                      </span>
                    </td>
                    <td className="num h-[34px] px-2.5 py-0 text-center">
                      {row.stock}
                      {row.drift !== 0 && open && (
                        <span className="mt-0.5 block text-[10px] font-normal text-muted-foreground" title="تغير الرصيد منذ بدء الجرد (مبيعات أو توريد)">
                          الآن {row.current}
                        </span>
                      )}
                    </td>
                    <td className="h-[34px] px-2.5 py-0 text-center">
                      <Input
                        inputMode="numeric"
                        disabled={!open || busy}
                        value={typed[row.id] ?? (row.actual === null ? "" : String(row.actual))}
                        placeholder="لم يُعدّ"
                        aria-invalid={invalid}
                        onChange={(e) => setTyped((prev) => ({ ...prev, [row.id]: e.target.value }))}
                        onBlur={(e) => commitTyped(row.id, e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") e.currentTarget.blur();
                        }}
                        className={cn("num mx-auto h-8 w-24 text-center", invalid && "border-rose-500")}
                      />
                    </td>
                    <td className={cn("num h-[34px] px-2.5 py-0 text-center font-bold", !diff ? "text-muted-foreground" : diff > 0 ? "text-emerald-600" : "text-rose-600")}>
                      {diff === null ? "" : diff === 0 ? "—" : SIGNED(diff)}
                    </td>
                    <td className="h-[34px] px-2.5 py-0 text-center">
                      {diff === null ? (
                        <StatusBadge kind="inventory" value="in" label="لم يُعدّ" />
                      ) : (
                        <StatusBadge kind="inventory" value={diff === 0 ? "in" : "low"} label={diff === 0 ? "مطابق" : "يحتاج تسوية"} />
                      )}
                    </td>
                  </tr>
                );
              })}
              <TableFillerRows rowCount={visible.length} columns={6} ariaHidden />
            </tbody>
          </table>
        </div>
        {visible.length === 0 && <p className="px-2.5 py-1.5 text-center text-xs text-muted-foreground">لا توجد بنود</p>}

        {open && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3">
            <p className="text-xs text-muted-foreground">
              {arabicCount(totals.notCounted, { zero: "لا أصناف لم تُعدّ", one: "صنف واحد لم يُعدّ ولن يتغير رصيده", two: "صنفان لم يُعدّا ولن يتغير رصيدهما", few: "أصناف لم تُعدّ ولن يتغير رصيدها", many: "صنفًا لم يُعدّ ولن يتغير رصيده" })}. لا تتغير الأرصدة في النظام إلا بعد الضغط على اعتماد التسوية.
            </p>
            <div className="flex gap-3">
              <Button variant="ghost" className="gap-3 text-rose-600" disabled={busy} onClick={onCancel}>
                <XCircle className="h-4 w-4" />
                إلغاء الجرد
              </Button>
              <Button variant="outline" className="gap-3" disabled={busy || pending.length === 0} onClick={onSave}>
                <Save className="h-4 w-4" />
                حفظ مؤقت
              </Button>
              <Button className="gap-3 font-bold" disabled={busy || totals.counted === 0} onClick={onApprove}>
                <BadgeCheck className="h-4 w-4" />
                اعتماد التسوية وتحديث الأرصدة
              </Button>
            </div>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
