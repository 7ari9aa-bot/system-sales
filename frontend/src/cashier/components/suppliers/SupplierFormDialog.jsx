import { useEffect, useState } from "react";
import { Button } from "@/cashier/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/cashier/components/ui/dialog";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { useOptionalT } from "@/lib/i18n";

const blank = { name: "", company: "", agent: "", phone: "", city: "", address: "", notes: "", status: "active", taxId: "", email: "", paymentTermsDays: "" };

// إضافة مورد أو تعديل بياناته. المورد اللي له تعاملات ما بيتمسحش: بيتوقف بس.
export default function SupplierFormDialog({ open, onOpenChange, supplier, onSubmit, pending, error }) {
  const t = useOptionalT();
  const [form, setForm] = useState(blank);
  const [localError, setLocalError] = useState("");

  useEffect(() => {
    if (!open) return;
    setForm(supplier ? { name: supplier.name, company: supplier.company, agent: supplier.agent, phone: supplier.phone, city: supplier.city, address: supplier.address ?? "", notes: supplier.notes ?? "", status: supplier.status, taxId: supplier.taxId ?? "", email: supplier.email ?? "", paymentTermsDays: supplier.paymentTermsDays ?? "" } : blank);
    setLocalError("");
  }, [open, supplier]);

  const set = (field, value) => setForm((prev) => ({ ...prev, [field]: value }));

  function submit() {
    if (!form.name.trim()) {
      setLocalError("اكتب اسم المورد");
      return;
    }
    setLocalError("");
    onSubmit({
      name: form.name.trim(),
      company: form.company.trim() || null,
      contact_name: form.agent.trim() || null,
      phone: form.phone.trim() || null,
      city: form.city.trim() || null,
      address: form.address.trim() || null,
      notes: form.notes.trim() || null,
      tax_registration_number: form.taxId.trim() || null,
      email: form.email.trim() || null,
      payment_terms_days: String(form.paymentTermsDays).trim() === "" ? null : Number(form.paymentTermsDays),
      ...(supplier ? { status: form.status } : {}),
    });
  }

  const shown = localError || error;
  const field = (label, key, props = {}) => (
    <div>
      <Label className="mb-1.5 block text-xs text-muted-foreground">{label}</Label>
      <Input value={form[key]} onChange={(e) => set(key, e.target.value)} {...props} />
    </div>
  );

  return (
    <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent dir="rtl" className="max-w-xl">
        <DialogHeader>
          <DialogTitle className="font-heading text-base">{supplier ? "تعديل بيانات المورد" : "إضافة مورد جديد"}</DialogTitle>
          <DialogDescription>يُحسب رصيد المورد تلقائيًا من فواتيره ومدفوعاته ومرتجعاته، ولا يُكتب يدويًا.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="sm:col-span-2">{field("اسم المورد", "name", { maxLength: 255, autoFocus: true })}</div>
          {field("التخصص / الشركة", "company", { maxLength: 255 })}
          {field("المسؤول", "agent", { maxLength: 255 })}
          {field("الهاتف", "phone", { maxLength: 31, inputMode: "tel", className: "num" })}
          {field("المدينة", "city", { maxLength: 80 })}
          <div className="sm:col-span-2">{field(t("sup.address", "العنوان"), "address", { maxLength: 2000 })}</div>
          {field(t("pur.taxId", "الرقم الضريبي"), "taxId", { maxLength: 31, className: "num" })}
          {field(t("pur.email", "البريد الإلكتروني"), "email", { maxLength: 255, inputMode: "email", className: "num" })}
          {field(t("pur.termsDays", "أجل الدفع (أيام)"), "paymentTermsDays", { inputMode: "numeric", className: "num" })}
          <div className="sm:col-span-2">{field("ملاحظات", "notes", { maxLength: 2000 })}</div>
          {supplier && (
            <div className="sm:col-span-2">
              <Label className="mb-1.5 block text-xs text-muted-foreground">الحالة</Label>
              <div className="flex gap-3">
                {[["active", "نشط"], ["inactive", "متوقف"]].map(([value, label]) => (
                  <Button key={value} type="button" variant={form.status === value ? "default" : "outline"} onClick={() => set("status", value)}>
                    {label}
                  </Button>
                ))}
              </div>
              {form.status === "inactive" && <p className="mt-1.5 text-xs text-muted-foreground">لا يمكن تسجيل فواتير جديدة للمورد المتوقف، ويبقى تاريخه محفوظًا.</p>}
            </div>
          )}
        </div>
        {shown && (
          <p role="alert" className="rounded-md border border-[#F1C7C3] bg-[#FDECEA] px-3 py-2 text-xs font-semibold text-[#B3261E]">
            {shown}
          </p>
        )}
        <DialogFooter className="gap-3">
          <Button variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>رجوع</Button>
          <Button className="font-bold" disabled={pending} onClick={submit}>
            {pending ? "جارٍ الحفظ..." : supplier ? "حفظ التعديلات" : "إضافة المورد"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
