/**
 * Shop owner-only function pages (HAMED, 2026-12-16): approvals, activity
 * history, and the full registry editor are each an INDEPENDENT page —
 * /settings/approvals, /settings/activity,
 * /settings/registry. They used to be folded sections crowded at the
 * bottom of the shop page; now the shop page holds one function only and
 * these pages are reached from its plain function nav.
 *
 * All three stay owner-only, exactly as their old routes were guarded
 * (the route guard enforces it too — SettingsRedesignLayout). The heavy
 * editors lazy-load only when their own page opens.
 */
import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import ChangeRequestList from "@/components/settings/ChangeRequestList";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { DenseGroup } from "./RedesignRows";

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
  // Unknown access (the /roles/me read failed) is not a refusal — the
  // layout guard already let the page through and the server's 403s
  // decide. Returning false here left the owner a blank page.
  return !access || access.roleCode === "owner";
}

/** Pending change-request approvals — its own page, with an honest empty state. */
export function ShopApprovalsPage() {
  const t = useT();
  const { lang } = useI18n();
  const isOwner = useIsOwner();
  const [requests, setRequests] = React.useState(null);
  const [error, setError] = React.useState("");

  const load = React.useCallback(() => {
    if (!isOwner) return;
    api("/settings/change-requests")
      .then((reqs) => setRequests(Array.isArray(reqs) ? reqs : []))
      .catch(() => {
        // A failed load is not an empty queue: say so instead of
        // showing "no requests waiting" over a broken read.
        setRequests([]);
        setError(t("rd.shop.approvalsLoadError", "تعذّر تحميل طلبات الاعتماد — حدّث الصفحة وحاول مرة أخرى."));
      });
  }, [isOwner, t]);

  React.useEffect(load, [load]);

  if (!isOwner) return null;
  const pending = (requests || []).filter((r) => r.status === "pending_approval");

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
      title={t("rd.shop.approvals", "طلبات الاعتماد")}
      desc={t("rd.shop.approvalsDesc", "تغييرات حساسة لن تُنفَّذ إلا بعد اعتمادك إياها.")}
    >
      <div className="px-4 py-3">
        {error ? <p role="alert" className="mb-2 text-[13px] text-destructive">{error}</p> : null}
        {requests === null ? (
          <p role="status" className="text-[13px] text-muted-foreground">{t("settings.data.loading", "جارٍ التحميل…")}</p>
        ) : pending.length === 0 ? (
          <p className="min-w-0 break-words text-[13px] leading-relaxed text-muted-foreground" data-testid="shop-approvals-empty">
            {t("rd.shop.approvalsEmpty", "لا توجد طلبات بانتظار الاعتماد الآن. عندما يطلب أحد أعضاء الفريق تغييرًا حساسًا، سيظهر هنا لتعتمده أو ترفضه.")}
          </p>
        ) : (
          <ChangeRequestList
            changeRequests={pending}
            onApprove={(id) => act(id, "approve")}
            onReject={(id) => act(id, "reject")}
            isAr={lang === "ar"}
          />
        )}
      </div>
    </DenseGroup>
  );
}

/** The way back to the post-signup setup checklist (/setup): the
 *  checklist tells owners to return "from shop settings", so shop
 *  settings must actually carry the door. One quiet link row on the
 *  general page — not a card of its own. */
export function SetupChecklistLink() {
  const t = useT();
  return (
    <p className="px-1 text-[13px] leading-relaxed text-muted-foreground">
      {t("rd.shop.setupChecklistDesc")}{" "}
      <Link to="/setup" className="rounded font-semibold text-primary underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--st-focus)]">
        {t("rd.shop.setupChecklist")}
      </Link>
    </p>
  );
}

/** Settings-change history — its own page. */
export function ShopHistoryPage() {
  const t = useT();
  const isOwner = useIsOwner();
  if (!isOwner) return null;
  return (
    <DenseGroup
      id="shop-history"
      title={t("rd.shop.history", "سجل النشاط")}
      desc={t("rd.shop.historySub", "من غيّر ماذا في الإعدادات، ومتى.")}
    >
      <React.Suspense fallback={<p role="status" className="px-4 py-3 text-[13px] text-muted-foreground">{t("settings.data.loading", "جارٍ التحميل…")}</p>}>
        <ActivityEmbedded />
      </React.Suspense>
    </DenseGroup>
  );
}

/** The full registry editor — its own page, never a fold on the shop page. */
export function ShopAdvancedPage() {
  const t = useT();
  const isOwner = useIsOwner();
  if (!isOwner) return null;
  return (
    <DenseGroup
      id="shop-advanced"
      title={t("rd.shop.advanced", "جميع مفاتيح الإعدادات")}
      desc={t("rd.shop.advancedSub", "كل مفاتيح الإعدادات بنطاقها: للمحل أو لفرع أو لمخزن.")}
    >
      <React.Suspense fallback={<p role="status" className="px-4 py-3 text-[13px] text-muted-foreground">{t("settings.data.loading", "جارٍ التحميل…")}</p>}>
        <RegistryEmbedded />
      </React.Suspense>
    </DenseGroup>
  );
}
