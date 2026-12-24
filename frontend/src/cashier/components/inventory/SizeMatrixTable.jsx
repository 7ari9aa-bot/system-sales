import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, CheckCircle2, Layers, Package, PackageX } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { Badge } from "@/cashier/components/ui/badge";
import { sizeRank } from "@/cashier/lib/variantPicker";
import { arabicCount, fmtInt } from "@/cashier/lib/format";
import { TableFillerRows } from "@/lib/tableDensity";
import { useOptionalT } from "@/lib/i18n";

/**
 * مصفوفة المقاسات والنواقص لتجار الملابس.
 * تتيح فحص الموديلات بنظرة واحدة، وتحديد المقاسات المكسورة (Broken Curves) التي نفدت من الرف.
 */
export default function SizeMatrixTable({ rows = [], onOpenModel, emptyHint = "", matchedOnly = false }) {
  const t = useOptionalT();
  const [filterBrokenOnly, setFilterBrokenOnly] = useState(false);
  const [shown, setShown] = useState(40);

  // تجميع الصفوف حسب الموديل
  const modelMatrix = useMemo(() => {
    const map = new Map();

    for (const v of rows) {
      // One row per model+colour: aggregating colours made a size chip
      // sum beige+grey, so «بيج» stock could not be read off the matrix.
      const modelKey = `${v.productId || v.productName}::${v.color || ""}`;
      if (!map.has(modelKey)) {
        map.set(modelKey, {
          id: String(v.productId || v.productName),
          rowKey: modelKey,
          color: v.color || "",
          name: v.productName || "موديل بلا اسم",
          season: v.season || "—",
          material: v.material || "—",
          colors: new Set(),
          variantsBySize: new Map(),
          totalStock: 0,
          totalIncoming: 0,
          outCount: 0,
          lowCount: 0,
          totalVariants: 0,
        });
      }

      const item = map.get(modelKey);
      if (v.color) item.colors.add(v.color);
      const sizeName = String(v.size || "مقاس واحد").trim();
      const currentSizeList = item.variantsBySize.get(sizeName) || [];
      currentSizeList.push(v);
      item.variantsBySize.set(sizeName, currentSizeList);

      const st = Number(v.stock) || 0;
      item.totalStock += st;
      item.totalIncoming += Number(v.incoming) || 0;
      item.totalVariants += 1;
      // The server's status judges SELLABLE (on hand minus quarantined)
      // against the branch level; recounting from raw on-hand here called
      // a fully quarantined size "in stock" while every other surface
      // called it out.
      if (v.status === "out") item.outCount += 1;
      else if (v.status === "low") item.lowCount += 1;
    }

    return [...map.values()].map((m) => {
      // تصنيف حالة السيريا
      let curveStatus = "balanced"; // سيريا متوازنة
      if (m.totalVariants > 0 && m.outCount >= m.totalVariants) {
        curveStatus = "empty"; // نفد بالكامل
      } else if (m.outCount > 0) {
        curveStatus = "broken"; // مقاسات ناقصة
      } else if (m.lowCount > 0) {
        curveStatus = "low"; // مقاسات قاربت على النفاد
      }

      // ترتيب المقاسات
      const sortedSizes = [...m.variantsBySize.keys()].sort((a, b) => {
        const [ra, rb] = [sizeRank(a), sizeRank(b)];
        return ra[0] - rb[0] || ra[1] - rb[1] || a.localeCompare(b, "ar");
      });

      return {
        ...m,
        curveStatus,
        sortedSizes,
        colorsList: [...m.colors],
      };
    });
  }, [rows]);

  // No second search box here: rows arrive already filtered by the one
  // inventory search above (name/colour/size/code). A local box that only
  // knew name/material/season contradicted it («بيج» found nothing here).
  const filtered = useMemo(
    () => modelMatrix.filter((m) => !filterBrokenOnly || m.curveStatus === "broken"),
    [modelMatrix, filterBrokenOnly],
  );

  const brokenTotal = useMemo(() => {
    return modelMatrix.filter((m) => m.curveStatus === "broken").length;
  }, [modelMatrix]);

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      {/* شريط أدوات مصفوفة المقاسات */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 shadow-xs border-border bg-card">
        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant={filterBrokenOnly ? "default" : "outline"}
            size="sm"
            className="text-xs min-h-9 gap-3 font-semibold"
            onClick={() => setFilterBrokenOnly(!filterBrokenOnly)}
          >
            <AlertCircle className="h-3.5 w-3.5" />
            <span>عرض الموديلات ذات المقاسات الناقصة فقط ({arabicCount(brokenTotal, { zero: "لا موديلات", one: "موديل واحد", two: "موديلان", few: "موديلات", many: "موديلًا" })})</span>
          </Button>

          {filterBrokenOnly && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="text-xs h-8 text-muted-foreground"
              onClick={() => setFilterBrokenOnly(false)}
            >
              مسح التصفية وعرض جميع الموديلات
            </Button>
          )}
          <span className="text-[11px] text-muted-foreground">
            المعروض: {arabicCount(filtered.length, { zero: "لا موديلات", one: "موديل واحد", two: "موديلان", few: "موديلات", many: "موديلًا" })}
            {filterBrokenOnly ? ` من ${arabicCount(modelMatrix.length, { zero: "لا موديلات", one: "موديل واحد", two: "موديلان", few: "موديلات", many: "موديلًا" })}` : ""}
          </span>
        </div>

      </div>

      {/* جدول مصفوفة المقاسات */}
      <div className="min-h-0 flex-1 overflow-auto scroll-slim rounded-xl border border-border bg-white">
        <table className="w-full text-start text-xs">
          <thead className="sticky top-0 z-10">
            <tr className="border-b border-border bg-muted text-muted-foreground">
              <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-semibold">م</th>
              <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("cashier.branch.matrixModelSpecs", "الموديل والمواصفات")}</th>
              <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("cashier.branch.matrixSizeCompleteness", "اكتمال المقاسات")}</th>
              <th className="h-8 px-2.5 py-0 text-start font-semibold">{t("cashier.branch.matrixSizesQty", "المقاسات والكميات المتوفرة في المتجر")}</th>
              <th className="h-8 px-2.5 py-0 text-center font-semibold">{matchedOnly ? t("cashier.branch.matrixMatchedPieces", "قطع المطابق فقط") : t("cashier.branch.matrixTotalPieces", "إجمالي القطع")}</th>
              <th className="h-8 px-2.5 py-0 text-center font-semibold" title={t("cashier.branch.incomingHint", "في الطريق إلى هذا الفرع: تحويلات مشحونة وأوامر شراء مفتوحة، ولا تُحسب على الرف حتى تصل")}>{t("cashier.branch.incomingShort", "وارد")}</th>
              <th className="h-8 px-2.5 py-0 text-end font-semibold">{t("cashier.branch.matrixActions", "الإجراءات")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="h-[34px] px-2.5 py-0 text-center text-muted-foreground">
                  {filterBrokenOnly
                    ? "جميع الموديلات مكتملة المقاسات حاليًا ولا توجد أي مجموعة مقاسات ناقصة!"
                    : emptyHint
                      ? emptyHint
                      : "لا توجد موديلات مطابقة لتصفيات المخزون في الأعلى."}
                </td>
              </tr>
            ) : (
              filtered.slice(0, shown).map((m, index) => (
                <tr key={m.rowKey} className="hover:bg-muted/30 transition-colors">
                  <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                  {/* الموديل */}
                  <td className="h-[34px] px-2.5 py-0 min-w-[200px]">
                    <div className="font-semibold text-foreground text-[13px]">{m.name}</div>
                    {matchedOnly && (
                      <span className="mt-1 inline-block whitespace-nowrap rounded-full bg-[#fff1e6] px-2 py-0.5 text-[10.5px] font-bold text-[#B45309]">المطابق للبحث فقط</span>
                    )}
                    <div className="flex items-center gap-3 mt-1 text-[11px] text-muted-foreground">
                      {m.season !== "—" && <span className="rounded bg-muted px-1.5 py-0.5">{m.season}</span>}
                      {m.material !== "—" && <span>خامة: {m.material}</span>}
                      {m.colorsList.length > 0 && (
                        <span title={m.colorsList.join("، ")}>
                          {arabicCount(m.colorsList.length, { zero: "لا ألوان", one: "لون واحد", two: "لونان", few: "ألوان", many: "لونًا" })}: {m.colorsList.join("، ")}
                        </span>
                      )}
                    </div>
                  </td>

                  {/* حالة السيريا */}
                  <td className="h-[34px] px-2.5 py-0 whitespace-nowrap">
                    {m.curveStatus === "broken" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-destructive/10 px-2.5 py-0.5 text-[11px] font-semibold text-destructive" title="نفد مقاس أو أكثر من هذا الموديل">
                        <AlertCircle className="h-3 w-3" />
                        مقاسات ناقصة
                      </span>
                    )}
                    {m.curveStatus === "balanced" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-600" title="جميع مقاسات الموديل متوفرة">
                        <CheckCircle2 className="h-3 w-3" />
                        مقاسات مكتملة
                      </span>
                    )}
                    {m.curveStatus === "low" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/10 px-2.5 py-0.5 text-[11px] font-semibold text-amber-600" title="الكميات اقتربت من النفاد">
                        أوشك على النفاد
                      </span>
                    )}
                    {m.curveStatus === "empty" && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2.5 py-0.5 text-[11px] font-semibold text-muted-foreground" title="الكمية الإجمالية صفر">
                        <PackageX className="h-3 w-3" />
                        نافد بالكامل
                      </span>
                    )}
                  </td>

                  {/* مصفوفة المقاسات */}
                  <td className="h-[34px] px-2.5 py-0 min-w-[280px]">
                    <div className="flex flex-wrap gap-3">
                      {m.sortedSizes.map((sz) => {
                        const vars = m.variantsBySize.get(sz) || [];
                        const sizeStock = vars.reduce((acc, x) => acc + (Number(x.stock) || 0), 0);
                        const sizeIncoming = vars.reduce(
                          (acc, x) => acc + (Number(x.incoming) || 0),
                          0,
                        );
                        const isOut = vars.length > 0 && vars.every((x) => x.status === "out");
                        const isLow = !isOut && vars.some((x) => x.status === "low" || x.status === "out");

                        let badgeStyle = "bg-success/10 text-success border-emerald-500/20";
                        if (isOut) {
                          badgeStyle = "bg-destructive/10 text-destructive border-destructive/20 font-bold line-through";
                        } else if (isLow) {
                          badgeStyle = "bg-info/10 text-info border-amber-500/20";
                        }

                        return (
                          <div
                            key={sz}
                            title={t("cashier.branch.sizeStockTitle", {
                              size: sz,
                              stock: fmtInt(sizeStock),
                              incomingPart: sizeIncoming
                                ? t("cashier.branch.sizeIncomingPart", { n: fmtInt(sizeIncoming), _fallback: " • وارد في الطريق: {n}" })
                                : "",
                              _fallback: "المقاس: {size} • الرصيد على الرف: {stock} قطعة{incomingPart}",
                            })}
                            className={`flex items-center gap-1 rounded-md border px-2 py-1 text-[11.5px] tabular-nums ${badgeStyle}`}
                          >
                            <span className="font-bold">{sz}:</span>
                            <span>{fmtInt(sizeStock)}</span>
                            {sizeIncoming > 0 && (
                              <span className="text-info">{t("cashier.branch.incomingChip", { n: fmtInt(sizeIncoming), _fallback: "+{n} وارد" })}</span>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </td>

                  {/* إجمالي القطع */}
                  <td className="num h-[34px] px-2.5 py-0 text-center text-sm font-bold text-foreground">
                    {fmtInt(m.totalStock)}
                  </td>

                  {/* وارد: في الطريق إلى الفرع، لا على الرف بعد */}
                  <td className="num h-[34px] px-2.5 py-0 text-center text-sm font-semibold text-info">
                    {m.totalIncoming > 0 ? fmtInt(m.totalIncoming) : "—"}
                  </td>

                  {/* إجراءات */}
                  <td className="h-[34px] px-2.5 py-0 text-end whitespace-nowrap">
                    <div className="flex items-center justify-end gap-3">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="min-h-9 text-xs text-primary font-semibold"
                        onClick={() => onOpenModel?.(m.id)}
                      >
                        تفاصيل الموديل
                      </Button>
                      <Button asChild variant="outline" size="sm" className="min-h-9 text-xs">
                        <Link to="/cashier/purchases">
                          <Layers className="h-3 w-3 me-1" />
                          إعادة طلب
                        </Link>
                      </Button>
                    </div>
                  </td>
                </tr>
              ))
            )}
            <TableFillerRows
              rowCount={filtered.length === 0 ? 1 : Math.min(filtered.length, shown)}
              columns={7}
            />
          </tbody>
        </table>
      </div>
      {filtered.length > shown && (
        <Button variant="outline" className="min-h-10 self-center" onClick={() => setShown((n) => n + 40)}>
          عرض المزيد ({arabicCount(filtered.length - shown, { zero: "لا موديلات متبقية", one: "موديل واحد متبقٍ", two: "موديلان متبقيان", few: "موديلات متبقية", many: "موديلًا متبقيًا" })})
        </Button>
      )}
    </div>
  );
}
