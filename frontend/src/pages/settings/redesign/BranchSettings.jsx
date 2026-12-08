/**
 * BranchSettings — /settings/shop/branches/:branchId: one branch's data.
 *
 * A Location carries only name, code, is_active and hours — there is no phone
 * or address field and no delete endpoint, so the page does not pretend
 * otherwise: the danger zone deactivates the branch (the real close action),
 * and a one-line note says phone/address have no field yet. Hours go through
 * the shared hoursPayload: a half-filled day is dropped, {} means "follows
 * the store".
 */
import React from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/lib/api";
import { hoursPayload } from "@/components/settings/BranchPanels";
import { loadShopBranches } from "./redesignSettings";
import { DenseGroup, RedesignPage, RowToggle, SavedLine } from "./RedesignRows";

const DAYS = [
  { key: "sat", ar: "السبت" },
  { key: "sun", ar: "الأحد" },
  { key: "mon", ar: "الاثنين" },
  { key: "tue", ar: "الثلاثاء" },
  { key: "wed", ar: "الأربعاء" },
  { key: "thu", ar: "الخميس" },
  { key: "fri", ar: "الجمعة" },
];

function blankWeek(hours) {
  const next = {};
  for (const d of DAYS) {
    const spec = hours?.[d.key] || null;
    next[d.key] = spec
      ? { closed: Boolean(spec.closed), open: spec.open || "", close: spec.close || "" }
      : { closed: true, open: "", close: "" };
  }
  return next;
}

export function BranchSettings() {
  const { branchId } = useParams();
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [saved, setSaved] = React.useState("");
  const [branch, setBranch] = React.useState(null);
  const [form, setForm] = React.useState(null);
  const [week, setWeek] = React.useState(null);
  const [saving, setSaving] = React.useState(false);
  const [disarmTimer, setDisarmTimer] = React.useState(null);
  const [armed, setArmed] = React.useState(false);

  React.useEffect(() => () => {
    if (disarmTimer) clearTimeout(disarmTimer);
  }, [disarmTimer]);

  React.useEffect(() => {
    let alive = true;
    loadShopBranches()
      .then((rows) => {
        if (!alive) return;
        const found = rows.find((b) => String(b.id) === String(branchId)) || null;
        setBranch(found);
        if (found) {
          setForm({ name: found.name, code: found.code || "", is_active: found.is_active });
          setWeek(blankWeek(found.hours));
        }
        setLoading(false);
      })
      .catch((e) => {
        if (!alive) return;
        setError(e?.message || "تعذّر تحميل الفرع.");
        setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [branchId]);

  const flash = () => {
    setSaved("✓ تم الحفظ");
    setTimeout(() => setSaved(""), 2500);
  };

  const patch = async (body) => {
    setSaving(true);
    setError("");
    try {
      await api(`/hierarchy/locations/${branch.id}`, { method: "PATCH", body });
      flash();
      return true;
    } catch (e) {
      setError(e?.message || "تعذّر الحفظ — جرّب تاني.");
      return false;
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <RedesignPage title="بيانات الفرع" sub="بيانات الفرع ده بس. التعديل بيتحفظ فوراً.">
        <p className="py-6 text-[13px] text-muted-foreground">جارٍ التحميل…</p>
      </RedesignPage>
    );
  }

  if (!branch) {
    return (
      <RedesignPage title="بيانات الفرع" sub="">
        <p className="py-6 text-[13px]">الفرع ده مش موجود.</p>
        <Link to="/settings/shop" className="text-[13px] font-semibold text-primary underline">
          رجوع للمحل والفروع
        </Link>
      </RedesignPage>
    );
  }

  const saveData = () => {
    if (!form) return;
    void patch({ name: form.name, code: form.code || null, is_active: form.is_active });
  };

  const saveHours = () => {
    if (!week) return;
    void patch({ hours: hoursPayload(week) });
  };

  const clearHours = () => {
    void patch({ hours: {} }).then((ok) => {
      if (ok) setWeek(blankWeek(null));
    });
  };

  const stopBranch = () => {
    if (!armed) {
      setArmed(true);
      setDisarmTimer(setTimeout(() => setArmed(false), 3500));
      return;
    }
    setArmed(false);
    void patch({ is_active: false }).then((ok) => {
      if (ok) setForm((f) => ({ ...f, is_active: false }));
    });
  };

  const setDay = (key, change) =>
    setWeek((w) => ({ ...w, [key]: { ...w[key], ...change } }));

  return (
    <RedesignPage title={`بيانات الفرع — ${branch.name}`} sub="بيانات الفرع ده بس. التعديل بيتحفظ فوراً وبيأثر على الفرع ده بس.">
      <Link to="/settings/shop" className="rs-page-message block text-[13px] font-semibold text-primary">
        ‹ رجوع للمحل والفروع
      </Link>
      <SavedLine saved={saved} error={error} />

      <DenseGroup title="بيانات الفرع">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border px-4 py-2 min-h-[48px]">
          <div className="min-w-0 flex-1">
            <label htmlFor="branch-name" className="block text-[14px] font-medium leading-5">
              اسم الفرع
            </label>
          </div>
          <input
            id="branch-name"
            value={form?.name ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            onBlur={saveData}
            className="rs-dense-control-wide h-10 rounded-lg border border-border bg-background px-3 text-[14px]"
          />
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border px-4 py-2 min-h-[48px]">
          <div className="min-w-0 flex-1">
            <label htmlFor="branch-code" className="block text-[14px] font-medium leading-5">
              كود الفرع
            </label>
            <p className="mt-0.5 text-[12.5px] text-muted-foreground">بيظهر في الفواتير والتقارير.</p>
          </div>
          <input
            id="branch-code"
            dir="ltr"
            value={form?.code ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, code: e.target.value.toUpperCase() }))}
            onBlur={saveData}
            className="h-10 w-[160px] max-w-full rounded-lg border border-border bg-background px-3 text-[14px]"
          />
        </div>
        <RowToggle
          label="الفرع شغال وبيبيع دلوقتي"
          helper="لو وقّفته، مش هيظهر للكاشير ولا للعملاء."
          controlId="branch-active"
          checked={Boolean(form?.is_active)}
          onChange={(v) => {
            setForm((f) => ({ ...f, is_active: v }));
            void patch({ is_active: v });
          }}
        />
        <p className="px-4 py-2 text-[12.5px] text-muted-foreground">
          رقم التليفون وعنوان الفرع لسه مالهمش حقل في النظام — بيتسجلوا على مستوى المحل.
        </p>
      </DenseGroup>

      <DenseGroup title="ساعات عمل الفرع" id="branch-hours" className="xl:col-span-2">
        <div className="px-4 py-2 text-[12.5px] text-muted-foreground">
          {branch.hours ? "ساعات خاصة بالفرع." : "يتبع ساعات المحل — حدّد ساعات خاصة لو الفرع بيفتح في مواعيد مختلفة."}
        </div>
        {week &&
          DAYS.map((d) => (
            <div
              key={d.key}
              className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-1.5 text-[13px] last:border-b-0"
            >
              <span className="w-16 shrink-0 font-medium">{d.ar}</span>
              <label className="flex items-center gap-1.5 text-[12.5px] text-muted-foreground">
                <input
                  type="checkbox"
                  checked={week[d.key].closed}
                  onChange={(e) => setDay(d.key, { closed: e.target.checked })}
                />
                مغلق
              </label>
              {!week[d.key].closed && (
                <>
                  <input
                    type="time"
                    aria-label={`${d.ar} — وقت الفتح`}
                    value={week[d.key].open}
                    onChange={(e) => setDay(d.key, { open: e.target.value })}
                    className="rounded-md border border-border bg-background px-1.5 py-1 text-[12.5px]"
                  />
                  <span className="text-muted-foreground">إلى</span>
                  <input
                    type="time"
                    aria-label={`${d.ar} — وقت الإغلاق`}
                    value={week[d.key].close}
                    onChange={(e) => setDay(d.key, { close: e.target.value })}
                    className="rounded-md border border-border bg-background px-1.5 py-1 text-[12.5px]"
                  />
                </>
              )}
            </div>
          ))}
        <div className="flex flex-wrap items-center gap-3 px-4 py-2">
          <button
            type="button"
            onClick={saveHours}
            disabled={saving}
            className="h-9 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
          >
            حفظ ساعات الفرع
          </button>
          {branch.hours ? (
            <button
              type="button"
              onClick={clearHours}
              disabled={saving}
              className="h-9 rounded-lg border border-border bg-background px-4 text-[13px] font-semibold disabled:opacity-40"
            >
              مسح ساعات الفرع (يتبع ساعات المحل)
            </button>
          ) : null}
        </div>
      </DenseGroup>

      <DenseGroup title="منطقة الخطر">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 min-h-[48px]">
          <div className="min-w-0 flex-1">
            <p className="text-[14px] font-medium leading-5 text-destructive">إيقاف الفرع</p>
            <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">
              الفرع هيتوقف عن البيع ومش هيظهر للكاشير، وبياناته ومبيعاته القديمة بتفضل محفوظة. تقدر ترجّعه شغال في أي وقت من زرار «الفرع شغال» فوق.
            </p>
          </div>
          <button
            type="button"
            onClick={stopBranch}
            disabled={saving || form?.is_active === false}
            className="h-10 shrink-0 rounded-lg border border-destructive/40 bg-background px-4 text-[13px] font-semibold text-destructive disabled:opacity-40"
          >
            {armed ? "متأكد؟ اضغط تاني عشان توقّف الفرع" : "إيقاف الفرع"}
          </button>
        </div>
      </DenseGroup>
    </RedesignPage>
  );
}

export default BranchSettings;
