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
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { WeekHoursEditor } from "./WeekHoursEditor";
import { blankWeek, branchHoursPayload, validateWeek, weekFromBranchHours } from "./workingHours";
import { loadShopBranches } from "./redesignSettings";
import { DenseGroup, RedesignPage, RowToggle, SavedLine } from "./RedesignRows";
import { V2Layout } from "./V2Sections";


export function BranchSettings() {
  const t = useT();
  const { lang } = useI18n();
  const { branchId } = useParams();
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [saved, setSaved] = React.useState("");
  const [branch, setBranch] = React.useState(null);
  const [form, setForm] = React.useState(null);
  const [week, setWeek] = React.useState(null);
  const [saving, setSaving] = React.useState(false);
  const [confirmStop, setConfirmStop] = React.useState(false);
  const [hoursMode, setHoursMode] = React.useState("inherit");

  const [attempt, setAttempt] = React.useState(0);
  React.useEffect(() => {
    let alive = true;
    setLoading(true);
    loadShopBranches()
      .then((rows) => {
        if (!alive) return;
        const found = rows.find((b) => String(b.id) === String(branchId)) || null;
        if (!found && rows.partialError) {
          setError(rows.partialError?.message || t("rd.branch.loadError"));
        }
        setBranch(found);
        if (found) {
          setForm({ name: found.name, code: found.code || "", is_active: found.is_active });
          const own = weekFromBranchHours(found.hours);
          setHoursMode(own ? "own" : "inherit");
          setWeek(own || blankWeek());
        }
        setLoading(false);
      })
      .catch((e) => {
        if (!alive) return;
        setError(e?.message || t("rd.branch.loadError"));
        setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [branchId, attempt]);

  const flash = () => {
    setSaved(t("rd.shop.savedCheck"));
    setTimeout(() => setSaved(""), 2500);
  };

  const patch = async (body) => {
    setSaving(true);
    setError("");
    try {
      const updated = await api(`/hierarchy/locations/${branch.id}`, { method: "PATCH", body });
      if (updated && typeof updated === "object" && updated.name) {
        setBranch((b) => ({ ...b, ...updated }));
        // Merge only what was patched: a response must not clobber a
        // concurrent edit in another field.
        setForm((f) => ({
          ...f,
          ...("name" in body ? { name: updated.name } : {}),
          ...("code" in body ? { code: updated.code || "" } : {}),
          ...("is_active" in body ? { is_active: updated.is_active } : {}),
        }));
      } else {
        setBranch((b) => ({ ...b, ...body }));
      }
      flash();
      return true;
    } catch (e) {
      setError(e?.message || t("rd.common.saveError"));
      return false;
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <RedesignPage title={t("rd.branch.data")} sub={t("rd.branch.descShort")}>
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  if (!branch) {
    return (
      <RedesignPage title={t("rd.branch.data")} sub="">
        <p className="py-6 text-[13px]">{error || t("rd.branch.notFound")}</p>
        {error ? (
          <button type="button" onClick={() => setAttempt((a) => a + 1)} className="me-3 text-[13px] font-semibold text-primary underline">
            {t("common.retry", "حاول تاني")}
          </button>
        ) : null}
        <Link to="/settings/shop" className="text-[13px] font-semibold text-primary underline">
          {t("rd.branch.back")}
        </Link>
      </RedesignPage>
    );
  }

  const saveData = () => {
    if (!form) return;
    const name = form.name.trim();
    if (!name) { setError(t("rd.branch.nameRequired", "اسم الفرع ماينفعش يبقى فاضي.")); return; }
    if (name === branch.name && (form.code || "") === (branch.code || "")) return;
    void patch({ name, code: form.code || null });
  };

  const saveHours = () => {
    if (!week) return;
    if (hoursMode === "inherit") {
      void patch({ hours: {} });
      return;
    }
    const errors = validateWeek(week, lang);
    if (errors.length) {
      setError(errors.join(" "));
      setSaved("");
      return;
    }
    void patch({ hours: branchHoursPayload(week) });
  };

  const stopBranch = () => {
    void patch({ is_active: false }).then((ok) => {
      if (ok) {
        setForm((f) => ({ ...f, is_active: false }));
        setBranch((b) => ({ ...b, is_active: false }));
        setConfirmStop(false);
      }
    });
  };

  return (
    <div className="v2-page">
    <RedesignPage columns={false} title={t("rd.branch.titleWithName", { name: form?.name || branch.name })} sub={t("rd.branch.desc")}>
      <V2Layout sections={[
        { id: "branch-data", label: t("rd.branch.data") },
        { id: "branch-hours", label: t("rd.branch.hours") },
        { id: "branch-danger", label: t("rd.branch.danger") },
      ]}>
      <Link to="/settings/shop" className="rs-page-message block text-[13px] font-semibold text-primary">
        {t("rd.branch.backArrow")}
      </Link>
      <SavedLine saved={saved} error={error} />

      <DenseGroup title={t("rd.branch.data")} desc={t("rd.branch.dataDesc")} id="branch-data">
        <div className="grid items-center gap-x-6 gap-y-1 border-b border-border px-4 py-2 min-h-[48px] sm:grid-cols-[minmax(180px,300px)_minmax(0,420px)] sm:justify-start">
          <div className="min-w-0 w-[min(420px,100%)]">
            <label htmlFor="branch-name" className="block text-[14px] font-medium leading-5">
              {t("rd.branch.name")}
            </label>
          </div>
          <input
            id="branch-name"
            value={form?.name ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
            onBlur={saveData}
            className="h-[38px] w-full min-w-0 rounded-lg border border-border bg-background px-3 text-[14px]"
          />
        </div>
        <div className="grid items-center gap-x-6 gap-y-1 border-b border-border px-4 py-2 min-h-[48px] sm:grid-cols-[minmax(180px,300px)_minmax(0,420px)] sm:justify-start">
          <div className="min-w-0 w-[min(420px,100%)]">
            <label htmlFor="branch-code" className="block text-[14px] font-medium leading-5">
              {t("rd.branch.code")}
            </label>
            <p className="mt-0.5 text-[12.5px] text-muted-foreground">{t("rd.branch.codeHint")}</p>
          </div>
          <input
            id="branch-code"
            dir="ltr"
            value={form?.code ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, code: e.target.value.toUpperCase() }))}
            onBlur={saveData}
            className="h-[38px] w-[160px] max-w-full rounded-lg border border-border bg-background px-3 text-[14px]"
          />
        </div>
        <RowToggle
          label={t("rd.branch.active")}
          helper={t("rd.branch.activeHint")}
          controlId="branch-active"
          checked={Boolean(form?.is_active)}
          onChange={(v) => {
            const prev = form?.is_active;
            setForm((f) => ({ ...f, is_active: v }));
            void patch({ is_active: v }).then((ok) => {
              if (!ok) setForm((f) => ({ ...f, is_active: prev }));
            });
          }}
        />
        <p className="px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.branch.phoneNote")}
        </p>
      </DenseGroup>

      <DenseGroup title={t("rd.branch.hoursTitle")} desc={t("rd.branch.hoursDesc")} id="branch-hours">
        <div className="flex flex-wrap gap-2 border-b border-border px-4 py-3" role="radiogroup" aria-label={t("rd.branch.hoursTitle")}>
          <button
            type="button"
            role="radio"
            aria-checked={hoursMode === "inherit"}
            onClick={() => setHoursMode("inherit")}
            className={`h-9 rounded-lg border px-3 text-[13px] font-semibold ${hoursMode === "inherit" ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background"}`}
          >
            {t("rd.branch.inheritHours")}
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={hoursMode === "own"}
            onClick={() => setHoursMode("own")}
            className={`h-9 rounded-lg border px-3 text-[13px] font-semibold ${hoursMode === "own" ? "border-primary bg-primary text-primary-foreground" : "border-border bg-background"}`}
          >
            {t("rd.branch.ownHours")}
          </button>
        </div>
        {hoursMode === "inherit" ? (
          <p className="px-4 py-3 text-[13px] text-muted-foreground">
            {t("rd.branch.inheritNote")}
          </p>
        ) : week ? (
          <WeekHoursEditor week={week} onChange={setWeek} idPrefix="branch-hours" />
        ) : null}
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <button
            type="button"
            onClick={saveHours}
            disabled={saving}
            className="h-9 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
          >
            {t("rd.branch.hoursSave")}
          </button>
        </div>
      </DenseGroup>

      <DenseGroup title={t("rd.branch.danger")} desc={t("rd.branch.dangerDesc")} id="branch-danger">
        <div className="grid items-center gap-x-6 gap-y-1 px-4 py-2 min-h-[48px] sm:grid-cols-[minmax(180px,420px)_auto] sm:justify-start">
          <div className="min-w-0 w-[min(420px,100%)]">
            <p className="text-[14px] font-medium leading-5 text-destructive">{t("rd.branch.stop")}</p>
            <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">
              {t("rd.branch.stopBody")}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setConfirmStop(true)}
            disabled={saving || form?.is_active === false}
            className="h-[38px] shrink-0 rounded-lg border border-destructive/40 bg-background px-4 text-[13px] font-semibold text-destructive disabled:opacity-40"
          >
            {form?.is_active === false ? t("rd.branch.stopped") : t("rd.branch.stop")}
          </button>
        </div>
      </DenseGroup>
      {confirmStop ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="stop-branch-title" onClick={(e) => { if (e.target === e.currentTarget) setConfirmStop(false); }} onKeyDown={(e) => { if (e.key === "Escape") setConfirmStop(false); }}>
          <div className="w-full max-w-[380px] rounded-2xl bg-background p-5 shadow-xl">
            <h3 id="stop-branch-title" className="text-[17px] font-semibold">
              {t("rd.branch.stopConfirmTitle", { name: form?.name || branch.name })}
            </h3>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
              {t("rd.branch.stopConfirmBody")}
            </p>
            <div className="mt-4 flex gap-2">
              <button type="button" onClick={() => setConfirmStop(false)} className="h-10 flex-1 rounded-lg border border-border bg-background text-[14px] font-semibold">
                {t("rd.branch.cancel")}
              </button>
              <button type="button" onClick={stopBranch} disabled={saving} className="h-10 flex-1 rounded-lg bg-destructive px-4 text-[14px] font-semibold text-white disabled:opacity-40">
                {t("rd.branch.stopConfirm")}
              </button>
            </div>
          </div>
        </div>
      ) : null}
      </V2Layout>
    </RedesignPage>
    </div>
  );
}

export default BranchSettings;
