/**
 * Shop related-pages links (P3, 2026-12-16): the shop page keeps only
 * shop data, branches and hours. Approvals, the activity log and the
 * full registry editor are their own pages now (/settings/approvals,
 * /settings/activity, /settings/registry, owner-only as before); the
 * shop page carries one quiet link group to them plus the setup
 * checklist door, instead of stacking those functions inside it.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useI18n, useT } from "@/lib/i18n";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { DenseGroup } from "./RedesignRows";

function RelatedLink({ to, title, desc }) {
  const { lang } = useI18n();
  return (
    <Link to={to} className="rs-dense-row">
      <span className="min-w-0">
        <span className="block text-[14px] font-medium leading-5">{title}</span>
        {desc ? (
          <span className="mt-0.5 block text-[12.5px] text-muted-foreground">{desc}</span>
        ) : null}
      </span>
      <span aria-hidden="true" className="shrink-0 text-[16px] text-muted-foreground">
        {lang === "ar" ? "\u2039" : "\u203a"}
      </span>
    </Link>
  );
}

export function ShopRelatedLinks() {
  const t = useT();
  const { access } = useSettingsAccess();
  const isOwner = access?.roleCode === "owner";
  return (
    <DenseGroup id="shop-related" title={t("rd.shop.moreTitle")} desc={t("rd.shop.moreDesc")}>
      {isOwner ? (
        <>
          <RelatedLink to="/settings/approvals" title={t("rd.shop.approvals")} desc={t("rd.shop.approvalsDesc")} />
          <RelatedLink to="/settings/activity" title={t("rd.shop.history")} desc={t("rd.shop.historySub")} />
          <RelatedLink to="/settings/registry" title={t("rd.shop.advanced")} desc={t("rd.shop.advancedSub")} />
        </>
      ) : null}
      <RelatedLink to="/setup" title={t("rd.shop.setupChecklist")} desc={t("rd.shop.setupChecklistDesc")} />
    </DenseGroup>
  );
}
