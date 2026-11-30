import React, { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Factory, Plus, Phone, MapPin, X, Check } from "lucide-react";
import { apparelPurchasingApi } from "../api/purchasingClient";

export default function SuppliersListPage() {
  const [suppliers, setSuppliers] = useState([]);
  const [loading, setLoading] = useState(true);

  const [modalOpen, setModalOpen] = useState(false);
  const [name, setName] = useState("");
  const [company, setCompany] = useState("");
  const [phone, setPhone] = useState("");
  const [city, setCity] = useState("القاهرة");
  const [saving, setSaving] = useState(false);

  const loadSuppliers = async () => {
    setLoading(true);
    try {
      const res = await apparelPurchasingApi.listSuppliers();
      setSuppliers(res.items || []);
    } catch (err) {
      console.error("Failed to load suppliers", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSuppliers();
  }, []);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      await apparelPurchasingApi.createSupplier({
        name: name.trim(),
        company: company.trim() || undefined,
        phone: phone.trim() || undefined,
        city,
      });
      setModalOpen(false);
      setName("");
      setCompany("");
      setPhone("");
      loadSuppliers();
    } catch (err) {
      alert("فشل إضافة المورد: " + err.message);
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
            <h1 className="text-xl font-black text-foreground tracking-tight">مصانع وموردي الملابس (Suppliers)</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              دليل ورش تصنيع الملابس، مصانع الغزل والنسيج، وموردي الأقمشة.
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setModalOpen(true)}
          className="flex items-center gap-2 px-4 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow transition-all"
        >
          <Plus className="h-4 w-4" />
          إضافة مصنع / مورد
        </button>
      </div>

      {loading ? (
        <div className="flex h-64 items-center justify-center">
          <div className="text-xs text-muted-foreground animate-pulse">جاري تحميل الموردين...</div>
        </div>
      ) : suppliers.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border p-12 text-center bg-card">
          <Factory className="h-10 w-10 text-muted-foreground mx-auto mb-3 opacity-40" />
          <h3 className="text-sm font-bold text-foreground">لا يوجد مصانع أو موردين مسجلين</h3>
          <p className="text-xs text-muted-foreground mt-1 max-w-sm mx-auto">
            أضف ورش ومصانع الملابس للربط معها في أوامر التوريد وتتبع التكاليف.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {suppliers.map((s) => (
            <div key={s.id} className="rounded-2xl border border-border bg-card p-5 space-y-2 shadow-sm">
              <div className="flex items-start justify-between">
                <div>
                  <h3 className="text-sm font-bold text-foreground">{s.name}</h3>
                  {s.company && <p className="text-xs text-primary font-semibold">{s.company}</p>}
                </div>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/10 text-emerald-600">
                  نشط
                </span>
              </div>

              <div className="pt-2 border-t border-border/40 text-xs text-muted-foreground space-y-1">
                {s.phone && (
                  <div className="flex items-center gap-1.5 font-mono">
                    <Phone className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>{s.phone}</span>
                  </div>
                )}
                {s.city && (
                  <div className="flex items-center gap-1.5">
                    <MapPin className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>{s.city}</span>
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* نافذة إضافة مورد منبثقة */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm" dir="rtl">
          <form
            onSubmit={handleCreate}
            className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between border-b border-border pb-3">
              <h3 className="text-sm font-bold text-foreground">إضافة مصنع أو مورد ملابس</h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="text-muted-foreground hover:bg-muted p-1 rounded-lg"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground mb-1 block">اسم المسؤول / المورد *</label>
              <input
                type="text"
                placeholder="مثال: الحاج أحمد المحلاوي"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
                required
              />
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground mb-1 block">اسم المصنع / الشركة</label>
              <input
                type="text"
                placeholder="مثال: مصنع النصر للتريكو والملابس"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
              />
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground mb-1 block">رقم الهاتف / الواتساب</label>
              <input
                type="text"
                placeholder="010XXXXXXXX"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-mono"
              />
            </div>

            <div>
              <label className="text-xs font-semibold text-foreground mb-1 block">المدينة / المنطقة</label>
              <input
                type="text"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-xs font-medium"
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-3 border-t border-border">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-2 rounded-xl border border-border text-xs font-medium hover:bg-muted"
              >
                إلغاء
              </button>
              <button
                type="submit"
                disabled={saving}
                className="px-5 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow disabled:opacity-50"
              >
                {saving ? "جاري الحفظ..." : "إضافة المصنع"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
