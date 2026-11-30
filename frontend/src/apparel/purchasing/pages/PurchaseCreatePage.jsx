import React, { useState, useEffect } from "react";
import { useNavigate, Link } from "react-router-dom";
import { ArrowRight, Save, Plus, Trash2, Factory, Warehouse } from "lucide-react";
import { apparelPurchasingApi } from "../api/purchasingClient";
import { apparelInventoryApi } from "../../inventory/api/inventoryClient";

export default function PurchaseCreatePage() {
  const navigate = useNavigate();

  const [suppliers, setSuppliers] = useState([]);
  const [warehouses, setWarehouses] = useState([]);
  const [selectedSupplier, setSelectedSupplier] = useState("");
  const [selectedWarehouse, setSelectedWarehouse] = useState("");
  const [note, setNote] = useState("");

  const [availableBalances, setAvailableBalances] = useState([]);
  const [lines, setLines] = useState([]);

  const [selectedVariantId, setSelectedVariantId] = useState("");
  const [lineQty, setLineQty] = useState(10);
  const [lineCost, setLineCost] = useState(150);

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    async function load() {
      try {
        const [supRes, whRes, balRes] = await Promise.all([
          apparelPurchasingApi.listSuppliers(),
          apparelInventoryApi.getWarehouses(),
          apparelInventoryApi.getBalances(),
        ]);
        setSuppliers(supRes.items || []);
        if (supRes.items?.length) setSelectedSupplier(supRes.items[0].id);

        setWarehouses(whRes.items || []);
        if (whRes.items?.length) setSelectedWarehouse(whRes.items[0].id);

        setAvailableBalances(balRes.items || []);
        if (balRes.items?.length) setSelectedVariantId(balRes.items[0].variant_id);
      } catch (err) {
        console.error("Failed to load initial purchase data", err);
      }
    }
    load();
  }, []);

  const addLine = () => {
    if (!selectedVariantId) return;
    const match = availableBalances.find((b) => b.variant_id === selectedVariantId);
    if (!match) return;

    const existingIdx = lines.findIndex((l) => l.variant_id === selectedVariantId);
    if (existingIdx >= 0) {
      const copy = [...lines];
      copy[existingIdx].quantity += parseInt(lineQty) || 1;
      setLines(copy);
    } else {
      setLines([
        ...lines,
        {
          variant_id: match.variant_id,
          title: match.product_title,
          size: match.size,
          color: match.color,
          sku: match.sku,
          quantity: parseInt(lineQty) || 1,
          unit_cost: parseFloat(lineCost) || 0,
        },
      ]);
    }
  };

  const removeLine = (idx) => {
    setLines(lines.filter((_, i) => i !== idx));
  };

  const totalAmount = lines.reduce((sum, l) => sum + l.quantity * l.unit_cost, 0);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!selectedSupplier) {
      setError("يرجى اختيار المصنع / المورد");
      return;
    }
    if (lines.length === 0) {
      setError("يرجى إضافة بند واحد على الأقل لأمر التوريد");
      return;
    }

    setSaving(true);
    setError(null);
    try {
      await apparelPurchasingApi.createOrder({
        supplier_id: selectedSupplier,
        warehouse_id: selectedWarehouse || undefined,
        lines: lines.map((l) => ({
          variant_id: l.variant_id,
          quantity: l.quantity,
          unit_cost: l.unit_cost,
        })),
        note,
      });
      navigate("/apparel/purchasing");
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "فشل إنشاء أمر التوريد");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6 pb-12" dir="rtl">
      {/* الترويسة */}
      <div className="flex items-center justify-between border-b border-border pb-4">
        <div className="flex items-center gap-3">
          <Link
            to="/apparel/purchasing"
            className="p-2 rounded-xl border border-border bg-card text-muted-foreground hover:bg-muted"
          >
            <ArrowRight className="h-4 w-4" />
          </Link>
          <div>
            <h1 className="text-xl font-black text-foreground tracking-tight">إنشاء أمر توريد بضاعة ملابس</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              طلب كميات من المصنع لكل مقاس ولون بسعر التكلفة.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleSubmit}
          disabled={saving || lines.length === 0}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow transition-all disabled:opacity-50"
        >
          <Save className="h-4 w-4" />
          {saving ? "جاري الحفظ..." : "تأكيد وحفظ أمر التوريد"}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-destructive/20 bg-destructive/10 p-3 text-xs font-semibold text-destructive">
          {error}
        </div>
      )}

      {/* بيانات المورد والمخزن */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 rounded-2xl border border-border bg-card p-5">
        <div>
          <label className="text-xs font-semibold text-foreground mb-1 block">
            المصنع / المورد <span className="text-primary">*</span>
          </label>
          <select
            value={selectedSupplier}
            onChange={(e) => setSelectedSupplier(e.target.value)}
            className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
            required
          >
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} {s.company ? `(${s.company})` : ""}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="text-xs font-semibold text-foreground mb-1 block">مخزن الاستلام</label>
          <select
            value={selectedWarehouse}
            onChange={(e) => setSelectedWarehouse(e.target.value)}
            className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
          >
            {warehouses.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name} ({w.code})
              </option>
            ))}
          </select>
        </div>

        <div className="sm:col-span-2">
          <label className="text-xs font-semibold text-foreground mb-1 block">ملاحظات التوريد</label>
          <input
            type="text"
            placeholder="مثال: دفعة ملابس صيفي تسليم نهاية الأسبوع..."
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
          />
        </div>
      </div>

      {/* إضافة بنود المقاسات والألوان */}
      <div className="rounded-2xl border border-border bg-card p-5 space-y-4">
        <h2 className="text-sm font-bold text-foreground">إضافة قطع الملابس المطلوبة</h2>

        <div className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end bg-muted/20 p-3 rounded-xl border border-border/60">
          <div className="sm:col-span-6">
            <label className="text-xs font-semibold text-foreground mb-1 block">الموديل والمقاس واللون</label>
            <select
              value={selectedVariantId}
              onChange={(e) => setSelectedVariantId(e.target.value)}
              className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-medium"
            >
              {availableBalances.map((b) => (
                <option key={b.variant_id} value={b.variant_id}>
                  {b.product_title} — مقاس: {b.size} — لون: {b.color} ({b.sku})
                </option>
              ))}
            </select>
          </div>

          <div className="sm:col-span-2">
            <label className="text-xs font-semibold text-foreground mb-1 block">الكمية المطلوبة</label>
            <input
              type="number"
              min="1"
              value={lineQty}
              onChange={(e) => setLineQty(Math.max(1, parseInt(e.target.value) || 1))}
              className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-bold text-center"
            />
          </div>

          <div className="sm:col-span-2">
            <label className="text-xs font-semibold text-foreground mb-1 block">سعر التكلفة (ج.م)</label>
            <input
              type="number"
              min="0"
              step="0.5"
              value={lineCost}
              onChange={(e) => setLineCost(parseFloat(e.target.value) || 0)}
              className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-xs font-bold text-center"
            />
          </div>

          <div className="sm:col-span-2">
            <button
              type="button"
              onClick={addLine}
              className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90"
            >
              <Plus className="h-3.5 w-3.5" />
              إضافة بند
            </button>
          </div>
        </div>

        {/* جدول بنود أمر التوريد */}
        {lines.length > 0 ? (
          <div className="overflow-x-auto rounded-xl border border-border">
            <table className="w-full text-right text-xs">
              <thead className="bg-muted/40 text-muted-foreground font-semibold border-b border-border">
                <tr>
                  <th className="py-2.5 px-3">القطعة والموديل</th>
                  <th className="py-2.5 px-3">المقاس</th>
                  <th className="py-2.5 px-3">اللون</th>
                  <th className="py-2.5 px-3">الكمية</th>
                  <th className="py-2.5 px-3">سعر التكلفة</th>
                  <th className="py-2.5 px-3">الإجمالي</th>
                  <th className="py-2.5 px-3 text-center">حذف</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {lines.map((l, idx) => (
                  <tr key={idx} className="hover:bg-muted/20">
                    <td className="py-2.5 px-3 font-bold text-foreground">{l.title}</td>
                    <td className="py-2.5 px-3 font-black text-foreground">{l.size}</td>
                    <td className="py-2.5 px-3 font-medium text-foreground">{l.color}</td>
                    <td className="py-2.5 px-3 font-bold text-foreground">{l.quantity}</td>
                    <td className="py-2.5 px-3 text-muted-foreground">{l.unit_cost.toFixed(2)} ج.م</td>
                    <td className="py-2.5 px-3 font-black text-foreground">
                      {(l.quantity * l.unit_cost).toFixed(2)} ج.م
                    </td>
                    <td className="py-2.5 px-3 text-center">
                      <button
                        type="button"
                        onClick={() => removeLine(idx)}
                        className="text-muted-foreground hover:text-destructive p-1 rounded"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className="bg-muted/20 p-3 border-t border-border flex justify-end text-xs font-black text-foreground">
              <span>إجمالي قيمة أمر التوريد: </span>
              <span className="text-primary mr-2">{totalAmount.toFixed(2)} ج.م</span>
            </div>
          </div>
        ) : (
          <p className="text-xs text-muted-foreground text-center py-4">
            لم يتم إضافة أي قطع حتى الآن. اختر الموديل والمقاس واضغط "إضافة بند".
          </p>
        )}
      </div>
    </div>
  );
}
