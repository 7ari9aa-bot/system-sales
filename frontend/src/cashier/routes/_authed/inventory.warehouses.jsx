import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeftRight, Boxes, MapPin, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import { BTN, BTN_PRIMARY } from "@/cashier/components/ui-kit/ledgerStyles";
import { useOptionalT } from "@/lib/i18n";
import { supplyChainApi } from "@/lib/supplyChainApi";
import { posApi } from "@/cashier/api/posApi";
import { stockSummaryFromApi } from "@/cashier/api/stockAdapter";
import { fmtInt } from "@/cashier/lib/format";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import { SETTINGS_WRITE } from "@/lib/settingsAccess";

const HERO_IMAGE =
  "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/3dfcc7412_generated_image.png";

const INPUT =
  "h-10 rounded-lg border border-border bg-background px-3 text-[13px] text-foreground";
const CARD = "rounded-2xl border border-border bg-card p-4";

/**
 * الفروع والمخازن: كل فرع بطاقة بأرقامه الحقيقية (قطع، تنبيهات، وارد)،
 * وإضافة فرع وتعديله وإيقافه وإعادة تفعيله، ومواقع التخزين داخله.
 * إنشاء المخزن وتعديله بصلاحية إعدادات المتجر كما يفرض الخادم، والمواقع
 * بصلاحية المخزون.
 */
export default function WarehousesPage() {
  const t = useOptionalT();
  const access = usePermissions();
  const canSettings = mayWrite(access, SETTINGS_WRITE);
  const canInventory = mayWrite(access, INVENTORY_WRITE);
  const [warehouses, setWarehouses] = useState(null);
  const [summaries, setSummaries] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: "", code: "", address: "" });
  const [editing, setEditing] = useState(null);
  const [locationsOf, setLocationsOf] = useState(null);
  const [locations, setLocations] = useState([]);
  const [locationForm, setLocationForm] = useState({ name: "", code: "" });

  const load = useCallback(async () => {
    setError("");
    try {
      const [rows, branchSummaries] = await Promise.all([
        supplyChainApi.listWarehouses(true),
        // One aggregate for every branch, never a request per branch.
        posApi.stockSummariesByWarehouse().catch(() => []),
      ]);
      setWarehouses(rows);
      setSummaries(
        Object.fromEntries(
          branchSummaries.map((row) => [row.warehouse_id, stockSummaryFromApi(row)]),
        ),
      );
    } catch (e) {
      setError(e?.message || t("cashier.branch.warehousesLoadError", "تعذّر تحميل الفروع والمخازن"));
      setWarehouses([]);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function createWarehouse() {
    if (!form.name.trim() || busy) return;
    setBusy(true);
    try {
      await supplyChainApi.createWarehouse({
        name: form.name.trim(),
        code: form.code.trim() || null,
        address: form.address.trim() || null,
      });
      setForm({ name: "", code: "", address: "" });
      toast.success(t("cashier.branch.branchAdded", "أُضيف الفرع"));
      await load();
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.branchAddError", "تعذّرت إضافة الفرع"));
    } finally {
      setBusy(false);
    }
  }

  async function saveWarehouse(w) {
    if (busy) return;
    setBusy(true);
    try {
      await supplyChainApi.updateWarehouse(w.id, {
        name: editing.name.trim(),
        address: editing.address.trim() || null,
      });
      setEditing(null);
      toast.success(t("cashier.branch.branchSaved", "حُفظ الفرع"));
      await load();
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.branchSaveError", "تعذّر حفظ الفرع"));
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(w) {
    if (busy) return;
    setBusy(true);
    try {
      await supplyChainApi.updateWarehouse(w.id, { is_active: !w.is_active });
      toast.success(w.is_active ? t("cashier.branch.branchRetired", "أُوقف الفرع") : t("cashier.branch.branchReactivated", "أُعيد تفعيل الفرع"));
      await load();
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.branchToggleError", "تعذّر تغيير حالة الفرع"));
    } finally {
      setBusy(false);
    }
  }

  async function openLocations(w) {
    if (locationsOf === w.id) {
      setLocationsOf(null);
      return;
    }
    setLocationsOf(w.id);
    setLocations([]);
    try {
      setLocations(await supplyChainApi.listLocations(w.id));
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.locationsLoadError", "تعذّر تحميل مواقع التخزين"));
    }
  }

  async function createLocation(w) {
    if (!locationForm.name.trim() || !locationForm.code.trim() || busy) return;
    setBusy(true);
    try {
      await supplyChainApi.createLocation(w.id, {
        name: locationForm.name.trim(),
        code: locationForm.code.trim(),
      });
      setLocationForm({ name: "", code: "" });
      setLocations(await supplyChainApi.listLocations(w.id));
      toast.success(t("cashier.branch.locationAdded", "أُضيف موقع التخزين"));
    } catch (e) {
      toast.error(e?.message || t("cashier.branch.locationAddError", "تعذّرت إضافة موقع التخزين"));
    } finally {
      setBusy(false);
    }
  }

  const activeCount = (warehouses ?? []).filter((w) => w.is_active).length;

  return (
    <LedgerPage
      hero={
        <PageHero
          image={HERO_IMAGE}
          imageAlt={t("cashier.branch.heroAlt", "صناديق وملابس على رفوف المخزن")}
          title={t("cashier.branch.warehousesTitle", "الفروع والمخازن")}
          description={t("cashier.branch.warehousesDesc", "كل فرع أو مخزن له رصيده وحدّ إعادة طلبه وواردُه. أضف فرعًا ثانيًا لتفتح تحويلات الفروع وإعادة التموين بين الفروع. بيانات الفرع وساعات عمله في إعدادات المتجر.")}
        >
          <Button asChild className={BTN}>
            <Link to="/cashier/inventory/transfers">
              <ArrowLeftRight className="h-4 w-4 shrink-0 !text-foreground" />
              <span className="!text-foreground font-medium">{t("cashier.branch.transfersTitle", "تحويلات الفروع")}</span>
            </Link>
          </Button>
          <Button asChild className={BTN}>
            <Link to="/settings/shop/branches">
              <span className="!text-foreground font-medium">{t("cashier.branch.branchSettingsLink", "بيانات الفروع وساعات العمل")}</span>
            </Link>
          </Button>
          <Button asChild className={BTN}>
            <Link to="/cashier/inventory">
              <Boxes className="h-4 w-4 shrink-0 !text-foreground" />
              <span className="!text-foreground font-medium">{t("cashier.branch.stockLink", "المخزون")}</span>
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

      {warehouses === null ? (
        <p className="p-4 text-[13px] text-muted-foreground">{t("cashier.branch.loadingBranches", "جارٍ تحميل الفروع…")}</p>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {warehouses.map((w) => {
            const summary = summaries[w.id];
            const isEditing = editing?.id === w.id;
            return (
              <section key={w.id} className={CARD} aria-label={w.name}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h2 className="text-[15px] font-bold text-foreground">{w.name}</h2>
                    <p className="mt-0.5 text-[12px] text-muted-foreground">
                      {w.code ? `${w.code} — ` : ""}
                      {w.is_active ? t("cashier.branch.active", "نشط") : t("cashier.branch.retired", "موقوف")}
                      {w.address ? ` — ${w.address}` : ""}
                    </p>
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                      w.is_active
                        ? "bg-success/10 text-success"
                        : "bg-muted text-muted-foreground"
                    }`}
                  >
                    {w.is_active ? t("cashier.branch.active", "نشط") : t("cashier.branch.retired", "موقوف")}
                  </span>
                </div>

                <dl className="mt-3 grid grid-cols-3 gap-3 text-center">
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{t("cashier.branch.piecesOnShelf", "قطع على الرف")}</dt>
                    <dd className="num mt-0.5 text-[17px] font-bold">
                      {summary ? fmtInt(summary.pieces) : "…"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{t("cashier.branch.incoming", "وارد في الطريق")}</dt>
                    <dd className="num mt-0.5 text-[17px] font-bold">
                      {summary ? fmtInt(summary.incoming) : "…"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{t("cashier.branch.lowAlerts", "تنبيهات نقص")}</dt>
                    <dd className="num mt-0.5 text-[17px] font-bold">
                      {summary ? fmtInt(summary.alerts) : "…"}
                    </dd>
                  </div>
                </dl>

                {isEditing ? (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <input
                      className={INPUT}
                      value={editing.name}
                      onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                      aria-label={t("cashier.branch.branchName", "اسم الفرع")}
                    />
                    <input
                      className={INPUT}
                      value={editing.address}
                      onChange={(e) => setEditing({ ...editing, address: e.target.value })}
                      aria-label={t("cashier.branch.branchAddress", "عنوان الفرع")}
                      placeholder={t("cashier.branch.address", "العنوان")}
                    />
                    <Button className={BTN_PRIMARY} disabled={busy} onClick={() => void saveWarehouse(w)}>{t("cashier.branch.save", "حفظ")}</Button>
                    <Button className={BTN} onClick={() => setEditing(null)}>{t("cashier.branch.cancel", "إلغاء")}</Button>
                  </div>
                ) : (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Button
                      className={BTN}
                      disabled={!canSettings}
                      title={canSettings ? undefined : t("cashier.branch.needsSettingsWrite", "اطلب من صاحب المتجر منحك صلاحية إعدادات المتجر")}
                      data-testid={canSettings ? undefined : "warehouse-edit-readonly"}
                      onClick={() =>
                        setEditing({ id: w.id, name: w.name, address: w.address ?? "" })
                      }
                    >{t("cashier.branch.edit", "تعديل")}</Button>
                    <Button
                      className={BTN}
                      disabled={!canSettings || busy}
                      title={canSettings ? undefined : t("cashier.branch.needsSettingsWrite", "اطلب من صاحب المتجر منحك صلاحية إعدادات المتجر")}
                      onClick={() => void toggleActive(w)}
                    >
                      {w.is_active ? t("cashier.branch.retireBranch", "إيقاف الفرع") : t("cashier.branch.reactivate", "إعادة التفعيل")}
                    </Button>
                    <Button className={BTN} onClick={() => void openLocations(w)}>
                      <MapPin className="h-4 w-4" />{t("cashier.branch.storageLocations", "مواقع التخزين")}</Button>
                    <Button asChild className={BTN}>
                      <Link to={`/cashier/inventory?warehouse=${w.id}`}>{t("cashier.branch.branchStockLink", "مخزون هذا الفرع")}</Link>
                    </Button>
                  </div>
                )}

                {locationsOf === w.id ? (
                  <div className="mt-3 border-t border-border pt-3">
                    {locations.length === 0 ? (
                      <p className="text-[12.5px] text-muted-foreground">{t("cashier.branch.noLocations", "لا مواقع تخزين مسجلة داخل هذا الفرع بعد.")}</p>
                    ) : (
                      <ul className="flex flex-wrap gap-2">
                        {locations.map((loc) => (
                          <li
                            key={loc.id}
                            className="rounded-lg border border-border px-2.5 py-1 text-[12px]"
                          >
                            {loc.name} <span className="text-muted-foreground">({loc.code})</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <input
                        className={INPUT}
                        value={locationForm.name}
                        onChange={(e) =>
                          setLocationForm({ ...locationForm, name: e.target.value })
                        }
                        aria-label={t("cashier.branch.locationName", "اسم موقع التخزين")}
                        placeholder={t("cashier.branch.locationNamePlaceholder", "اسم الموقع")}
                      />
                      <input
                        className={INPUT}
                        value={locationForm.code}
                        onChange={(e) =>
                          setLocationForm({ ...locationForm, code: e.target.value })
                        }
                        aria-label={t("cashier.branch.locationCode", "كود موقع التخزين")}
                        placeholder={t("cashier.branch.code", "الكود")}
                        dir="ltr"
                      />
                      <Button
                        className={BTN}
                        disabled={!canInventory || busy}
                        title={canInventory ? undefined : t("cashier.branch.needsInventoryWrite", "اطلب من صاحب المتجر منحك صلاحية المخزون")}
                        onClick={() => void createLocation(w)}
                      >{t("cashier.branch.addLocation", "إضافة موقع")}</Button>
                    </div>
                  </div>
                ) : null}
              </section>
            );
          })}
        </div>
      )}

      <section className={CARD} aria-label={t("cashier.branch.addBranchTitle", "إضافة فرع أو مخزن")}>
        <h2 className="text-[14px] font-bold">{t("cashier.branch.addBranchTitle", "إضافة فرع أو مخزن")}</h2>
        <p className="mt-1 text-[12.5px] text-muted-foreground">
          {activeCount < 2
            ? t("cashier.branch.oneBranchNote", "لديك فرع نشط واحد؛ بإضافة فرع ثانٍ تُفتح تحويلات الفروع والتموين من فائض فرع آخر.")
            : t("cashier.branch.newBranchNote", "كل فرع جديد يبدأ برصيد صفر، وتنقل إليه البضاعة بتحويل أو توريد.")}
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            className={INPUT}
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            aria-label={t("cashier.branch.newBranchName", "اسم الفرع الجديد")}
            placeholder={t("cashier.branch.branchName", "اسم الفرع")}
          />
          <input
            className={INPUT}
            value={form.code}
            onChange={(e) => setForm({ ...form, code: e.target.value })}
            aria-label={t("cashier.branch.newBranchCode", "كود الفرع الجديد")}
            placeholder={t("cashier.branch.codeOptional", "الكود (اختياري)")}
            dir="ltr"
          />
          <input
            className={INPUT}
            value={form.address}
            onChange={(e) => setForm({ ...form, address: e.target.value })}
            aria-label={t("cashier.branch.newBranchAddress", "عنوان الفرع الجديد")}
            placeholder={t("cashier.branch.addressOptional", "العنوان (اختياري)")}
          />
          <Button
            className={BTN_PRIMARY}
            disabled={!canSettings || busy || !form.name.trim()}
            title={canSettings ? undefined : t("cashier.branch.needsSettingsWrite", "اطلب من صاحب المتجر منحك صلاحية إعدادات المتجر")}
            data-testid={canSettings ? undefined : "warehouse-create-readonly"}
            onClick={() => void createWarehouse()}
          >
            <Plus className="h-4 w-4" />{t("cashier.branch.addBranch", "إضافة الفرع")}</Button>
        </div>
      </section>
    </LedgerPage>
  );
}
