import React, { useState } from "react";
import { Printer, Tag, X, ExternalLink } from "lucide-react";
import { apparelCatalogApi } from "../api/catalogClient";

export default function BarcodeGenerator({ productId, productTitle, variants = [], onClose }) {
  const [labelSize, setLabelSize] = useState("medium");
  const [copies, setCopies] = useState(1);
  const [assigning, setAssigning] = useState(false);
  const [assignedStatus, setAssignedStatus] = useState(null);

  const handleAssignMissing = async () => {
    setAssigning(true);
    try {
      const res = await apparelCatalogApi.assignBarcodes(productId);
      setAssignedStatus(`تم تعيين ${res.assigned} باركود جديد، و${res.already_had_one} كان معيناً مسبقاً.`);
    } catch (err) {
      setAssignedStatus("فشل تعيين الباركودات: " + (err.response?.data?.message || err.message));
    } finally {
      setAssigning(false);
    }
  };

  const handlePrint = () => {
    const url = apparelCatalogApi.getPrintLabelsUrl(productId, labelSize, copies);
    window.open(url, "_blank");
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm" dir="rtl">
      <div className="w-full max-w-lg rounded-2xl border border-border bg-card p-6 shadow-2xl space-y-5">
        <div className="flex items-center justify-between border-b border-border pb-3">
          <div className="flex items-center gap-2.5">
            <Tag className="h-5 w-5 text-primary" />
            <h3 className="text-base font-bold text-foreground">طباعة باركودات الملابس</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-muted-foreground hover:bg-muted"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div>
          <div className="text-sm font-semibold text-foreground">{productTitle}</div>
          <p className="text-xs text-muted-foreground mt-0.5">
            عدد المتغيرات: {variants.length} مقاس ولون
          </p>
        </div>

        {/* خطوة التحقق من الباركود */}
        <div className="rounded-xl border border-border bg-muted/30 p-3.5 space-y-2">
          <div className="text-xs font-semibold text-foreground">تجهيز الباركودات:</div>
          <p className="text-xs text-muted-foreground">
            تأكد من توليد أكواد باركود EAN/Code128 لكل مقاس ولون قبل الطباعة.
          </p>
          <button
            type="button"
            onClick={handleAssignMissing}
            disabled={assigning}
            className="px-3 py-1.5 rounded-lg bg-secondary text-secondary-foreground text-xs font-bold hover:bg-secondary/80 disabled:opacity-50"
          >
            {assigning ? "جاري التعيين..." : "توليد وتعيين باركود للمقاسات الناقصة"}
          </button>
          {assignedStatus && (
            <div className="text-xs text-primary font-medium mt-1">{assignedStatus}</div>
          )}
        </div>

        {/* إعدادات حجم ملصق الباركود */}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">مقاس الملصق</label>
            <select
              value={labelSize}
              onChange={(e) => setLabelSize(e.target.value)}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium"
            >
              <option value="small">صغير (38 × 25 مم)</option>
              <option value="medium">متوسط قياسي (50 × 25 مم)</option>
              <option value="large">كبير (50 × 30 مم)</option>
            </select>
          </div>
          <div>
            <label className="text-xs font-semibold text-foreground mb-1 block">عدد النسخ لكل قطعة</label>
            <input
              type="number"
              min="1"
              max="20"
              value={copies}
              onChange={(e) => setCopies(Math.max(1, parseInt(e.target.value) || 1))}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium"
            />
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 pt-3 border-t border-border">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl border border-border text-xs font-medium hover:bg-muted"
          >
            إلغاء
          </button>
          <button
            type="button"
            onClick={handlePrint}
            className="flex items-center gap-2 px-5 py-2 rounded-xl bg-primary text-primary-foreground text-xs font-bold hover:bg-primary/90 shadow-md"
          >
            <Printer className="h-4 w-4" />
            فتح صفحة الطباعة
            <ExternalLink className="h-3 w-3" />
          </button>
        </div>
      </div>
    </div>
  );
}
