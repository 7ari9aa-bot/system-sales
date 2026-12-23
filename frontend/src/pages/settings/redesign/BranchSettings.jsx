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
import { EmptyState, SettingsButton, SettingsNotice } from "@/components/settings/ui";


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
        {error ? (
          <SettingsNotice tone="error" className="text-[13px]">{error}</SettingsNotice>
        ) : (
          <EmptyState desc={t("rd.branch.notFound")} />
        )}
        <div className="flex flex-wrap items-center gap-3">
          {error ? (
            <SettingsButton type="button" variant="secondary" size="sm" onClick={() => setAttempt((a) => a + 1)}>
              {t("common.retry", "حاول مرة أخرى")}
            </SettingsButton>
          ) : null}
          <Link to="/settings/shop/branches" className="text-[13px] font-semibold text-primary underline">
            {t("rd.branch.back")}
          </Link>
        </div>
      </RedesignPage>
    );
  }

  const saveData = () => {
    if (!form) return;
    const name = form.name.trim();
    if (!name) { setError(t("rd.branch.nameRequired", "لا يجوز أن يكون اسم الفرع فارغًا.")); return; }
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
      <Link to="/settings/shop/branches" className="rs-page-message block text-[13px] font-semibold text-primary">
        {t("rd.branch.backArrow")}
      </Link>
      <SavedLine saved={saved} error={error} />

      <DenseGroup title={t("rd.branch.data")} desc={t("rd.branch.dataDesc")} id="branch-data">
        <div className="rs-dense-row">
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
            className="w-full min-w-0"
          />
        </div>
        <div className="rs-dense-row">
          <div className="min-w-0 w-[min(420px,100%)]">
            <label htmlFor="branch-code" className="block text-[14px] font-medium leading-5">
              {t("rd.branch.code")}
            </label>
            <p className="mt-0.5 text-[12.5px] text-muted-foreground">{t("rd.branch.codeHint")}</p>
          </div>
          <input
            id="branch-code"
            dir="ltr"
            autoComplete="off"
            spellCheck={false}
            value={form?.code ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, code: e.target.value.toUpperCase() }))}
            onBlur={saveData}
            className="rs-inline-input" style={{ width: 160 }}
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
          <SettingsButton type="button"
            variant={hoursMode === "inherit" ? "primary" : "secondary"}
            size="sm"
            role="radio"
            aria-checked={hoursMode === "inherit"}
            onClick={() => setHoursMode("inherit")}
            className="h-9"
          >
            {t("rd.branch.inheritHours")}
          </SettingsButton>
          <SettingsButton type="button"
            variant={hoursMode === "own" ? "primary" : "secondary"}
            size="sm"
            role="radio"
            aria-checked={hoursMode === "own"}
            onClick={() => setHoursMode("own")}
            className="h-9"
          >
            {t("rd.branch.ownHours")}
          </SettingsButton>
        </div>
        {hoursMode === "inherit" ? (
          <p className="px-4 py-3 text-[13px] text-muted-foreground">
            {t("rd.branch.inheritNote")}
          </p>
        ) : week ? (
          <WeekHoursEditor week={week} onChange={setWeek} idPrefix="branch-hours" />
        ) : null}
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <SettingsButton type="button"
            variant="primary"
            size="sm"
            onClick={saveHours}
            disabled={saving}
            aria-busy={saving || undefined}
            className="h-9"
          >
            {t("rd.branch.hoursSave")}
          </SettingsButton>
        </div>
      </DenseGroup>

      <DenseGroup title={t("rd.branch.danger")} desc={t("rd.branch.dangerDesc")} id="branch-danger">
        <div className="rs-dense-row border-b-0">
          <div className="min-w-0 w-[min(420px,100%)]">
            <p className="text-[14px] font-medium leading-5 text-destructive">{t("rd.branch.stop")}</p>
            <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">
              {t("rd.branch.stopBody")}
            </p>
          </div>
          <SettingsButton type="button"
            variant="secondary"
            onClick={() => setConfirmStop(true)}
            disabled={saving || form?.is_active === false}
            className="shrink-0 text-destructive"
          >
            {form?.is_active === false ? t("rd.branch.stopped") : t("rd.branch.stop")}
          </SettingsButton>
        </div>
      </DenseGroup>
      {confirmStop ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="stop-branch-title" onClick={(e) => { if (e.target === e.currentTarget) setConfirmStop(false); }} onKeyDown={(e) => { if (e.key === "Escape") setConfirmStop(false); }}>
          <div className="w-full max-w-[380px] rounded-2xl bg-background p-5 shadow-xl">
            <h3 id="stop-branch-title" className="text-[17px] font-semibold">
              <bdi>{t("rd.branch.stopConfirmTitle", { name: form?.name || branch.name })}</bdi>
            </h3>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">
              {t("rd.branch.stopConfirmBody")}
            </p>
            <div className="mt-4 flex gap-2">
              <SettingsButton type="button" variant="secondary" autoFocus onClick={() => setConfirmStop(false)} className="h-10 flex-1 text-[14px]">
                {t("rd.branch.cancel")}
              </SettingsButton>
              <SettingsButton type="button" variant="danger" onClick={stopBranch} disabled={saving} aria-busy={saving || undefined} className="h-10 flex-1 text-[14px]">
                {t("rd.branch.stopConfirm")}
              </SettingsButton>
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
