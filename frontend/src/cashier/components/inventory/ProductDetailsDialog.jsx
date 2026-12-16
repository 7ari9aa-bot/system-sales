import { useState } from "react";
import { Archive, History, Inbox, Pencil } from "lucide-react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { catalogApi } from "@/cashier/api/catalogApi";
import { CATALOG_KEY } from "@/cashier/api/usePosSale";
import { Button } from "@/cashier/components/ui/button";
import QuickEditPanel from "@/cashier/components/inventory/QuickEditPanel";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/cashier/components/ui/table";
import ColorSwatch from "@/cashier/components/ui-kit/ColorSwatch";
import EmptyState from "@/cashier/components/ui-kit/EmptyState";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import { colorHex, stockStatus } from "@/cashier/lib/uiConstants";
import ReorderLevelCell from "@/cashier/components/inventory/ReorderLevelCell";
import ModelReorderLevel from "@/cashier/components/inventory/ModelReorderLevel";
import { fmtInt, fmtMoneyShort } from "@/cashier/lib/format";
import { PRODUCTS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

// تفاصيل منتج مفتوح من بطاقة: بياناته الأساسية مع كل تركيبات اللون والمقاس وأرصدتها.
/** Where this product is edited, or null when it has no id (nothing to open). */
export function editProductPath(product) {
  return product?.id ? `/cashier/products/${encodeURIComponent(product.id)}/edit` : null;
}

// Orange like "بدء جرد": the way to correct a product must be seen, not hunted for.
const EDIT_BTN =
  "h-auto gap-3 rounded-[10px] border !bg-[#A94C08] px-4 py-2 text-[13px] font-semibold !text-white shadow-sm transition-all duration-200 hover:!bg-[#8F4006] hover:!text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#A94C08] border-primary hover:border-[#8F4006]";

const ARCHIVE_BTN =
  "h-auto gap-3 rounded-[10px] border border-[#C6432F] px-3 py-2 text-[13px] font-semibold text-[#C6432F] transition-colors duration-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#C6432F] bg-card hover:bg-[#C6432F] hover:text-white";

const CONFIRM_BTN =
  "h-auto rounded-[10px] border border-[#C6432F] !bg-[#C6432F] px-3 py-2 text-[13px] font-semibold !text-white transition-colors duration-200 hover:!bg-[#A93726] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#C6432F]";

export default function ProductDetailsDialog({ product, open, onOpenChange, onMovements }) {
  // Hooks first: the early return below must not sit between them and the render.
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // الأرشفة كتابة على الكتالوج (products:write). من غير الصلاحية الزرار بيتعطّل ويقول السبب،
  // والسيرفر يفضل هو الحكم لو حد ناداه بطريقة تانية.
  const access = usePermissions();
  const canWrite = mayWrite(access, PRODUCTS_WRITE);

  if (!product) return null;

  // الأرشفة كانت في الخادم بس ومفيش طريق ليها من الشاشة: المنتج الغلط يفضل يوسّخ الكتالوج للأبد.
  async function archive() {
    setBusy(true);
    setError("");
    try {
      await catalogApi.archiveProduct(product.id);
      await queryClient.invalidateQueries({ queryKey: CATALOG_KEY });
      setAsking(false);
      onOpenChange(false);
    } catch (e) {
      setError(e?.message || "تعذّرت أرشفة المنتج، يُرجى المحاولة مرة أخرى.");
    } finally {
      setBusy(false);
    }
  }

  const threshold = product.threshold; // the reorder level comes from the backend; none set = no "low" state
  const variants = product.variants ?? [];
  const editTo = editProductPath(product);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent dir="rtl" className="max-h-[90dvh] max-w-3xl overflow-y-auto border-border">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{product.name}</DialogTitle>
          <DialogDescription className="num text-[12px] text-muted-foreground">
            {[product.sku, product.category, product.brand].filter(Boolean).join(" • ")}
          </DialogDescription>
          {product.matchedOnly && (
            <span className="w-fit max-w-full rounded-2xl bg-[#fff1e6] px-2.5 py-1 text-[10.5px] font-bold leading-relaxed text-[#B45309]">
              المطابق للبحث فقط — الأرقام في الأسفل للمطابق، لا للموديل بالكامل
            </span>
          )}
          <div className="flex flex-wrap items-center gap-3">
            {editTo && (
              <Button asChild variant="ghost" className={EDIT_BTN}>
                <Link to={editTo}>
                  <Pencil className="h-4 w-4 shrink-0 !text-white" />
                  <span className="!text-white">تعديل المنتج</span>
                </Link>
              </Button>
            )}
            {editTo && !asking && (
              <Button
                type="button"
                variant="ghost"
                className={ARCHIVE_BTN}
                disabled={!canWrite}
                title={canWrite ? undefined : "اطلب من صاحب المتجر منحك صلاحية أرشفة المنتجات"}
                onClick={() => setAsking(true)}
              >
                <Archive className="h-4 w-4 shrink-0" />
                <span>أرشفة المنتج</span>
              </Button>
            )}
          </div>
          {!canWrite && (
            <p className="m-0 mt-1 text-[12px] font-semibold text-muted-foreground" data-testid="archive-readonly">
              الأرشفة للعرض فقط عندك: اطلب من صاحب المتجر منحك صلاحية أرشفة المنتجات.
            </p>
          )}
          {asking && (
            <div className="mt-2 rounded-xl border border-[#E3B4A6] bg-[#FDF3EF] p-3 text-[12px] text-[#7A3B2A]">
              <p className="m-0 leading-relaxed">
                هل تريد بالتأكيد أرشفة «{product.name}»؟ سيتم إخفاؤه من الكتالوج ونقاط البيع، مع الاحتفاظ بكافة مبيعاته وحركاته السابقة.
              </p>
              {error && <p className="m-0 mt-1 font-semibold">{error}</p>}
              <div className="mt-2 flex gap-3">
                <Button
                  type="button"
                  className={CONFIRM_BTN}
                  disabled={busy}
                  onClick={archive}
                >
                  {busy ? "جارٍ الأرشفة…" : "تأكيد الأرشفة"}
                </Button>
                <Button type="button" variant="ghost" disabled={busy} onClick={() => setAsking(false)}>
                  إلغاء
                </Button>
              </div>
            </div>
          )}
        </DialogHeader>

        <div className="grid grid-cols-3 gap-3 rounded-2xl border p-3 border-border bg-muted">
          {[
            ["سعر البيع", fmtMoneyShort(product.price)],
            [product.matchedOnly ? "رصيد المطابق فقط" : "الرصيد الإجمالي", fmtInt(product.stock)],
            [product.matchedOnly ? "تركيبات مطابقة فقط (لون × مقاس)" : "عدد التركيبات (لون × مقاس)", fmtInt(product.variantsCount)],
          ].map(([label, value]) => (
            <span key={label} className="flex flex-col gap-0.5 text-[10px] text-muted-foreground">
              {label}
              <b className="num text-[14px] font-semibold text-foreground">{value}</b>
            </span>
          ))}
        </div>

        {variants.length > 1 && product.id ? <ModelReorderLevel productId={product.id} sizes={variants.length} /> : null}

        {product.id ? <QuickEditPanel product={product} onMovements={onMovements} /> : null}

        {variants.length === 0 ? (
          <EmptyState icon={Inbox} title="لا توجد مقاسات أو تركيبات" description="لم تُسجَّل أي مقاسات أو خيارات لهذا الموديل بعد." compact />
        ) : (
          /* الجدول عريض بطبيعته (620px): على الموبايل بيبقى تمرير أفقي مالوش آخر، والتعديل السريع
             فوقه بيعرض نفس الأرقام قابلة للتغيير، فالجدول بيتعرض من md وطالع. */
          <div className="hidden max-h-[52vh] overflow-y-auto scroll-slim rounded-2xl border border-border md:block">
            <Table className="min-w-[620px]">
              <TableHeader>
                <TableRow className="bg-muted hover:bg-muted">
                  <TableHead>اللون والمقاس</TableHead>
                  <TableHead>الباركود</TableHead>
                  <TableHead className="text-center">حد التنبيه (إعادة الطلب)</TableHead>
                  <TableHead className="text-center">الرصيد المتوفر</TableHead>
                  <TableHead>حالة التوفر</TableHead>
                  {onMovements && <TableHead className="text-center">سجل الحركة</TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {variants.map((v) => (
                  <TableRow key={v.id}>
                    <TableCell>
                      <span className="flex items-center gap-3">
                        <ColorSwatch color={v.color} hex={colorHex(v.color)} />
                        <span className="text-xs">مقاس {v.size}</span>
                      </span>
                    </TableCell>
                    <TableCell className="num text-xs">{v.barcode || "—"}</TableCell>
                    <TableCell className="text-center">
                      {v.status ? (
                        <ReorderLevelCell variantId={v.id} value={v.threshold} />
                      ) : (
                        <span className="num text-xs text-muted-foreground">{v.threshold ?? "—"}</span>
                      )}
                    </TableCell>
                    <TableCell className="num text-center font-semibold">
                      {fmtInt(v.available ?? v.stock)}
                      {/* المحجوز مش متاح للبيع، فبيتقال جنب الرقم بدل ما يتشال منه بصمت. */}
                      {Number(v.reserved) > 0 && (
                        <span className="ms-1 block text-[10px] font-normal text-muted-foreground">
                          {fmtInt(v.reserved)} محجوز من {fmtInt(v.stock)}
                        </span>
                      )}
                    </TableCell>
                    <TableCell>
                      <StatusBadge kind="inventory" value={v.status ?? stockStatus(v.stock, v.threshold ?? threshold)} />
                    </TableCell>
                    {onMovements && (
                      <TableCell className="text-center">
                        <Button variant="ghost" size="sm" className="h-8 gap-3 text-xs" onClick={() => onMovements(v)}>
                          <History className="h-3.5 w-3.5" />
                          الحركات
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}