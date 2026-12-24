import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeftRight, PackageCheck, Plus, Truck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import { BTN, BTN_PRIMARY } from "@/cashier/components/ui-kit/ledgerStyles";
import { useOptionalT } from "@/lib/i18n";
import { supplyChainApi } from "@/lib/supplyChainApi";
import { useStock } from "@/cashier/api/useStock";
import { fmtInt } from "@/cashier/lib/format";
import {
  clampQuantity,
  colourSizeMatrix,
  partialTransferLines,
  transferActions,
  transferStatusLabel,
} from "@/cashier/lib/branchStock";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";

const HERO_IMAGE =
  "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/3dfcc7412_generated_image.png";

const INPUT =
  "h-10 rounded-lg border border-border bg-background px-3 text-[13px] text-foreground";
const CARD = "rounded-2xl border border-border bg-card p-4";
const QTY =
  "num h-9 w-16 rounded-lg border border-border bg-background px-2 text-center text-[13px]";

const STATUS_FILTER_IDS = ["", "draft", "in_transit", "partially_received", "completed"];

/**
 * تحويلات الفروع: مستند لكل تحويل بحالته الصريحة — مسودة، معتمد، في
 * الطريق، استُلم جزئيًا، اكتمل. الإنشاء بمصفوفة لون×مقاس من رصيد الفرع
 * المصدر، والشحن يخصم من المصدر فقط والاستلام يضيف للوجهة، وما بينهما
 * «في الطريق» لا يملكه رف.
 */
export default function TransfersPage() {
  const t = useOptionalT();
  const access = usePermissions();
  const canWrite = mayWrite(access, INVENTORY_WRITE);
  const [warehouses, setWarehouses] = useState([]);
  const [transfers, setTransfers] = useState(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const [fromId, setFromId] = useState("");
  const [toId, setToId] = useState("");
  const [term, setTerm] = useState("");
  const [quantities, setQuantities] = useState({});
  const [openId, setOpenId] = useState(null);
  const [receiveQty, setReceiveQty] = useState({});
  const [shipQty, setShipQty] = useState({});

  const load = useCallback(async () => {
    setError("");
    try {
      const [wh, rows] = await Promise.all([
        supplyChainApi.listWarehouses(),
        supplyChainApi.listTransfers(statusFilter),
      ]);
      setWarehouses(wh);
      setTransfers(rows);
      setFromId((prev) => prev || wh[0]?.id || "");
      setToId((prev) => prev || wh.find((w) => w.id !== (fromId || wh[0]?.id))?.id || "");
    } catch (e) {
      setError(e?.message || t("cashier.branch.transfersLoadError", "تعذّر تحميل التحويلات"));
      setTransfers([]);
    }
    // fromId is only a first-load default for the destination picker.
  }, [statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const stock = useStock(
    { term, warehouseId: fromId },
    creating && Boolean(fromId) && term.trim().length > 0,
  );
  const matrix = useMemo(
    () =>
      colourSizeMatrix(stock.data ?? [], {
        sizeOf: (r) => r.size,
        colourOf: (r) => r.color,
        productOf: (r) => r.productName,
        productIdOf: (r) => r.productId,
        translate: t,
      }),
    [stock.data],
  );
  const chosenLines = Object.entries(quantities)
    .map(([variantId, qty]) => ({
      variant_id: variantId,
      quantity: Math.floor(Number(qty) || 0),
    }))
    .filter((line) => line.quantity > 0);

  async function run(action, successMessage) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      toast.success(successMessage);
      await load();
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.actionError", "تعذّر تنفيذ الإجراء"));
    } finally {
      setBusy(false);
    }
  }

  async function createTransfer() {
    await run(async () => {
      await supplyChainApi.createTransfer({
        from_warehouse_id: fromId,
        to_warehouse_id: toId,
        lines: chosenLines,
      });
      setQuantities({});
      setTerm("");
      setCreating(false);
    }, t("cashier.branch.transferCreated", "أُنشئ التحويل مسودة"));
  }

  const singleBranch = warehouses.length < 2;

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={t("cashier.branch.heroAlt", "صناديق وملابس على رفوف المخزن")}
          title={t("cashier.branch.transfersTitle", "تحويلات الفروع")}
          description={t("cashier.branch.transfersDesc", "انقل المقاسات بين الفروع بمستند واضح: شحن من المصدر، وحالة «في الطريق»، ثم استلام في الوجهة. البضاعة في الطريق لا تُحسب على رف أي فرع.")}
        >
          <Button
            className={BTN}
            disabled={!canWrite || singleBranch}
            title={
              singleBranch
                ? t("cashier.branch.addSecondBranchFirst", "أضف فرعًا ثانيًا أولًا")
                : canWrite
                  ? undefined
                  : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")
            }
            data-testid={canWrite ? undefined : "transfer-create-readonly"}
            onClick={() => setCreating((v) => !v)}
          >
            <Plus className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{t("cashier.branch.newTransfer", "تحويل جديد")}</span>
          </Button>
          <Button asChild className={BTN}>
            <Link to="/cashier/inventory/warehouses">
              <ArrowLeftRight className="h-4 w-4 shrink-0 !text-foreground" />
              <span className="!text-foreground font-medium">{t("cashier.branch.warehousesTitle", "الفروع والمخازن")}</span>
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

      {singleBranch && transfers !== null ? (
        <section className={CARD}>
          <h2 className="text-[14px] font-bold">{t("cashier.branch.noSecondBranch", "لا فرع ثانيًا بعد")}</h2>
          <p className="mt-1 text-[13px] text-muted-foreground">{t("cashier.branch.noSecondBranchBody", "التحويل يحتاج فرعًا تنتقل إليه البضاعة. أضف فرعًا أو مخزنًا ثانيًا ثم عد إلى هنا.")}</p>
          <Button asChild className={`${BTN_PRIMARY} mt-3`}>
            <Link to="/cashier/inventory/warehouses">{t("cashier.branch.addBranchShort", "إضافة فرع")}</Link>
          </Button>
        </section>
      ) : null}

      {creating && !singleBranch ? (
        <section className={CARD} aria-label={t("cashier.branch.createTransferTitle", "إنشاء تحويل")}>
          <h2 className="text-[14px] font-bold">{t("cashier.branch.newTransferMatrix", "تحويل جديد بمصفوفة لون × مقاس")}</h2>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <label className="text-[12.5px] text-muted-foreground" htmlFor="transfer-from">{t("cashier.branch.fromBranch", "من فرع")}</label>
            <select
              id="transfer-from"
              className={INPUT}
              value={fromId}
              onChange={(e) => {
                setFromId(e.target.value);
                setQuantities({});
                if (e.target.value === toId) {
                  setToId(warehouses.find((w) => w.id !== e.target.value)?.id ?? "");
                }
              }}
            >
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
            <label className="text-[12.5px] text-muted-foreground" htmlFor="transfer-to">{t("cashier.branch.toBranch", "إلى فرع")}</label>
            <select
              id="transfer-to"
              className={INPUT}
              value={toId}
              onChange={(e) => setToId(e.target.value)}
            >
              {warehouses
                .filter((w) => w.id !== fromId)
                .map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
            </select>
            <input
              className={`${INPUT} min-w-[220px] flex-1`}
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              aria-label={t("cashier.branch.searchModelTransfer", "بحث عن موديل للتحويل")}
              placeholder={t("cashier.branch.searchPlaceholder", "ابحث باسم الموديل أو اللون أو الكود")}
            />
          </div>

          {term.trim() && stock.isPending ? (
            <p className="mt-3 text-[13px] text-muted-foreground">{t("cashier.branch.searchingSource", "جارٍ البحث في رصيد الفرع المصدر…")}</p>
          ) : null}
          {term.trim() && !stock.isPending && matrix.length === 0 ? (
            <p className="mt-3 text-[13px] text-muted-foreground">{t("cashier.branch.noModelsSource", "لا موديلات مطابقة في الفرع المصدر.")}</p>
          ) : null}

          {matrix.map((group) => (
            <div key={group.key} className="mt-4">
              <h3 className="text-[13px] font-bold">
                {group.product}
                {group.colour ? <span className="text-muted-foreground"> — {group.colour}</span> : null}
              </h3>
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-start text-[12.5px]">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground">
                      <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.size", "المقاس")}</th>
                      {group.sortedSizes.map((size) => (
                        <th key={size} className="px-2 py-1.5 text-center font-semibold">
                          {size}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <tr className="border-b border-border">
                      <td className="px-2 py-1.5 text-muted-foreground">{t("cashier.branch.onSourceShelf", "على رف المصدر")}</td>
                      {group.sortedSizes.map((size) => (
                        <td key={size} className="num px-2 py-1.5 text-center">
                          {fmtInt(
                            (group.sizes.get(size) ?? []).reduce(
                              (sum, r) => sum + (Number(r.stock) || 0),
                              0,
                            ),
                          )}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <td className="px-2 py-1.5 text-muted-foreground">{t("cashier.branch.transferQty", "كمية التحويل")}</td>
                      {group.sortedSizes.map((size) => {
                        const rows = group.sizes.get(size) ?? [];
                        if (!rows.length) return <td key={size} />;
                        return (
                          <td key={size} className="px-2 py-1.5 text-center">
                            {rows.map((row) => (
                              <span key={row.id} className="block">
                                {rows.length > 1 && row.sku ? (
                                  <span className="block text-[10.5px] text-muted-foreground">{row.sku}</span>
                                ) : null}
                                <input
                                  className={QTY}
                                  type="number"
                                  min="0"
                                  max={row.available ?? row.stock}
                                  value={quantities[row.id] ?? ""}
                                  aria-label={t("cashier.branch.transferQtyFor", { product: group.product, colour: group.colour, size, _fallback: "كمية تحويل {product} {colour} مقاس {size}" })}
                                  onChange={(e) =>
                                    setQuantities({
                                      ...quantities,
                                      [row.id]: clampQuantity(
                                        e.target.value,
                                        row.available ?? row.stock,
                                      ),
                                    })
                                  }
                                />
                              </span>
                            ))}
                          </td>
                        );
                      })}
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          ))}

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button
              className={BTN_PRIMARY}
              disabled={busy || !fromId || !toId || chosenLines.length === 0}
              onClick={() => void createTransfer()}
            >
              {t("cashier.branch.createTransferCount", { n: fmtInt(chosenLines.reduce((sum, l) => sum + l.quantity, 0)), _fallback: "إنشاء التحويل ({n} قطعة)" })}
            </Button>
            <Button className={BTN} onClick={() => setCreating(false)}>{t("cashier.branch.cancel", "إلغاء")}</Button>
          </div>
        </section>
      ) : null}

      <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label={t("cashier.branch.filterTransfers", "تصفية التحويلات")}>
        {STATUS_FILTER_IDS.map((id) => (
          <Button
            key={id || "all"}
            type="button"
            role="tab"
            aria-selected={statusFilter === id}
            className={statusFilter === id ? BTN_PRIMARY : BTN}
            onClick={() => setStatusFilter(id)}
          >
            {id === ""
              ? t("cashier.branch.allTransfers", "كل التحويلات")
              : id === "draft"
                ? t("cashier.branch.drafts", "مسودات")
                : transferStatusLabel(id, t)}
          </Button>
        ))}
      </div>

      {transfers === null ? (
        <p className="p-4 text-[13px] text-muted-foreground">{t("cashier.branch.loadingTransfers", "جارٍ تحميل التحويلات…")}</p>
      ) : transfers.length === 0 ? (
        <section className={CARD}>
          <p className="text-[13px] text-muted-foreground">{t("cashier.branch.noTransfersState", "لا تحويلات في هذه الحالة بعد.")}</p>
        </section>
      ) : (
        <div className="flex flex-col gap-3">
          {transfers.map((transfer) => {
            const actions = transferActions(transfer.status);
            const open = openId === transfer.id;
            const lineMatrix = colourSizeMatrix(transfer.lines ?? [], {
              sizeOf: (l) => l.size,
              colourOf: (l) => l.color,
              productOf: (l) => l.product_title,
              productIdOf: (l) => l.product_id,
              translate: t,
            });
            return (
              <section key={transfer.id} className={CARD} aria-label={t("cashier.branch.transferFromTo", { from: transfer.from_warehouse_name, to: transfer.to_warehouse_name, _fallback: "تحويل من {from} إلى {to}" })}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h2 className="text-[14px] font-bold">
                      {transfer.from_warehouse_name} ← {transfer.to_warehouse_name}
                    </h2>
                    <p className="num mt-0.5 text-[12.5px] text-muted-foreground">
                      {t("cashier.branch.transferTotals", {
                        requested: fmtInt(transfer.total_quantity),
                        shipped: fmtInt(transfer.total_shipped),
                        received: fmtInt(transfer.total_received),
                        _fallback: "المطلوب {requested} • المشحون {shipped} • المستلم {received}",
                      })}
                      {transfer.total_in_transit > 0
                        ? t("cashier.branch.inTransitCount", { n: fmtInt(transfer.total_in_transit), _fallback: " • في الطريق {n}" })
                        : ""}
                    </p>
                    {transfer.exception_reason ? (
                      <p className="mt-0.5 text-[12.5px] text-destructive">{transfer.exception_reason}</p>
                    ) : null}
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                      transfer.status === "in_transit" || transfer.status === "partially_received"
                        ? "bg-info/10 text-info"
                        : transfer.status === "completed"
                          ? "bg-success/10 text-success"
                          : "bg-muted text-muted-foreground"
                    }`}
                  >
                    {transferStatusLabel(transfer.status, t)}
                  </span>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Button className={BTN} onClick={() => setOpenId(open ? null : transfer.id)}>
                    {open ? t("cashier.branch.hideSizes", "إخفاء المقاسات") : t("cashier.branch.sizes", "المقاسات")}
                  </Button>
                  {actions.approve ? (
                    <Button
                      className={BTN}
                      disabled={!canWrite || busy}
                      onClick={() =>
                        void run(
                          () => supplyChainApi.approveTransfer(transfer.id),
                          t("cashier.branch.transferApproved", "اعتُمد التحويل"),
                        )
                      }
                    >{t("cashier.branch.approve", "اعتماد")}</Button>
                  ) : null}
                  {actions.ship ? (
                    <Button
                      className={BTN_PRIMARY}
                      disabled={!canWrite || busy}
                      title={canWrite ? undefined : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")}
                      onClick={() =>
                        void run(
                          () => supplyChainApi.shipTransfer(transfer.id, {}),
                          t("cashier.branch.transferShipped", "شُحنت البضاعة وأصبحت في الطريق"),
                        )
                      }
                    >
                      <Truck className="h-4 w-4" />{t("cashier.branch.shipRemaining", "شحن المتبقي")}</Button>
                  ) : null}
                  {actions.receive ? (
                    <Button
                      className={BTN_PRIMARY}
                      disabled={!canWrite || busy}
                      title={canWrite ? undefined : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")}
                      onClick={() =>
                        void run(
                          () => supplyChainApi.receiveTransfer(transfer.id, {}),
                          t("cashier.branch.transferReceived", "استُلمت البضاعة في الفرع الوجهة"),
                        )
                      }
                    >
                      <PackageCheck className="h-4 w-4" />{t("cashier.branch.receiveAllGood", "استلام الكل سليمًا")}</Button>
                  ) : null}
                  {actions.cancel ? (
                    <Button
                      className={BTN}
                      disabled={!canWrite || busy}
                      onClick={() =>
                        void run(() => supplyChainApi.cancelTransfer(transfer.id), t("cashier.branch.transferCancelled", "أُلغي التحويل"))
                      }
                    >{t("cashier.branch.cancel", "إلغاء")}</Button>
                  ) : null}
                </div>

                {open
                  ? lineMatrix.map((group) => (
                      <div key={group.key} className="mt-4">
                        <h3 className="text-[13px] font-bold">
                          {group.product}
                          {group.colour ? (
                            <span className="text-muted-foreground"> — {group.colour}</span>
                          ) : null}
                        </h3>
                        <div className="mt-2 overflow-x-auto">
                          <table className="w-full text-start text-[12.5px]">
                            <thead>
                              <tr className="border-b border-border text-muted-foreground">
                                <th className="px-2 py-1.5 text-start font-semibold">{t("cashier.branch.size", "المقاس")}</th>
                                {group.sortedSizes.map((size) => (
                                  <th key={size} className="px-2 py-1.5 text-center font-semibold">
                                    {size}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {[
                                [t("cashier.branch.requested", "المطلوب"), "quantity"],
                                [t("cashier.branch.shipped", "المشحون"), "quantity_shipped"],
                                [t("cashier.branch.inTransit", "في الطريق"), "quantity_in_transit"],
                                [t("cashier.branch.received", "المستلم"), "quantity_received"],
                              ].map(([label, field]) => (
                                <tr key={field} className="border-b border-border">
                                  <td className="px-2 py-1.5 text-muted-foreground">{label}</td>
                                  {group.sortedSizes.map((size) => (
                                    <td key={size} className="num px-2 py-1.5 text-center">
                                      {fmtInt(
                                        (group.sizes.get(size) ?? []).reduce(
                                          (sum, l) => sum + (Number(l[field]) || 0),
                                          0,
                                        ),
                                      )}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                              {actions.ship ? (
                                <tr>
                                  <td className="px-2 py-1.5 text-muted-foreground">{t("cashier.branch.partialShip", "شحن جزئي")}</td>
                                  {group.sortedSizes.map((size) => {
                                    const lines = group.sizes.get(size) ?? [];
                                    if (!lines.length) return <td key={size} />;
                                    return (
                                      <td key={size} className="px-2 py-1.5 text-center">
                                        {lines.map((line) => {
                                          const remaining =
                                            line.quantity - line.quantity_shipped;
                                          const key = `${transfer.id}:${line.id}`;
                                          return (
                                            <span key={line.id} className="block">
                                              {lines.length > 1 && line.sku ? (
                                                <span className="block text-[10.5px] text-muted-foreground">{line.sku}</span>
                                              ) : null}
                                              <input
                                                className={QTY}
                                                type="number"
                                                min="0"
                                                max={remaining}
                                                value={shipQty[key] ?? ""}
                                                aria-label={t("cashier.branch.shipQtyFor", { product: group.product, size, _fallback: "شحن {product} مقاس {size}" })}
                                                onChange={(e) =>
                                                  setShipQty({
                                                    ...shipQty,
                                                    [key]: clampQuantity(e.target.value, remaining),
                                                  })
                                                }
                                              />
                                            </span>
                                          );
                                        })}
                                      </td>
                                    );
                                  })}
                                </tr>
                              ) : null}
                              {actions.receive ? (
                                <tr>
                                  <td className="px-2 py-1.5 text-muted-foreground">{t("cashier.branch.partialReceiveGood", "استلام جزئي سليم")}</td>
                                  {group.sortedSizes.map((size) => {
                                    const lines = group.sizes.get(size) ?? [];
                                    if (!lines.length) return <td key={size} />;
                                    return (
                                      <td key={size} className="px-2 py-1.5 text-center">
                                        {lines.map((line) => {
                                          const key = `${transfer.id}:${line.id}`;
                                          return (
                                            <span key={line.id} className="block">
                                              {lines.length > 1 && line.sku ? (
                                                <span className="block text-[10.5px] text-muted-foreground">{line.sku}</span>
                                              ) : null}
                                              <input
                                                className={QTY}
                                                type="number"
                                                min="0"
                                                max={line.quantity_in_transit}
                                                value={receiveQty[key] ?? ""}
                                                aria-label={t("cashier.branch.receiveQtyFor", { product: group.product, size, _fallback: "استلام {product} مقاس {size}" })}
                                                onChange={(e) =>
                                                  setReceiveQty({
                                                    ...receiveQty,
                                                    [key]: clampQuantity(
                                                      e.target.value,
                                                      line.quantity_in_transit,
                                                    ),
                                                  })
                                                }
                                              />
                                            </span>
                                          );
                                        })}
                                      </td>
                                    );
                                  })}
                                </tr>
                              ) : null}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ))
                  : null}

                {open && actions.ship ? (
                  <Button
                    className={`${BTN} mt-3`}
                    disabled={
                      !canWrite ||
                      busy ||
                      partialTransferLines(transfer, shipQty).length === 0
                    }
                    onClick={() =>
                      void run(async () => {
                        const lines = partialTransferLines(transfer, shipQty);
                        if (!lines.length) return;
                        await supplyChainApi.shipTransfer(transfer.id, { lines });
                        setShipQty({});
                      }, t("cashier.branch.partialShipDone", "سُجّل الشحن الجزئي وأصبحت البضاعة في الطريق"))
                    }
                  >{t("cashier.branch.recordPartialShip", "تسجيل الشحن الجزئي")}</Button>
                ) : null}
                {open && actions.receive ? (
                  <Button
                    className={`${BTN} mt-3`}
                    disabled={
                      !canWrite ||
                      busy ||
                      partialTransferLines(transfer, receiveQty, { condition: "good" }).length ===
                        0
                    }
                    onClick={() =>
                      void run(async () => {
                        const lines = partialTransferLines(transfer, receiveQty, {
                          condition: "good",
                        });
                        if (!lines.length) return;
                        await supplyChainApi.receiveTransfer(transfer.id, { lines });
                        setReceiveQty({});
                      }, t("cashier.branch.partialReceiveDone", "سُجّل الاستلام الجزئي"))
                    }
                  >{t("cashier.branch.recordPartialReceive", "تسجيل الاستلام الجزئي")}</Button>
                ) : null}
              </section>
            );
          })}
        </div>
      )}
    </LedgerPage>
  );
}
