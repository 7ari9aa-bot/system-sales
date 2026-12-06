/** Publish bar for the Agent Settings page.
 *
 *  Saved is not live until published: the runtime executes the PUBLISHED
 *  version of an agent, not the live row, so a PATCH alone changes nothing
 *  the agent says or does — and the page used to have no Publish control at
 *  all (publishing lived only in the AI console). This bar sits on the page
 *  itself, next to the sections it publishes.
 *
 *  The button stays disabled while the agent has unsaved edits: publishing
 *  snapshots the last SAVED row, so publishing with drafts open would make
 *  live the version from before the edit — the opposite of what the owner
 *  asked for. Save first, then publish.
 *
 *  Strings use the bilingual L() pattern (OwnerSitesPlatform.jsx) instead
 *  of i18n keys: no new keys may be added to ar.js/en.js in this round, and
 *  the settings-system session owns moving these strings into the dicts.
 */

import React from "react";
import { useI18n } from "@/lib/i18n";

export default function PublishBar({ dirty, publishing, publishedVersion, publishError, onPublish }) {
  const { lang } = useI18n();
  const L = (ar, en) => (lang === "ar" ? ar : en);
  return (
    <div
      data-testid="agent-publish-bar"
      className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-border bg-card px-4 py-3"
    >
      <p className="min-w-0 flex-1 text-[12.5px] leading-6 text-muted-foreground">
        {L(
          "المحفوظ لا يعمل حتى يُنشر — النشر يجعل آخر إعدادات محفوظة هي ما يجيب به الوكيل.",
          "Saved settings do not take effect until published — publishing makes the latest saved settings the ones the agent answers with.",
        )}
      </p>
      <button
        type="button"
        data-testid="agent-publish"
        onClick={onPublish}
        disabled={dirty || publishing}
        className="shrink-0 rounded-lg bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
      >
        {publishing
          ? L("جارٍ النشر…", "Publishing…")
          : L("نشر الإعدادات", "Publish settings")}
      </button>
      {dirty ? (
        <p className="w-full text-[12px] leading-6 text-muted-foreground">
          {L(
            "احفظ التغييرات أولاً — النشر يأخذ آخر نسخة محفوظة.",
            "Save your changes first — publishing takes the last saved version.",
          )}
        </p>
      ) : null}
      {publishedVersion != null ? (
        <p role="status" className="w-full text-[12px] leading-6 text-primary">
          {L(
            `تم النشر — النسخة الحية الآن ${publishedVersion}.`,
            `Published — the live version is now ${publishedVersion}.`,
          )}
        </p>
      ) : null}
      {publishError ? (
        <p role="alert" className="w-full text-[12px] leading-6 text-destructive">
          {publishError}
        </p>
      ) : null}
    </div>
  );
}
