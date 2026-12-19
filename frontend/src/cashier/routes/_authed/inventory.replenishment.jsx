import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeftRight, RefreshCw, ShoppingBag } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import { BTN, BTN_PRIMARY } from "@/cashier/components/ui-kit/ledgerStyles";
import { useOptionalT } from "@/lib/i18n";
import { supplyChainApi } from "@/lib/supplyChainApi";
import { posApi } from "@/cashier/api/posApi";
import { useStock } from "@/cashier/api/useStock";
import { fmtInt } from "@/cashier/lib/format";
import { suggestionReasonLines } from "@/cashier/lib/branchStock";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

const HERO_IMAGE =
  "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/3dfcc7412_generated_image.png";

const INPUT =
  "h-10 rounded-lg border border-border bg-background px-3 text-[13px] text-foreground";
const CARD = "rounded-2xl border border-border bg-card p-4";

/**
 * إعادة التموين: اقتراحات محسوبة من حد إعادة الطلب لكل فرع (سياسة الفرع،
 * وإلا حد المقاس، وإلا الافتراضي) بعد حساب الوارد في الطريق. الاقتراح
 * ينقل من فائض فرع آخر قبل أن يشتري، واعتماده ينشئ المستند الحقيقي:
 * مسودة تحويل أو مسودة أمر شراء. وسياسات الفرع تُضبط هنا لكل مقاس.
 */
export default function ReplenishmentPage() {
  const t = useOptionalT();
  const access = usePermissions();
  const canWrite = mayWrite(access, INVENTORY_WRITE);
  const [warehouses, setWarehouses] = useState([]);
  const [warehouseId, setWarehouseId] = useState("");
  const [suggestions, setSuggestions] = useState(null);
  const [policies, setPolicies] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [term, setTerm] = useState("");
  const [policyForm, setPolicyForm] = useState({
    variantId: "",
    variantLabel: "",
    warehouseId: "",
    minStock: "",
    maxStock: "",
    safetyStock: "",
    moq: "1",
    orderMultiple: "1",
    leadTimeDays: "0",
    reviewPeriodDays: "7",
    supplierId: "",
  });

  const load = useCallback(async () => {
    setError("");
    try {
      const [wh, sugg, pol, sup] = await Promise.all([
        supplyChainApi.listWarehouses(),
        supplyChainApi.listSuggestions("open", warehouseId),
        supplyChainApi.listPolicies(warehouseId),
        posApi.listSuppliers().catch(() => []),
      ]);
      setWarehouses(wh);
      setSuggestions(sugg);
      setPolicies(pol);
      setSuppliers(Array.isArray(sup) ? sup : (sup?.items ?? []));
      setPolicyForm((prev) => ({ ...prev, warehouseId: prev.warehouseId || wh[0]?.id || "" }));
    } catch (e) {
      setError(e?.message || t("cashier.branch.replenishmentLoadError", "تعذّر تحميل إعادة التموين"));
      setSuggestions([]);
    }
  }, [warehouseId]);

  useEffect(() => {
    void load();
  }, [load]);

  const stock = useStock({ term }, term.trim().length > 0);

  async function run(action, successMessage) {
    if (busy) return;
    setBusy(true);
    try {
      const result = await action();
      toast.success(
        typeof successMessage === "function" ? successMessage(result) : successMessage,
      );
      await load();
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.actionError", "تعذّر تنفيذ الإجراء"));
    } finally {
      setBusy(false);
    }
  }

  // Filtered by the server for the picked branch, across every page —
  // filtering a capped list here hid the branch's own rows.
  const visibleSuggestions = suggestions ?? [];
  const visiblePolicies = policies;

  // Editing an existing policy starts from ITS numbers: a blank form saved
  // over a policy silently zeroed the branch level (quiet) and dropped the
  // preferred supplier.
  async function policyFormFor(variantId, variantLabel, branchId) {
    // The displayed policies are filtered to the picked branch; the form's
    // branch may be another one, so its policy is fetched, never assumed
    // absent (assuming absent is how the form zeroed an existing policy).
    let pool = policies;
    if (!pool.some((pol) => pol.warehouse_id === branchId)) {
      pool = await supplyChainApi.listPolicies(branchId).catch(() => []);
    }
    const existing = pool.find(
      (pol) => pol.variant_id === variantId && pol.warehouse_id === branchId,
    );
    return {
      variantId,
      variantLabel,
      warehouseId: branchId,
      minStock: existing ? String(existing.min_stock) : "",
      maxStock: existing?.max_stock == null ? "" : String(existing.max_stock),
      safetyStock: existing ? String(existing.safety_stock) : "",
      moq: existing ? String(existing.moq) : "1",
      orderMultiple: existing ? String(existing.order_multiple) : "1",
      leadTimeDays: existing ? String(existing.lead_time_days) : "0",
      reviewPeriodDays: existing ? String(existing.review_period_days) : "7",
      supplierId: existing?.preferred_supplier_id ?? "",
    };
  }

  async function savePolicy() {
    await run(async () => {
      await supplyChainApi.setPolicy({
        variant_id: policyForm.variantId,
        warehouse_id: policyForm.warehouseId,
        min_stock: Number(policyForm.minStock) || 0,
        max_stock: policyForm.maxStock === "" ? null : Number(policyForm.maxStock),
        safety_stock:
          policyForm.safetyStock === "" ? null : Number(policyForm.safetyStock),
        moq: Math.max(1, Number(policyForm.moq) || 1),
        order_multiple: Math.max(1, Number(policyForm.orderMultiple) || 1),
        lead_time_days: Math.max(0, Number(policyForm.leadTimeDays) || 0),
        review_period_days: Math.max(1, Number(policyForm.reviewPeriodDays) || 7),
        preferred_supplier_id: policyForm.supplierId || null,
      });
      setTerm("");
      setPolicyForm((prev) => ({ ...prev, variantId: "", variantLabel: "" }));
    }, t("cashier.branch.policySaved", "حُفظت سياسة الفرع"));
  }

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={t("cashier.branch.heroAlt", "صناديق وملابس على رفوف المخزن")}
          title={t("cashier.branch.replenishmentTitle", "إعادة التموين")}
          description={t("cashier.branch.replenishmentDesc", "اقتراحات لكل فرع من حدّ إعادة طلبه، بعد حساب الوارد في الطريق. النقل من فائض فرع آخر قبل الشراء، والاعتماد ينشئ مسودة تحويل أو أمر شراء.")}
        >
          <Button
            className={BTN}
            disabled={!canWrite || busy}
            title={canWrite ? undefined : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")}
            data-testid={canWrite ? undefined : "replenishment-generate-readonly"}
            onClick={() =>
              void run(
                () => supplyChainApi.generateSuggestions(warehouseId),
                (r) =>
                  r?.generated_count
                    ? t("cashier.branch.generatedCount", { n: fmtInt(r.generated_count), _fallback: "وُلّد {n} اقتراح" })
                    : t("cashier.branch.noShortageNow", "لا نقص يحتاج اقتراحًا الآن"),
              )
            }
          >
            <RefreshCw className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{t("cashier.branch.generateSuggestions", "توليد الاقتراحات")}</span>
          </Button>
          <Button asChild className={BTN}>
            <Link to="/cashier/inventory/transfers">
              <ArrowLeftRight className="h-4 w-4 shrink-0 !text-foreground" />
              <span className="!text-foreground font-medium">{t("cashier.branch.transfersTitle", "تحويلات الفروع")}</span>
            </Link>
          </Button>
        </PageHero>
      }
    >
      {error ? (
        <div role="alert" className="flex items-center justify-between rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
          <span>{error}</span>
          <Button variant="outline" onClick={() => void load()}>{t("cashier.branch.retry", "إعادة المحاولة")}</Button>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <label className="text-[12.5px] text-muted-foreground" htmlFor="replenishment-branch">{t("cashier.branch.branch", "الفرع")}</label>
        <select
          id="replenishment-branch"
          className={INPUT}
          value={warehouseId}
          onChange={(e) => setWarehouseId(e.target.value)}
        >
          <option value="">{t("cashier.branch.allBranches", "كل الفروع")}</option>
          {warehouses.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </select>
      </div>

      <section className={CARD} aria-label={t("cashier.branch.suggestionsTitle", "اقتراحات إعادة التموين")}>
        <h2 className="text-[14px] font-bold">{t("cashier.branch.openSuggestions", "اقتراحات مفتوحة")}</h2>
        {suggestions === null ? (
          <p className="mt-2 text-[13px] text-muted-foreground">{t("cashier.branch.loading", "جارٍ التحميل…")}</p>
        ) : visibleSuggestions.length === 0 ? (
          <p className="mt-2 text-[13px] text-muted-foreground">
            {t("cashier.branch.noOpenSuggestions", "لا اقتراحات مفتوحة. اضغط «توليد الاقتراحات» لفحص كل فرع ضد حدّ إعادة طلبه بعد حساب الوارد.")}
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-start text-[12.5px]">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.model", "الموديل")}</th>
                  <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.branch", "الفرع")}</th>
                  <th className="px-2 py-1.5 text-center font-semibold">{t("cashier.branch.suggestedQty", "الكمية المقترحة")}</th>
                  <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.source", "المصدر")}</th>
                  <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.arithmetic", "الحساب")}</th>
                  <th className="px-2 py-1.5 text-end font-semibold">{t("cashier.branch.action", "الإجراء")}</th>
                </tr>
              </thead>
              <tbody>
                {visibleSuggestions.map((s) => (
                  <tr key={s.id} className="border-b border-border">
                    <td className="px-2 py-2">
                      <span className="font-semibold">{s.product_title}</span>
                      <span className="block text-muted-foreground">
                        {[s.color, s.size].filter(Boolean).join(" — ")}
                        {s.sku ? ` — ${s.sku}` : ""}
                      </span>
                    </td>
                    <td className="px-2 py-2">{s.warehouse_name}</td>
                    <td className="num px-2 py-2 text-center text-[15px] font-bold">
                      {fmtInt(s.suggested_quantity)}
                    </td>
                    <td className="px-2 py-2">
                      {s.source === "transfer"
                        ? t("cashier.branch.transferFrom", { from: s.from_warehouse_name ?? t("cashier.branch.anotherBranch", "فرع آخر"), _fallback: "تحويل من {from}" })
                        : t("cashier.branch.buyFromSupplier", "شراء من مورد")}
                    </td>
                    <td className="px-2 py-2 text-muted-foreground">
                      {suggestionReasonLines(s.reason, t).join(" • ")}
                    </td>
                    <td className="px-2 py-2">
                      <div className="flex items-center justify-end gap-2">
                        <Button
                          className={BTN_PRIMARY}
                          disabled={!canWrite || busy}
                          title={canWrite ? undefined : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")}
                          onClick={() =>
                            void run(
                              () => supplyChainApi.approveSuggestion(s.id),
                              (r) =>
                                r?.source === "transfer"
                                  ? t("cashier.branch.approvedTransferDraft", "اعتُمد وأُنشئت مسودة تحويل")
                                  : t("cashier.branch.approvedPo", { number: r?.purchase_order_number ?? "", _fallback: "اعتُمد وأُنشئ أمر شراء {number}" }),
                            )
                          }
                        >{t("cashier.branch.approve", "اعتماد")}</Button>
                        <Button
                          className={BTN}
                          disabled={!canWrite || busy}
                          onClick={() =>
                            void run(
                              () => supplyChainApi.dismissSuggestion(s.id),
                              t("cashier.branch.suggestionDismissed", "رُفض الاقتراح"),
                            )
                          }
                        >{t("cashier.branch.dismiss", "رفض")}</Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={CARD} aria-label={t("cashier.branch.policiesTitle", "سياسات حد إعادة الطلب لكل فرع")}>
        <h2 className="text-[14px] font-bold">{t("cashier.branch.policiesTitle", "سياسات حد إعادة الطلب لكل فرع")}</h2>
        <p className="mt-1 text-[12.5px] text-muted-foreground">
          {t("cashier.branch.policyTruth", "حدّ الفرع هو الحقيقة الواحدة لتنبيه النقص واقتراح التموين في هذا الفرع. بلا سياسة يُستخدم حدّ المقاس ثم الافتراضي للمتجر.")}
        </p>
        {visiblePolicies.length === 0 ? (
          <p className="mt-2 text-[13px] text-muted-foreground">{t("cashier.branch.noPolicies", "لا سياسات مضبوطة بعد.")}</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-start text-[12.5px]">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.model", "الموديل")}</th>
                  <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.branch", "الفرع")}</th>
                  <th className="px-2 py-1.5 text-center font-semibold">{t("cashier.branch.reorderLevel", "حد إعادة الطلب")}</th>
                  <th className="px-2 py-1.5 text-center font-semibold">{t("cashier.branch.maxStock", "الحد الأقصى")}</th>
                  <th className="px-2 py-1.5 text-center font-semibold">{t("cashier.branch.safetyStock", "مخزون الأمان")}</th>
                  <th className="px-2 py-1.5 text-center font-semibold">{t("cashier.branch.moq", "أدنى كمية طلب")}</th>
                  <th className="px-2 py-1.5 text-center font-semibold">{t("cashier.branch.orderMultiple", "مضاعف الطلب")}</th>
                </tr>
              </thead>
              <tbody>
                {visiblePolicies.map((p) => (
                  <tr key={`${p.variant_id}-${p.warehouse_id}`} className="border-b border-border">
                    <td className="px-2 py-2">
                      <span className="font-semibold">{p.product_title}</span>
                      <span className="block text-muted-foreground">
                        {[p.color, p.size].filter(Boolean).join(" — ")}
                      </span>
                    </td>
                    <td className="px-2 py-2">{p.warehouse_name}</td>
                    <td className="num px-2 py-2 text-center font-bold">{fmtInt(p.min_stock)}</td>
                    <td className="num px-2 py-2 text-center">
                      {p.max_stock === null ? "—" : fmtInt(p.max_stock)}
                    </td>
                    <td className="num px-2 py-2 text-center">{fmtInt(p.safety_stock)}</td>
                    <td className="num px-2 py-2 text-center">{fmtInt(p.moq)}</td>
                    <td className="num px-2 py-2 text-center">{fmtInt(p.order_multiple)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="mt-4 border-t border-border pt-3">
          <h3 className="text-[13px] font-bold">{t("cashier.branch.setPolicyTitle", "ضبط سياسة مقاس في فرع")}</h3>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              className={`${INPUT} min-w-[220px] flex-1`}
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              aria-label={t("cashier.branch.searchSizePolicy", "بحث عن مقاس لضبط سياسته")}
              placeholder={t("cashier.branch.searchPlaceholder", "ابحث باسم الموديل أو اللون أو الكود")}
            />
            <select
              className={INPUT}
              value={policyForm.warehouseId}
              aria-label={t("cashier.branch.policyBranch", "فرع السياسة")}
              onChange={(e) =>
                policyForm.variantId
                  ? void policyFormFor(
                      policyForm.variantId,
                      policyForm.variantLabel,
                      e.target.value,
                    ).then(setPolicyForm)
                  : setPolicyForm({ ...policyForm, warehouseId: e.target.value })
              }
            >
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
          </div>
          {term.trim() && stock.data?.length ? (
            <ul className="mt-2 flex flex-wrap gap-2">
              {stock.data.slice(0, 24).map((row) => (
                <li key={row.id}>
                  <button
                    type="button"
                    className={`rounded-lg border px-2.5 py-1.5 text-[12px] ${
                      policyForm.variantId === row.id
                        ? "border-primary bg-primary/10 font-bold"
                        : "border-border"
                    }`}
                    onClick={() =>
                      void policyFormFor(
                        row.id,
                        `${row.productName} ${row.color} ${row.size}`,
                        policyForm.warehouseId,
                      ).then(setPolicyForm)
                    }
                  >
                    {row.productName} — {[row.color, row.size].filter(Boolean).join(" — ")}
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
          {policyForm.variantLabel ? (
            <p className="mt-2 text-[12.5px] text-muted-foreground">
              {t("cashier.branch.chosenSizeLabel", { label: policyForm.variantLabel, _fallback: "المقاس المختار: {label}" })}
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap items-end gap-2">
            {[
              ["minStock", t("cashier.branch.reorderLevel", "حد إعادة الطلب")],
              ["maxStock", t("cashier.branch.maxStockOptional", "الحد الأقصى (اختياري)")],
              ["safetyStock", t("cashier.branch.safetyStock", "مخزون الأمان")],
              ["moq", t("cashier.branch.moq", "أدنى كمية طلب")],
              ["orderMultiple", t("cashier.branch.orderMultiple", "مضاعف الطلب")],
              ["leadTimeDays", t("cashier.branch.leadTimeDays", "مهلة التوريد بالأيام")],
              ["reviewPeriodDays", t("cashier.branch.reviewPeriodDays", "فترة المراجعة بالأيام")],
            ].map(([field, label]) => (
              <label key={field} className="flex flex-col gap-1 text-[11.5px] text-muted-foreground">
                {label}
                <input
                  className={`${INPUT} num w-28`}
                  type="number"
                  min="0"
                  value={policyForm[field]}
                  aria-label={label}
                  onChange={(e) => setPolicyForm({ ...policyForm, [field]: e.target.value })}
                />
              </label>
            ))}
            <label className="flex flex-col gap-1 text-[11.5px] text-muted-foreground">{t("cashier.branch.preferredSupplier", "المورد المفضل")}<select
                className={INPUT}
                value={policyForm.supplierId}
                aria-label={t("cashier.branch.preferredSupplier", "المورد المفضل")}
                onChange={(e) => setPolicyForm({ ...policyForm, supplierId: e.target.value })}
              >
                <option value="">{t("cashier.branch.noPreferredSupplier", "بلا مورد مفضل")}</option>
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
            <Button
              className={BTN_PRIMARY}
              disabled={
                !canWrite ||
                busy ||
                !policyForm.variantId ||
                !policyForm.warehouseId ||
                policyForm.minStock === ""
              }
              title={canWrite ? undefined : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")}
              onClick={() => void savePolicy()}
            >
              <ShoppingBag className="h-4 w-4" />{t("cashier.branch.savePolicy", "حفظ السياسة")}</Button>
          </div>
        </div>
      </section>
    </LedgerPage>
  );
}
