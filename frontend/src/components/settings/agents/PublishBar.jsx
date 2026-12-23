/** Publish bar for the Agent Settings page.
 *
 *  Saved is not live until published: the runtime executes the PUBLISHED
 *  version of an agent, not the live row, so a PATCH alone changes nothing
 *  the agent says or does — and the page used to have no Publish control at
 *  all (publishing lived only in the AI console). This bar sits on the page
 *  itself, next to the sections it publishes.
 *
 *  Saved≠live is unmistakable (Synthflow's version-tag pattern: the tag reads
 *  "Draft · N changes", and a changes list names what the draft changes
 *  compared with the published version; Loop & Roll's button reads
 *  "Publish changes (N)"):
 *    - never published: the agent answers with the saved settings as they
 *      are, and the first publish freezes them as version 1;
 *    - draft: the saved row moved ahead of the live version — the bar names
 *      the sections that changed and the version still answering;
 *    - live: the saved row matches the published snapshot, with its version
 *      number and publish time.
 *  The button stays disabled while the agent has unsaved edits: publishing
 *  snapshots the last SAVED row, so publishing with drafts open would make
 *  live the version from before the edit — the opposite of what the owner
 *  asked for. Save first, then publish. When the row already matches the
 *  live version the button stays enabled — publishing is idempotent and
 *  returns the existing snapshot.
 *
 *  The version the bar shows comes from GET /ai/agents/{id}/versions (the
 *  newest published snapshot); `published` is null after a successful load
 *  that returned nothing, and `versionsLoaded` is false while it has not
 *  loaded (or the load failed) — the bar must never present "not loaded" as
 *  "never published".
 */

import React from "react";
import { useI18n, useT } from "@/lib/i18n";

function formatPublishedAt(iso, lang) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  try {
    return date.toLocaleString(lang === "ar" ? "ar-EG" : "en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return date.toISOString();
  }
}

export default function PublishBar({
  dirty,
  publishing,
  published,
  publishedChanges = [],
  publishError,
  versionsError = "",
  versionsLoaded = false,
  onPublish,
}) {
  const { lang } = useI18n();
  const t = useT();
  const L = (ar, en) => (lang === "ar" ? ar : en);
  const changes = Array.isArray(publishedChanges) ? publishedChanges : [];
  const isLive = versionsLoaded && published != null && changes.length === 0;
  const isDraft = versionsLoaded && published != null && changes.length > 0;
  const isNever = versionsLoaded && published == null;
  const publishedAt = published ? formatPublishedAt(published.published_at, lang) : "";

  const statusTone = isLive
    ? "bg-success/15 text-success"
    : isDraft || isNever
      ? "bg-warning/15 text-warning"
      : "bg-surface text-muted-foreground";
  const statusLabel = isLive
    ? t("agentSettings.publish.live", "حية")
    : isDraft
      ? t("agentSettings.publish.draft", "مسودة")
      : isNever
        ? t("agentSettings.publish.never", "لم تُنشر بعد")
        : t("agentSettings.publish.loading", "جارٍ التحميل…");
  const statusText = isLive
    ? t("agentSettings.publish.liveText", "النسخة الحية {version} — نُشرت {date}. الوكيل يجيب بهذه الإعدادات.")
        .replace("{version}", String(published.version))
        .replace("{date}", publishedAt)
    : isDraft
      ? t("agentSettings.publish.draftText", "تغييرات محفوظة لم تُنشر بعد — الوكيل ما زال يجيب بالنسخة {version} (نُشرت {date}).")
          .replace("{version}", String(published.version))
          .replace("{date}", publishedAt)
      : isNever
        ? t("agentSettings.publish.neverText", "الوكيل يجيب بالإعدادات المحفوظة كما هي؛ أول نشر يثبّتها كنسخة 1.")
        : t("agentSettings.publish.loadingText", "جارٍ معرفة النسخة الحية…");
  const buttonLabel = publishing
    ? t("agentSettings.publish.publishing", "جارٍ النشر…")
    : isDraft
      ? t("agentSettings.publish.publishChanges", "نشر {count} تغييرات").replace("{count}", String(changes.length))
      : t("agentSettings.publish.publish", "نشر الإعدادات");

  return (
    <div
      data-testid="agent-publish-bar"
      className="rs-publish-bar rs-section-card space-y-2 px-4 py-3"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-medium ${statusTone}`}>
          <span aria-hidden="true" className="inline-block h-2 w-2 rounded-full bg-current" />
          {statusLabel}
          {published != null ? (
            <span data-testid="agent-publish-live-version" className="tabular-nums">
              {L(`النسخة ${published.version}`, `v${published.version}`)}
            </span>
          ) : null}
        </span>
        {/* Full row on a phone: squeezed between badge and button it wrapped word-by-word. */}
        <p className="min-w-0 w-full text-[12.5px] leading-6 text-muted-foreground sm:w-auto sm:flex-1">{statusText}</p>
        <button
          type="button"
          data-testid="agent-publish"
          onClick={onPublish}
          disabled={dirty || publishing}
          className="rs-btn rs-btn-primary shrink-0 disabled:opacity-50"
        >
          {buttonLabel}
        </button>
      </div>
      {isDraft ? (
        <p className="flex flex-wrap items-center gap-1.5 text-[12px] leading-6 text-muted-foreground">
          <span>{t("agentSettings.publish.changedSince", "تغيّر منذ آخر نشر:")}</span>
          {changes.map((section) => (
            <span
              key={section}
              data-testid={`agent-publish-change-${section}`}
              className="rounded-md border border-border bg-surface px-2 py-0.5 text-[12px] font-medium text-foreground"
            >
              {t(`agentSettings.sections.${section}`, section)}
            </span>
          ))}
        </p>
      ) : null}
      {dirty ? (
        <p className="text-[12px] leading-6 text-muted-foreground">
          {L(
            "احفظ التغييرات أولاً — النشر يأخذ آخر نسخة محفوظة.",
            "Save your changes first — publishing takes the last saved version.",
          )}
        </p>
      ) : null}
      {versionsError ? (
        <p role="alert" className="text-[12px] leading-6 text-warning">
          {versionsError}
        </p>
      ) : null}
      {publishError ? (
        <p role="alert" className="text-[12px] leading-6 text-destructive">
          {publishError}
        </p>
      ) : null}
    </div>
  );
}
