/**
 * Settings home sections (HAMED 2026-12-11): «كل الإعدادات» and «سجل
 * النشاط» are no longer pages. Their unique functions live here, on the
 * main settings page (/settings/shop):
 * - pending change-request approvals at the TOP (only when pending),
 * - the settings-change history as a folded «السجل» section,
 * - the full registry editor behind a folded «متقدم» section.
 * All three stay owner-only, exactly as their old routes were guarded.
 * The heavy editors lazy-load only when their fold is first opened.
 */
import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import ChangeRequestList from "@/components/settings/ChangeRequestList";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { DenseGroup } from "./RedesignRows";
import { FoldedSection } from "./V2Sections";

const ActivityEmbedded = React.lazy(() =>
  import("./ActivitySettings.jsx").then((m) => ({
    default: function ActivitySection() {
      return <m.ActivitySettings embedded />;
    },
  })),
);
const RegistryEmbedded = React.lazy(() =>
  import("@/pages/settings/UnifiedSettings.jsx").then((m) => ({
    default: function RegistrySection() {
      return <m.default embedded />;
    },
  })),
);

function useIsOwner() {
  const { access } = useSettingsAccess();
  return access?.roleCode === "owner";
}

/** Pending approvals only — no pending, no section (no dead empty card). */
export function PendingApprovalsSection() {
  const t = useT();
  const { lang } = useI18n();
  const isOwner = useIsOwner();
  const [requests, setRequests] = React.useState([]);
  const [error, setError] = React.useState("");

  const load = React.useCallback(() => {
    if (!isOwner) return;
    api("/settings/change-requests")
      .then((reqs) => setRequests(Array.isArray(reqs) ? reqs : []))
      .catch(() => {});
  }, [isOwner]);

  React.useEffect(load, [load]);

  const pending = requests.filter((r) => r.status === "pending_approval");
  if (!isOwner || pending.length === 0) return null;

  const act = (id, verb) => {
    setError("");
    api(`/settings/change-requests/${id}/${verb}`, { method: "POST", body: {} })
      .then(load)
      .catch((e) => {
        setError(e?.message || "");
        load();
      });
  };

  return (
    <DenseGroup
      id="shop-approvals"
      title={t("rd.shop.approvals", "طلبات مستنية اعتمادك")}
      desc={t("rd.shop.approvalsDesc", "تغييرات حساسة لن تُنفَّذ إلا بعد اعتمادك إياها.")}
    >
      <div className="px-4 py-3">
        {error ? <p role="alert" className="mb-2 text-[13px] text-destructive">{error}</p> : null}
        <ChangeRequestList
          changeRequests={pending}
          onApprove={(id) => act(id, "approve")}
          onReject={(id) => act(id, "reject")}
          isAr={lang === "ar"}
        />
      </div>
    </DenseGroup>
  );
}

/** The way back to the post-signup setup checklist (/setup): the
 *  checklist tells owners to return "from shop settings", so shop
 *  settings must actually carry the door (design elevation phase 1). */
export function SetupChecklistLink() {
  const t = useT();
  return (
    <DenseGroup
      id="shop-setup-checklist"
      title={t("rd.shop.setupChecklist")}
      desc={t("rd.shop.setupChecklistDesc")}
    >
      <div className="px-4 py-3">
        <Link to="/setup" className="text-[13px] font-semibold text-primary underline">
          {t("rd.shop.setupChecklist")}
        </Link>
      </div>
    </DenseGroup>
  );
}

/** «السجل» + «متقدم» folds at the bottom of the main settings page. */
export function SettingsHomeFolds() {
  const t = useT();
  const isOwner = useIsOwner();
  if (!isOwner) return null;
  return (
    <>
      <FoldedSection
        id="shop-history"
        lazy
        title={t("rd.shop.history", "السجل")}
        sub={t("rd.shop.historySub", "من غيّر ماذا في الإعدادات ومتى")}
      >
        <React.Suspense fallback={<p className="px-4 py-3 text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>}>
          <ActivityEmbedded />
        </React.Suspense>
      </FoldedSection>
      <FoldedSection
        id="shop-advanced"
        lazy
        title={t("rd.shop.advanced", "متقدم")}
        sub={t("rd.shop.advancedSub", "كل مفاتيح الإعدادات بنطاقها — للمحل أو فرع أو مخزن")}
      >
        <React.Suspense fallback={<p className="px-4 py-3 text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>}>
          <RegistryEmbedded />
        </React.Suspense>
      </FoldedSection>
    </>
  );
}
