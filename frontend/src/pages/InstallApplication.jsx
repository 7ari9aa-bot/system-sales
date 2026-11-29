import React, { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowLeft, CheckCircle2, Download, Info, ShieldCheck } from "lucide-react";
import { api, invalidateCache } from "@/lib/api";
import { useAppShell } from "@/lib/appShell";
import { entitledApplications, installCopy, installState } from "@/lib/appInstall";
import { useI18n } from "@/lib/i18n";

/**
 * The screen that actually installs the chosen application on the store.
 *
 * The gate said "not installed" and sent the owner to workspace settings, where nothing can
 * be installed — a dead end dressed as a next step. This page says what will be recorded,
 * what it does not do (it cannot add anything unpaid), and puts the one button that calls
 * `POST /applications/install` in front of the owner. On success the shell cache is dropped
 * so the menu, the dashboard and the gate all read the new state instead of the old refusal.
 */
export default function InstallApplication() {
  const { lang } = useI18n();
  const copy = installCopy(lang);
  const navigate = useNavigate();
  const { shell } = useAppShell();
  const [covered, setCovered] = useState(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const state = installState(shell);

  useEffect(() => {
    let alive = true;
    api("/applications")
      .then((data) => {
        if (alive) setCovered(entitledApplications(data));
      })
      .catch(() => {
        if (alive) setCovered([]);
      });
    return () => {
      alive = false;
    };
  }, []);

  const install = useCallback(async () => {
    setBusy(true);
    setProblem("");
    try {
      const result = await api("/applications/install", { method: "POST" });
      const installed = Array.isArray(result?.installed) ? result.installed : [];
      // The menu and the gate are both built from the shell, so the cached refusal has to go
      // before anything navigates: otherwise the owner lands on the same wall they just left.
      invalidateCache("/applications");
      if (installed.length === 0) {
        setProblem(copy.nothingInstalled);
        return;
      }
      navigate("/dashboard", { replace: true });
    } catch (error) {
      setProblem(copy.failed);
    } finally {
      setBusy(false);
    }
  }, [copy.failed, copy.nothingInstalled, navigate]);

  const nothingCovered = Array.isArray(covered) && covered.length === 0;

  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-10">
      <div className="flex items-start gap-3">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border border-border bg-surface text-muted-foreground">
          <Download className="h-5 w-5" />
        </span>
        <div>
          <h1 className="text-xl font-semibold text-foreground">{copy.title}</h1>
          <p className="mt-1 text-sm leading-relaxed text-muted-foreground">{copy.lead}</p>
        </div>
      </div>

      {state === "installed" && (
        <section className="mt-6 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-emerald-800">
            <CheckCircle2 className="h-4 w-4" />
            {copy.installedTitle}
          </div>
          <p className="mt-1 text-xs text-emerald-800/80">{copy.installedBody}</p>
          <button
            onClick={() => navigate("/dashboard")}
            className="mt-3 inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            {copy.openDashboard}
            <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
          </button>
        </section>
      )}

      <section className="mt-6 rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-semibold text-foreground">{copy.coveredTitle}</h2>
        {covered === null ? (
          <p className="mt-2 text-xs text-muted-foreground">{copy.unknown}</p>
        ) : nothingCovered ? (
          <p className="mt-2 text-xs text-muted-foreground">{copy.coveredEmpty}</p>
        ) : (
          <ul className="mt-2 space-y-1.5">
            {covered.map((row) => (
              <li key={row.key} className="flex items-center justify-between text-xs">
                <span className="font-medium text-foreground">
                  {lang === "en" ? row.title_en : row.title_ar}
                </span>
                <span className="text-muted-foreground">{row.allowed ? "✓" : copy.button}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="mt-4 rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-semibold text-foreground">{copy.featuresTitle}</h2>
        <ul className="mt-2 grid gap-1.5 sm:grid-cols-2">
          {copy.features.map((line) => (
            <li key={line} className="flex items-start gap-2 text-xs text-muted-foreground">
              <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
              {line}
            </li>
          ))}
        </ul>
      </section>

      <section className="mt-4 rounded-xl border border-border bg-surface p-4">
        <h2 className="text-sm font-semibold text-foreground">{copy.stepsTitle}</h2>
        <ol className="mt-2 space-y-1.5">
          {copy.steps.map((step, index) => (
            <li key={step} className="flex items-start gap-2 text-xs text-muted-foreground">
              <span className="grid h-4 w-4 shrink-0 place-items-center rounded-full bg-muted text-[10px] font-semibold text-foreground">
                {index + 1}
              </span>
              {step}
            </li>
          ))}
        </ol>
      </section>

      {problem && (
        <p className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          <Info className="mt-0.5 h-4 w-4 shrink-0" />
          {problem}
        </p>
      )}

      {state !== "installed" && (
        <div className="mt-6 flex flex-wrap items-center gap-3">
          {state === "needs_install" ? (
            <button
              onClick={install}
              disabled={busy}
              className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
            >
              <Download className="h-4 w-4" />
              {busy ? copy.installing : copy.button}
            </button>
          ) : state === "blocked" ? (
            <Link
              to="/settings/billing"
              className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90"
            >
              {copy.billing}
              <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
            </Link>
          ) : null}
          <Link
            to="/settings/workspace"
            className="inline-flex items-center gap-2 rounded-lg border border-border px-4 py-2.5 text-sm font-medium text-foreground hover:bg-muted"
          >
            {copy.workspace}
          </Link>
        </div>
      )}
    </div>
  );
}
