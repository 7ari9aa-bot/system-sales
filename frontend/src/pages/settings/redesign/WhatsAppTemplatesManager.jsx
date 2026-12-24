/**
 * WhatsApp templates: write, save as draft, submit to Meta for review.
 *
 * The lifecycle is the backend's (`/message-templates`): a template is a
 * draft until its owner explicitly submits it, Meta reviews it, and only an
 * approved template can be sent to a customer — from a conversation in the
 * inbox, never from here. Saving a draft sends nothing anywhere, and
 * submitting is its own confirmed step from the list, so nobody can put a
 * template in front of Meta (or a customer) by accident.
 *
 * Drafts do not need WhatsApp connected; submitting, syncing and deleting a
 * Meta template do, and those buttons say so instead of failing after a
 * click. The form is driven by `whatsappTemplateBuilder` — the same schema
 * and limits the server enforces — so a mistake is named under its field
 * before a Meta review is spent on it.
 */
import React from "react";
import { Loader2, Upload } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import {
  BUTTON_TYPES,
  FLOW_ACTIONS,
  HEADER_MEDIA_FORMATS,
  LIMITS,
  OTP_TYPES,
  SHAPES,
  applyShape,
  buildTemplatePayload,
  draftFromTemplate,
  newButton,
  newCard,
  newDraft,
  variablesIn,
  visibleFields,
} from "@/lib/whatsappTemplateBuilder";
import { friendlyChannelError } from "@/pages/settings/channels/channelHelpers";
import { SettingsButton, SettingsNotice, Field } from "@/components/settings/ui";

const K = "rd.channels.whatsapp.templates.";

/** Which actions a template offers, by lifecycle status. Pure, for tests. */
export function templateActions(template, whatsappConnected) {
  const status = String(template?.status || "").toLowerCase();
  const metaArchive = Boolean(template?.meta_managed) && status !== "draft";
  const actions = [];
  if (status === "draft" || status === "rejected") {
    actions.push({ id: "edit", disabled: false });
    actions.push({ id: "submit", disabled: !whatsappConnected });
  }
  if (status === "approved") actions.push({ id: "pause", disabled: false });
  if (status !== "archived" && status) {
    actions.push({ id: "archive", disabled: metaArchive && !whatsappConnected });
  }
  return actions;
}

/** A server refusal in the owner's language; never raw backend English. */
export function friendlyTemplateError(err, t, isAr) {
  const detail = String(err?.message || "");
  if (/already exists/i.test(detail)) return t(`${K}duplicate`);
  if (/not connected/i.test(detail)) return t(`${K}notConnected`);
  return friendlyChannelError(detail, isAr) || t(`${K}actionError`);
}

export default function WhatsAppTemplatesManager({ whatsappConnected = false }) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [templates, setTemplates] = React.useState(null);
  const [loadError, setLoadError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [actionError, setActionError] = React.useState("");
  const [busy, setBusy] = React.useState("");
  const [editing, setEditing] = React.useState(null); // { id: string|null, draft }
  const [fieldErrors, setFieldErrors] = React.useState({});
  const [saving, setSaving] = React.useState(false);

  const load = React.useCallback(async () => {
    try {
      const res = await api("/message-templates?provider=whatsapp");
      setTemplates(res?.items || []);
      setLoadError("");
    } catch (err) {
      setTemplates([]);
      setLoadError(friendlyTemplateError(err, t, isAr) || t(`${K}loadError`));
    }
  }, [t, isAr]);

  React.useEffect(() => {
    void load();
  }, [load]);

  const statusLabel = (status) =>
    t(`${K}status.${String(status || "").toLowerCase()}`, status || "");

  function replaceRow(row) {
    setTemplates((rows) => {
      const list = rows || [];
      return list.some((r) => r.id === row.id)
        ? list.map((r) => (r.id === row.id ? row : r))
        : [row, ...list];
    });
  }

  async function runAction(template, action) {
    if (busy) return;
    if (action === "edit") {
      setEditing({ id: template.id, draft: draftFromTemplate(template) });
      setFieldErrors({});
      setActionError("");
      setNotice("");
      return;
    }
    const confirmKey =
      action === "submit"
        ? "submitConfirm"
        : action === "pause"
          ? "pauseConfirm"
          : template.meta_managed && template.status !== "draft"
            ? "archiveMetaConfirm"
            : "archiveConfirm";
    if (!window.confirm(t(`${K}${confirmKey}`, { name: template.name }))) return;
    setBusy(`${action}:${template.id}`);
    setActionError("");
    setNotice("");
    try {
      const row = await api(`/message-templates/${template.id}/${action}`, { method: "POST" });
      replaceRow(row);
      if (action === "submit") setNotice(t(`${K}submitted`));
    } catch (err) {
      setActionError(friendlyTemplateError(err, t, isAr));
    } finally {
      setBusy("");
    }
  }

  async function syncFromMeta() {
    if (busy || !whatsappConnected) return;
    setBusy("sync");
    setActionError("");
    setNotice("");
    try {
      await api("/message-templates/sync", { method: "POST" });
      await load();
      setNotice(t(`${K}synced`));
    } catch (err) {
      setActionError(friendlyTemplateError(err, t, isAr));
    } finally {
      setBusy("");
    }
  }

  async function saveDraft(event) {
    event.preventDefault();
    if (saving || !editing) return;
    const result = buildTemplatePayload(editing.draft, lang);
    if (!result.ok) {
      setFieldErrors(result.errors);
      return;
    }
    setSaving(true);
    setFieldErrors({});
    setActionError("");
    try {
      const row = editing.id
        ? await api(`/message-templates/${editing.id}`, { method: "PUT", body: result.payload })
        : await api("/message-templates", { method: "POST", body: result.payload });
      replaceRow(row);
      setEditing(null);
      setNotice(t(`${K}savedDraft`));
    } catch (err) {
      setActionError(friendlyTemplateError(err, t, isAr));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div data-testid="rd-wa-templates-manager" className="grid gap-3">
      {!whatsappConnected && <SettingsNotice tone="info">{t(`${K}notConnected`)}</SettingsNotice>}
      <div className="flex flex-wrap items-center gap-2">
        <SettingsButton
          type="button"
          variant="primary"
          size="sm"
          data-testid="rd-wa-template-new"
          onClick={() => {
            setEditing({ id: null, draft: newDraft() });
            setFieldErrors({});
            setNotice("");
            setActionError("");
          }}
        >
          {t(`${K}new`)}
        </SettingsButton>
        <SettingsButton
          type="button"
          variant="secondary"
          size="sm"
          data-testid="rd-wa-template-sync"
          disabled={!whatsappConnected || Boolean(busy)}
          title={!whatsappConnected ? t(`${K}notConnected`) : undefined}
          onClick={() => void syncFromMeta()}
        >
          {busy === "sync" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {t(`${K}sync`)}
        </SettingsButton>
        <SettingsButton
          type="button"
          variant="secondary"
          size="sm"
          data-testid="rd-wa-template-refresh"
          disabled={Boolean(busy)}
          onClick={() => void load()}
        >
          {t(`${K}refresh`)}
        </SettingsButton>
      </div>

      {notice && <SettingsNotice tone="success">{notice}</SettingsNotice>}
      {actionError && <SettingsNotice tone="error">{actionError}</SettingsNotice>}
      {loadError && <SettingsNotice tone="error">{loadError}</SettingsNotice>}

      {editing && (
        <TemplateForm
          draft={editing.draft}
          isNew={!editing.id}
          errors={fieldErrors}
          saving={saving}
          lang={lang}
          t={t}
          onChange={(draft) => setEditing((cur) => ({ ...cur, draft }))}
          onCancel={() => setEditing(null)}
          onSubmit={saveDraft}
        />
      )}

      {templates === null ? (
        <p role="status" className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> {t(`${K}load`)}
        </p>
      ) : templates.length === 0 ? (
        <p className="text-[12.5px] text-muted-foreground">{t(`${K}listEmpty`)}</p>
      ) : (
        <ul className="grid gap-1">
          {templates.map((template) => (
            <li
              key={template.id}
              data-testid={`rd-wa-template-${template.id}`}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border/60 py-2 text-[12.5px] last:border-b-0"
            >
              <span dir="ltr" className="font-medium">{template.name}</span>
              <span className="text-muted-foreground">{statusLabel(template.status)}</span>
              <span dir="ltr" className="text-muted-foreground">{template.language}</span>
              {template.category && (
                <span className="text-muted-foreground">
                  {t(`${K}category.${template.category}`, template.category)}
                </span>
              )}
              {template.body_text && (
                <span dir="auto" className="min-w-0 flex-1 truncate text-muted-foreground">
                  {template.body_text}
                </span>
              )}
              <span className="ms-auto flex flex-wrap gap-1.5">
                {templateActions(template, whatsappConnected).map((action) => (
                  <SettingsButton
                    key={action.id}
                    type="button"
                    variant={action.id === "submit" ? "primary" : "secondary"}
                    size="sm"
                    data-testid={`rd-wa-template-${action.id}-${template.id}`}
                    disabled={action.disabled || Boolean(busy)}
                    title={action.disabled ? t(`${K}notConnected`) : undefined}
                    onClick={() => void runAction(template, action.id)}
                  >
                    {busy === `${action.id}:${template.id}` && (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    )}
                    {t(`${K}${action.id}`)}
                  </SettingsButton>
                ))}
              </span>
              {template.status === "rejected" && template.rejection_reason && (
                <span className="w-full text-[12px] text-[var(--st-danger)]">
                  {t(`${K}rejection`, { reason: template.rejection_reason })}
                </span>
              )}
              {template.status === "paused" && (
                <span className="w-full text-[12px] text-muted-foreground">{t(`${K}pausedNote`)}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="text-[12px] leading-relaxed text-muted-foreground">{t(`${K}note`)}</p>
    </div>
  );
}

function TemplateForm({ draft, isNew, errors, saving, lang, t, onChange, onCancel, onSubmit }) {
  const isAr = lang === "ar";
  const fields = visibleFields(draft);
  const set = (patch) => onChange({ ...draft, ...patch });
  const forcedCategory = ["otp", "carousel", "offer"].includes(draft.shape);
  // AUTHENTICATION exists only as an OTP template at Meta; offering it on a
  // plain shape would build a template Meta refuses at review.
  const categoryOptions = [
    ...new Set([
      ...(draft.shape === "otp" ? ["AUTHENTICATION"] : ["UTILITY", "MARKETING"]),
      draft.category,
    ]),
  ];
  const languages = [...new Set(["ar", "en", draft.language].filter(Boolean))];

  return (
    <form
      data-testid="rd-wa-template-form"
      onSubmit={onSubmit}
      className="grid gap-3 rounded-xl border border-border p-3"
    >
      <h3 className="text-[13px] font-semibold">{t(`${K}${isNew ? "formNew" : "formEdit"}`)}</h3>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t(`${K}shape`)} htmlFor="wa-tpl-shape" error={errors.shape}>
          <select
            id="wa-tpl-shape"
            data-testid="wa-tpl-shape"
            className="w-full"
            value={draft.shape}
            onChange={(e) => onChange(applyShape(draft, e.target.value))}
          >
            {SHAPES.map((shape) => (
              <option key={shape.id} value={shape.id}>{isAr ? shape.ar : shape.en}</option>
            ))}
          </select>
        </Field>
        <Field label={t(`${K}category`)} htmlFor="wa-tpl-category" error={errors.category}>
          <select
            id="wa-tpl-category"
            data-testid="wa-tpl-category"
            className="w-full"
            value={draft.category}
            disabled={forcedCategory}
            onChange={(e) => set({ category: e.target.value })}
          >
            {categoryOptions.map((category) => (
              <option key={category} value={category}>{t(`${K}category.${category}`)}</option>
            ))}
          </select>
        </Field>
        <Field label={t(`${K}name`)} htmlFor="wa-tpl-name" hint={t(`${K}nameHint`)} error={errors.name}>
          <input
            id="wa-tpl-name"
            data-testid="wa-tpl-name"
            dir="ltr"
            className="w-full"
            value={draft.name}
            maxLength={LIMITS.name}
            onChange={(e) => set({ name: e.target.value })}
          />
        </Field>
        <Field label={t(`${K}language`)} htmlFor="wa-tpl-language">
          <select
            id="wa-tpl-language"
            data-testid="wa-tpl-language"
            className="w-full"
            value={draft.language}
            onChange={(e) => set({ language: e.target.value })}
          >
            {languages.map((language) => (
              <option key={language} value={language}>{language}</option>
            ))}
          </select>
        </Field>
      </div>

      {fields.includes("headerText") && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t(`${K}headerText`)} htmlFor="wa-tpl-header" error={errors["header.text"] || errors.header}>
            <input
              id="wa-tpl-header"
              data-testid="wa-tpl-header"
              dir="auto"
              className="w-full"
              value={draft.headerText}
              maxLength={LIMITS.header}
              onChange={(e) => set({ headerText: e.target.value })}
            />
          </Field>
          {variablesIn(draft.headerText).length > 0 && (
            <Field label={t(`${K}headerExample`)} htmlFor="wa-tpl-header-example" error={errors["header.example"]}>
              <input
                id="wa-tpl-header-example"
                dir="auto"
                className="w-full"
                value={draft.headerExample}
                onChange={(e) => set({ headerExample: e.target.value })}
              />
            </Field>
          )}
        </div>
      )}

      {fields.includes("headerMedia") && (
        <MediaFields
          idPrefix="wa-tpl-media"
          media={draft.headerMedia}
          error={errors["header.media"]}
          t={t}
          onChange={(headerMedia) => set({ headerMedia })}
        />
      )}

      {fields.includes("headerLocation") && (
        <p className="text-[12px] text-muted-foreground">{t(`${K}locationNote`)}</p>
      )}

      {fields.includes("body") && (
        <>
          <Field label={t(`${K}body`)} htmlFor="wa-tpl-body" hint={t(`${K}bodyHint`)} error={errors.body}>
            <textarea
              id="wa-tpl-body"
              data-testid="wa-tpl-body"
              dir="auto"
              rows={3}
              className="min-h-16 w-full"
              value={draft.body}
              maxLength={LIMITS.body}
              onChange={(e) => set({ body: e.target.value })}
            />
          </Field>
          <ExamplesFields
            idPrefix="wa-tpl-body-example"
            text={draft.body}
            examples={draft.bodyExamples}
            error={errors["body.examples"]}
            t={t}
            onChange={(bodyExamples) => set({ bodyExamples })}
          />
        </>
      )}

      {fields.includes("offer") && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t(`${K}offerText`)} htmlFor="wa-tpl-offer" error={errors["offer.text"]}>
            <input
              id="wa-tpl-offer"
              dir="auto"
              className="w-full"
              value={draft.offer.text}
              onChange={(e) => set({ offer: { ...draft.offer, text: e.target.value } })}
            />
          </Field>
          <label className="flex items-center gap-2 self-end pb-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.offer.hasExpiration}
              onChange={(e) => set({ offer: { ...draft.offer, hasExpiration: e.target.checked } })}
            />
            {t(`${K}offerExpiration`)}
          </label>
        </div>
      )}

      {fields.includes("otp") && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t(`${K}otpType`)} htmlFor="wa-tpl-otp-type">
            <select
              id="wa-tpl-otp-type"
              className="w-full"
              dir="ltr"
              value={draft.otp.otpType}
              onChange={(e) => set({ otp: { ...draft.otp, otpType: e.target.value } })}
            >
              {OTP_TYPES.map((type) => (
                <option key={type} value={type}>{type}</option>
              ))}
            </select>
          </Field>
          <Field label={t(`${K}otpMinutes`)} htmlFor="wa-tpl-otp-minutes" error={errors["otp.minutes"]}>
            <input
              id="wa-tpl-otp-minutes"
              type="number"
              min={LIMITS.otpMinutesMin}
              max={LIMITS.otpMinutesMax}
              dir="ltr"
              className="w-full"
              value={draft.otp.codeExpirationMinutes}
              onChange={(e) => set({ otp: { ...draft.otp, codeExpirationMinutes: e.target.value } })}
            />
          </Field>
          <label className="flex items-center gap-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.otp.addSecurityRecommendation}
              onChange={(e) =>
                set({ otp: { ...draft.otp, addSecurityRecommendation: e.target.checked } })
              }
            />
            {t(`${K}otpSecurity`)}
          </label>
        </div>
      )}

      {fields.includes("carousel") && (
        <div className="grid gap-3">
          {errors.carousel && (
            <p role="alert" className="text-[12px] text-[var(--st-danger)]">{errors.carousel}</p>
          )}
          {draft.carousel.map((card, index) => (
            <fieldset key={index} className="grid gap-3 rounded-lg border border-border/70 p-3">
              <legend className="px-1 text-[12.5px] font-medium">
                {t(`${K}card`, { n: index + 1 })}
              </legend>
              <MediaFields
                idPrefix={`wa-tpl-card-${index}-media`}
                media={card.headerMedia}
                error={errors[`carousel.card.${index}.headerMedia`]}
                t={t}
                onChange={(headerMedia) =>
                  set({ carousel: draft.carousel.map((c, i) => (i === index ? { ...c, headerMedia } : c)) })
                }
              />
              <Field
                label={t(`${K}cardBody`)}
                htmlFor={`wa-tpl-card-${index}-body`}
                error={errors[`carousel.card.${index}.body`]}
              >
                <textarea
                  id={`wa-tpl-card-${index}-body`}
                  dir="auto"
                  rows={2}
                  className="w-full"
                  value={card.body}
                  onChange={(e) =>
                    set({ carousel: draft.carousel.map((c, i) => (i === index ? { ...c, body: e.target.value } : c)) })
                  }
                />
              </Field>
              <ExamplesFields
                idPrefix={`wa-tpl-card-${index}-example`}
                text={card.body}
                examples={card.bodyExamples}
                error={errors[`carousel.card.${index}.examples`]}
                t={t}
                onChange={(bodyExamples) =>
                  set({ carousel: draft.carousel.map((c, i) => (i === index ? { ...c, bodyExamples } : c)) })
                }
              />
              <ButtonsEditor
                idPrefix={`wa-tpl-card-${index}-button`}
                buttons={card.buttons}
                max={LIMITS.carouselButtons}
                errors={errors}
                errorPrefix={`carousel.card.${index}.buttons`}
                t={t}
                onChange={(buttons) =>
                  set({ carousel: draft.carousel.map((c, i) => (i === index ? { ...c, buttons } : c)) })
                }
              />
              <div>
                <SettingsButton
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={draft.carousel.length <= LIMITS.carouselMin}
                  onClick={() => set({ carousel: draft.carousel.filter((_, i) => i !== index) })}
                >
                  {t(`${K}removeCard`)}
                </SettingsButton>
              </div>
            </fieldset>
          ))}
          <div>
            <SettingsButton
              type="button"
              variant="secondary"
              size="sm"
              data-testid="wa-tpl-add-card"
              disabled={draft.carousel.length >= LIMITS.carouselMax}
              onClick={() => set({ carousel: [...draft.carousel, newCard()] })}
            >
              {t(`${K}addCard`)}
            </SettingsButton>
          </div>
        </div>
      )}

      {fields.includes("footer") && (
        <Field label={t(`${K}footer`)} htmlFor="wa-tpl-footer" error={errors.footer}>
          <input
            id="wa-tpl-footer"
            dir="auto"
            className="w-full"
            value={draft.footer}
            maxLength={LIMITS.footer}
            onChange={(e) => set({ footer: e.target.value })}
          />
        </Field>
      )}

      {fields.includes("buttons") && (
        <ButtonsEditor
          idPrefix="wa-tpl-button"
          buttons={draft.buttons}
          max={LIMITS.buttons}
          errors={errors}
          errorPrefix="buttons"
          t={t}
          onChange={(buttons) => set({ buttons })}
        />
      )}

      <p className="text-[12px] leading-relaxed text-muted-foreground">{t(`${K}draftNote`)}</p>
      <div className="flex flex-wrap gap-2">
        <SettingsButton type="submit" variant="primary" size="sm" data-testid="wa-tpl-save" disabled={saving}>
          {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          {saving ? t(`${K}saving`) : t(`${K}saveDraft`)}
        </SettingsButton>
        <SettingsButton type="button" variant="secondary" size="sm" disabled={saving} onClick={onCancel}>
          {t(`${K}cancel`)}
        </SettingsButton>
      </div>
    </form>
  );
}

function MediaFields({ idPrefix, media, error, t, onChange }) {
  const [uploading, setUploading] = React.useState(false);
  const [uploadError, setUploadError] = React.useState("");
  const [picked, setPicked] = React.useState(null);
  async function pick(file) {
    if (!file || uploading) return;
    setPicked({ name: file.name, preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : "" });
    setUploading(true);
    setUploadError("");
    try {
      // The server uploads to Meta's Resumable Upload API and returns the
      // asset handle template review wants; the merchant never pastes one.
      const res = await api("/message-templates/header-media", {
        method: "POST",
        body: file,
        rawBody: true,
        contentType: file.type || "application/octet-stream",
        headers: { "X-Filename": encodeURIComponent(file.name || "file") },
      });
      onChange({ ...media, format: res.format || media.format, handle: res.handle || "" });
    } catch (err) {
      setUploadError(err?.message || t(`${K}mediaUploadError`));
    } finally {
      setUploading(false);
    }
  }
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label={t(`${K}mediaFormat`)} htmlFor={`${idPrefix}-format`}>
        <select
          id={`${idPrefix}-format`}
          className="w-full"
          dir="ltr"
          value={media.format}
          onChange={(e) => onChange({ ...media, format: e.target.value })}
        >
          {HEADER_MEDIA_FORMATS.map((format) => (
            <option key={format} value={format}>{format}</option>
          ))}
        </select>
      </Field>
      <Field
        label={t(`${K}mediaUpload`)}
        htmlFor={`${idPrefix}-file`}
        hint={uploading ? t(`${K}mediaUploading`) : t(`${K}mediaUploadHint`)}
        error={uploadError || error}
      >
        {/* WhatsApp Manager's own shape: an upload button, then the picked
            file with its preview — never the browser's native file box. */}
        <div className="flex items-center gap-3">
          {picked?.preview && (
            <img src={picked.preview} alt="" className="h-14 w-14 shrink-0 rounded-[6px] object-cover" />
          )}
          <label
            htmlFor={`${idPrefix}-file`}
            className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-full border border-[var(--st-border)] px-4 text-[13px] font-medium hover:bg-black/5"
          >
            {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
            {uploading ? t(`${K}mediaUploading`) : t(`${K}mediaUpload`)}
          </label>
          {picked?.name && (
            <span dir="auto" className="min-w-0 truncate text-[12.5px] text-muted-foreground">{picked.name}</span>
          )}
          <input
            id={`${idPrefix}-file`}
            type="file"
            accept="image/jpeg,image/png,video/mp4,application/pdf"
            className="sr-only"
            disabled={uploading}
            onChange={(e) => void pick(e.target.files?.[0])}
          />
        </div>
      </Field>
      <Field label={t(`${K}mediaHandle`)} htmlFor={`${idPrefix}-handle`} hint={t(`${K}mediaHandleHint`)}>
        <input
          id={`${idPrefix}-handle`}
          dir="ltr"
          className="w-full"
          value={media.handle}
          onChange={(e) => onChange({ ...media, handle: e.target.value })}
        />
      </Field>
    </div>
  );
}

function ExamplesFields({ idPrefix, text, examples, error, t, onChange }) {
  const vars = variablesIn(text);
  if (!vars.length) return null;
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {vars.map((n, index) => (
        <Field
          key={n}
          label={t(`${K}exampleFor`, { n })}
          htmlFor={`${idPrefix}-${n}`}
          error={index === 0 ? error : undefined}
        >
          <input
            id={`${idPrefix}-${n}`}
            dir="auto"
            className="w-full"
            value={examples[index] || ""}
            onChange={(e) => {
              const next = [...examples];
              next[index] = e.target.value;
              onChange(next);
            }}
          />
        </Field>
      ))}
    </div>
  );
}

function ButtonsEditor({ idPrefix, buttons, max, errors, errorPrefix, t, onChange }) {
  const patch = (index, next) => onChange(buttons.map((b, i) => (i === index ? next : b)));
  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] font-medium">{t(`${K}buttons`)}</span>
        <SettingsButton
          type="button"
          variant="secondary"
          size="sm"
          data-testid={`${idPrefix}-add`}
          disabled={buttons.length >= max}
          onClick={() => onChange([...buttons, newButton()])}
        >
          {t(`${K}addButton`)}
        </SettingsButton>
      </div>
      {errors[errorPrefix] && (
        <p role="alert" className="text-[12px] text-[var(--st-danger)]">{errors[errorPrefix]}</p>
      )}
      {buttons.map((button, index) => {
        const key = `${errorPrefix}.${index}`;
        const field = (labelKey, name, props = {}) => (
          <Field
            label={t(`${K}${labelKey}`)}
            htmlFor={`${idPrefix}-${index}-${name}`}
            error={errors[`${key}.${name}`]}
          >
            <input
              id={`${idPrefix}-${index}-${name}`}
              dir="auto"
              className="w-full"
              value={button[name] || ""}
              onChange={(e) => patch(index, { ...button, [name]: e.target.value })}
              {...props}
            />
          </Field>
        );
        return (
          <fieldset key={index} className="grid gap-3 rounded-lg border border-border/70 p-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t(`${K}buttons`)} htmlFor={`${idPrefix}-${index}-type`} error={errors[key]}>
                <select
                  id={`${idPrefix}-${index}-type`}
                  className="w-full"
                  value={button.type}
                  onChange={(e) => patch(index, { ...newButton(e.target.value), text: button.text || "" })}
                >
                  {BUTTON_TYPES.map((type) => (
                    <option key={type} value={type}>{t(`${K}buttonType.${type}`)}</option>
                  ))}
                </select>
              </Field>
              {button.type !== "COPY_CODE" &&
                field("buttonText", "text", { maxLength: LIMITS.buttonText })}
              {button.type === "URL" && field("buttonUrl", "url", { dir: "ltr" })}
              {button.type === "URL" && variablesIn(button.url).length > 0 &&
                field("buttonUrlExample", "example")}
              {button.type === "PHONE_NUMBER" && field("buttonPhone", "phone_number", { dir: "ltr" })}
              {button.type === "COPY_CODE" &&
                field("buttonCopyExample", "example", { maxLength: LIMITS.copyCodeExample })}
              {button.type === "FLOW" && field("flowId", "flow_id", { dir: "ltr" })}
              {button.type === "FLOW" && field("flowName", "flow_name", { dir: "ltr" })}
              {button.type === "FLOW" && field("flowJson", "flow_json", { dir: "ltr" })}
              {button.type === "FLOW" && (
                <Field label={t(`${K}flowAction`)} htmlFor={`${idPrefix}-${index}-flow-action`}>
                  <select
                    id={`${idPrefix}-${index}-flow-action`}
                    className="w-full"
                    dir="ltr"
                    value={button.flow_action || "navigate"}
                    onChange={(e) => patch(index, { ...button, flow_action: e.target.value })}
                  >
                    {FLOW_ACTIONS.map((action) => (
                      <option key={action} value={action}>{action}</option>
                    ))}
                  </select>
                </Field>
              )}
              {button.type === "FLOW" && button.flow_action !== "data_exchange" &&
                field("flowScreen", "navigate_screen", { dir: "ltr" })}
            </div>
            {errors[`${key}.flow`] && (
              <p role="alert" className="text-[12px] text-[var(--st-danger)]">{errors[`${key}.flow`]}</p>
            )}
            {errors[`${key}.screen`] && (
              <p role="alert" className="text-[12px] text-[var(--st-danger)]">{errors[`${key}.screen`]}</p>
            )}
            <div>
              <SettingsButton
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => onChange(buttons.filter((_, i) => i !== index))}
              >
                {t(`${K}remove`)}
              </SettingsButton>
            </div>
          </fieldset>
        );
      })}
    </div>
  );
}
