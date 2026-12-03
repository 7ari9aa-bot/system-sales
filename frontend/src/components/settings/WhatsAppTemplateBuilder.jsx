/** Building a WhatsApp template on the screen, from the schema in `lib/whatsappTemplateBuilder`.
 *
 * The screen renders the fields the chosen shape owns and nothing else: picking "card carousel"
 * cannot leave a footer behind, picking "OTP" cannot leave a body behind. Every limit is the one
 * the server enforces, so a mistake is named under its field while typing instead of coming back
 * from Meta as a generic rejection after a review was already spent.
 *
 * Saving is two steps, on purpose, because Meta's own lifecycle has two: «حفظ كمسودة» creates the
 * draft, and «حفظ وإرسال» also submits it for review on the WhatsApp business account. A draft is
 * never sendable to a customer.
 */
import React, { useMemo, useState } from "react";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { SettingCard } from "@/components/settings/SettingsShell";
import {
  BUTTON_TYPES,
  CATEGORIES,
  FLOW_ACTIONS,
  HEADER_MEDIA_FORMATS,
  LIMITS,
  OTP_TYPES,
  SHAPES,
  applyShape,
  buildTemplatePayload,
  message,
  newButton,
  newCard,
  newDraft,
  variablesIn,
} from "@/lib/whatsappTemplateBuilder";

const TEXT = {
  title: ["بناء قالب واتساب", "Build a WhatsApp template"],
  desc: [
    "يُراجع القالب في ميتا قبل إرساله. المسودة لا تُرسل إلى العميل.",
    "Meta reviews a template before it can be sent. A draft never reaches a customer.",
  ],
  shape: ["الشكل", "Shape"],
  name: ["الاسم", "Name"],
  nameHint: [
    "حروف إنجليزية صغيرة وأرقام وشرطة سفلية، مثل order_confirmation",
    "Lowercase letters, digits and underscores, like order_confirmation",
  ],
  category: ["التصنيف", "Category"],
  language: ["اللغة", "Language"],
  headerText: ["عنوان نصّي", "Text header"],
  headerExample: ["مثال قيمة العنوان", "Header example value"],
  headerFormat: ["نوع الملف", "Media type"],
  headerHandle: ["مقبض الملف المرفوع", "Uploaded asset handle"],
  handleHint: [
    "تأخذ ميتا مقبض الملف بعد الرفع، لا الرابط",
    "Meta takes the uploaded asset's handle, not a link",
  ],
  body: ["نص الرسالة", "Message body"],
  bodyHint: ["المتغيّرات {{1}} {{2}} بالترتيب، لا في أول النص ولا في آخره", "Variables {{1}} {{2}} in order, never at either edge"],
  examples: ["أمثلة المتغيّرات", "Variable examples"],
  footer: ["التذييل", "Footer"],
  offerText: ["نص العرض", "Offer text"],
  offerExpiration: ["العرض له تاريخ انتهاء", "The offer has an expiration"],
  otpType: ["نوع رمز التحقق", "OTP type"],
  otpSecurity: ["إضافة توصية أمان", "Add a security recommendation"],
  otpMinutes: ["صلاحية الرمز (دقائق، اختياري)", "Code expiry (minutes, optional)"],
  callPermission: ["اطلب إذن المكالمة", "Ask permission to call"],
  cards: ["الكروت", "Cards"],
  addCard: ["كارت", "Add card"],
  removeCard: ["امسح الكارت", "Remove card"],
  cardBody: ["نص الكارت (اختياري، لكن يا كلهم يا ولا واحد)", "Card body (optional, but all cards or none)"],
  buttons: ["الأزرار", "Buttons"],
  addButton: ["زر", "Add button"],
  removeButton: ["امسح الزر", "Remove button"],
  buttonText: ["نص الزر", "Button label"],
  buttonUrl: ["الرابط", "Link"],
  buttonExample: ["المثال", "Example"],
  buttonPhone: ["الرقم", "Number"],
  buttonCode: ["الكود المنسوخ", "Copied code"],
  flowId: ["flow_id", "flow_id"],
  flowName: ["flow_name", "flow_name"],
  flowJson: ["flow_json", "flow_json"],
  flowAction: ["طريقة الفتح", "Action"],
  flowScreen: ["الشاشة", "Screen"],
  preview: ["الذي سيُرسل إلى ميتا", "What Meta will receive"],
  saveDraft: ["حفظ كمسودة", "Save draft"],
  saveSubmit: ["حفظ وإرسال للمراجعة", "Save and submit for review"],
  saved: ["تم الحفظ. القالب في انتظار مراجعة ميتا.", "Saved. The template is waiting for Meta's review."],
  savedDraft: ["تم الحفظ كمسودة. لن يُرسل إلا عند إرساله للمراجعة.", "Saved as a draft. Nothing is sent until you submit it."],
  fixFirst: ["توجد حقول تحتاج إلى تصحيح", "Some fields need fixing"],
  noField: ["لا شيء", "None"],
};

const label = (pair, lang) => (lang === "ar" ? pair[0] : pair[1]);

const input =
  "w-full rounded-lg border border-border bg-background px-2.5 py-1.5 text-[13px] outline-none focus:border-primary";
const small = "text-[11.5px] text-muted-foreground";
const err = "mt-0.5 text-[11.5px] text-destructive";

function Field({ title, hint, error, children }) {
  return (
    <label className="block">
      <span className="text-[12.5px] font-medium">{title}</span>
      {children}
      {hint && !error && <span className={`block ${small}`}>{hint}</span>}
      {error && <span className={err}>{error}</span>}
    </label>
  );
}

/** One set of buttons: the template's own, or a carousel card's. */
function ButtonsEditor({ buttons, onChange, errors, prefix, lang, max }) {
  const set = (index, patch) =>
    onChange(buttons.map((b, i) => (i === index ? { ...b, ...patch } : b)));
  const replace = (index, type) =>
    onChange(buttons.map((b, i) => (i === index ? newButton(type) : b)));
  const e = (key) => errors?.[`${prefix}.${key}`];

  return (
    <div className="space-y-2">
      {buttons.map((button, index) => {
        return (
          <div key={index} className="rounded-lg border border-border p-2 space-y-1.5">
            <div className="flex items-center gap-2">
              <select
                aria-label={label(TEXT.buttons, lang)}
                className={`${input} max-w-[190px]`}
                value={button.type}
                onChange={(ev) => replace(index, ev.target.value)}
              >
                {BUTTON_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
              <button
                type="button"
                aria-label={label(TEXT.removeButton, lang)}
                className="text-muted-foreground hover:text-destructive"
                onClick={() => onChange(buttons.filter((_, i) => i !== index))}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>

            {button.type !== "COPY_CODE" && (
              <Field title={label(TEXT.buttonText, lang)} error={e(`${index}.text`)}>
                <input
                  className={input}
                  aria-label={label(TEXT.buttonText, lang)}
                  maxLength={LIMITS.buttonText + 1}
                  value={button.text}
                  onChange={(ev) => set(index, { text: ev.target.value })}
                />
              </Field>
            )}

            {button.type === "URL" && (
              <>
                <Field title={label(TEXT.buttonUrl, lang)} error={e(`${index}.url`)}>
                  <input
                    className={input}
                    aria-label={label(TEXT.buttonUrl, lang)}
                    value={button.url}
                    onChange={(ev) => set(index, { url: ev.target.value })}
                  />
                </Field>
                {variablesIn(button.url).length > 0 && (
                  <Field title={label(TEXT.buttonExample, lang)} error={e(`${index}.example`)}>
                    <input
                      className={input}
                      aria-label={label(TEXT.buttonExample, lang)}
                      value={button.example}
                      onChange={(ev) => set(index, { example: ev.target.value })}
                    />
                  </Field>
                )}
              </>
            )}

            {button.type === "PHONE_NUMBER" && (
              <Field title={label(TEXT.buttonPhone, lang)} error={e(`${index}.phone_number`)}>
                <input
                  className={input}
                  aria-label={label(TEXT.buttonPhone, lang)}
                  value={button.phone_number}
                  onChange={(ev) => set(index, { phone_number: ev.target.value })}
                />
              </Field>
            )}

            {button.type === "COPY_CODE" && (
              <Field title={label(TEXT.buttonCode, lang)} error={e(`${index}.example`)}>
                <input
                  className={input}
                  aria-label={label(TEXT.buttonCode, lang)}
                  maxLength={LIMITS.copyCodeExample}
                  value={button.example}
                  onChange={(ev) => set(index, { example: ev.target.value })}
                />
              </Field>
            )}

            {button.type === "FLOW" && (
              <div className="grid gap-1.5 sm:grid-cols-2">
                <Field title={label(TEXT.flowId, lang)}>
                  <input
                    className={input}
                    aria-label={label(TEXT.flowId, lang)}
                    value={button.flow_id}
                    onChange={(ev) => set(index, { flow_id: ev.target.value })}
                  />
                </Field>
                <Field title={label(TEXT.flowName, lang)}>
                  <input
                    className={input}
                    aria-label={label(TEXT.flowName, lang)}
                    value={button.flow_name}
                    onChange={(ev) => set(index, { flow_name: ev.target.value })}
                  />
                </Field>
                <Field title={label(TEXT.flowJson, lang)} error={e(`${index}.flow`)}>
                  <textarea
                    className={`${input} h-16 font-mono`}
                    aria-label={label(TEXT.flowJson, lang)}
                    value={button.flow_json}
                    onChange={(ev) => set(index, { flow_json: ev.target.value })}
                  />
                </Field>
                <Field title={label(TEXT.flowAction, lang)}>
                  <select
                    className={input}
                    aria-label={label(TEXT.flowAction, lang)}
                    value={button.flow_action}
                    onChange={(ev) => set(index, { flow_action: ev.target.value })}
                  >
                    {FLOW_ACTIONS.map((action) => (
                      <option key={action} value={action}>
                        {action}
                      </option>
                    ))}
                  </select>
                </Field>
                {button.flow_action !== "data_exchange" && (
                  <Field title={label(TEXT.flowScreen, lang)} error={e(`${index}.screen`)}>
                    <input
                      className={input}
                      aria-label={label(TEXT.flowScreen, lang)}
                      value={button.navigate_screen}
                      onChange={(ev) => set(index, { navigate_screen: ev.target.value })}
                    />
                  </Field>
                )}
              </div>
            )}

            {button.type === "FLOW" && e(`${index}.flow`) && (
              <p className={err}>{e(`${index}.flow`)}</p>
            )}
          </div>
        );
      })}
      {buttons.length < max && (
        <button
          type="button"
          className="flex items-center gap-1 text-[12px] text-primary"
          onClick={() => onChange([...buttons, newButton()])}
        >
          <Plus className="h-3.5 w-3.5" /> {label(TEXT.addButton, lang)}
        </button>
      )}
    </div>
  );
}

export default function WhatsAppTemplateBuilder({ onCreate, onSubmit, lang: langProp, initialDraft }) {
  const { lang: ctxLang } = useI18n();
  const lang = langProp || ctxLang || "ar";
  // The screen creates templates, so it starts from an empty plain draft; `initialDraft` only
  // decides where it starts (a shape other than plain, a half-filled draft), never what saving does.
  const [draft, setDraft] = useState(() => initialDraft || newDraft());
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");

  const shape = draft.shape;
  const owns = useMemo(() => new Set(SHAPES.find((s) => s.id === shape)?.owns || []), [shape]);
  const patch = (p) => {
    setNotice("");
    setFailure("");
    setDraft((d) => ({ ...d, ...p }));
  };
  const pickShape = (id) => {
    setErrors({});
    setNotice("");
    setFailure("");
    setDraft((d) => applyShape(d, id));
  };

  const bodyVars = variablesIn(draft.body).length;
  const headerVars = variablesIn(draft.headerText).length;
  const preview = useMemo(() => buildTemplatePayload(draft, lang), [draft, lang]);

  const save = async (submit) => {
    const result = buildTemplatePayload(draft, lang);
    if (!result.ok) {
      setErrors(result.errors);
      setFailure(label(TEXT.fixFirst, lang));
      return;
    }
    setErrors({});
    setFailure("");
    setBusy(submit ? "submit" : "draft");
    try {
      const created = await onCreate(result.payload);
      // Only claim "sent for review" when the submit actually happened: a draft Meta has
      // never seen must not be described as one under review.
      const submitted = Boolean(submit && created?.id && onSubmit);
      if (submitted) await onSubmit(created.id);
      setNotice(label(submitted ? TEXT.saved : TEXT.savedDraft, lang));
      setDraft(newDraft());
    } catch (e) {
      setFailure(e?.message || message("saveFailed", lang));
    } finally {
      setBusy("");
    }
  };

  const setExamples = (list) => patch({ bodyExamples: list });
  const setCard = (index, p) =>
    patch({ carousel: draft.carousel.map((c, i) => (i === index ? { ...c, ...p } : c)) });

  return (
    <SettingCard title={label(TEXT.title, lang)} desc={label(TEXT.desc, lang)}>
      <div className="space-y-3 py-2" data-testid="whatsapp-template-builder">
        <div>
          <span className="text-[12.5px] font-medium">{label(TEXT.shape, lang)}</span>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {SHAPES.map((s) => (
              <button
                key={s.id}
                type="button"
                aria-pressed={shape === s.id}
                className={`rounded-full border px-2.5 py-1 text-[12px] ${
                  shape === s.id
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-border text-muted-foreground"
                }`}
                onClick={() => pickShape(s.id)}
              >
                {lang === "ar" ? s.ar : s.en}
              </button>
            ))}
          </div>
        </div>

        <div className="grid gap-2 sm:grid-cols-2">
          <Field
            title={label(TEXT.name, lang)}
            hint={label(TEXT.nameHint, lang)}
            error={errors.name}
          >
            <input
              className={input}
              aria-label={label(TEXT.name, lang)}
              value={draft.name}
              onChange={(e) => patch({ name: e.target.value })}
            />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field title={label(TEXT.category, lang)} error={errors.category}>
              <select
                className={input}
                aria-label={label(TEXT.category, lang)}
                value={draft.category}
                onChange={(e) => patch({ category: e.target.value })}
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </Field>
            <Field title={label(TEXT.language, lang)}>
              <input
                className={input}
                aria-label={label(TEXT.language, lang)}
                value={draft.language}
                onChange={(e) => patch({ language: e.target.value })}
              />
            </Field>
          </div>
        </div>

        {owns.has("headerText") && (
          <div className="grid gap-2 sm:grid-cols-2">
            <Field title={label(TEXT.headerText, lang)} error={errors["header.text"]}>
              <input
                className={input}
                aria-label={label(TEXT.headerText, lang)}
                maxLength={LIMITS.header + 1}
                value={draft.headerText}
                onChange={(e) => patch({ headerText: e.target.value })}
              />
            </Field>
            {headerVars > 0 && (
              <Field title={label(TEXT.headerExample, lang)} error={errors["header.example"]}>
                <input
                  className={input}
                  aria-label={label(TEXT.headerExample, lang)}
                  value={draft.headerExample}
                  onChange={(e) => patch({ headerExample: e.target.value })}
                />
              </Field>
            )}
          </div>
        )}

        {owns.has("headerMedia") && (
          <div className="grid gap-2 sm:grid-cols-2">
            <Field title={label(TEXT.headerFormat, lang)}>
              <select
                className={input}
                aria-label={label(TEXT.headerFormat, lang)}
                value={draft.headerMedia.format}
                onChange={(e) =>
                  patch({ headerMedia: { ...draft.headerMedia, format: e.target.value } })
                }
              >
                {HEADER_MEDIA_FORMATS.map((f) => (
                  <option key={f} value={f}>
                    {f}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              title={label(TEXT.headerHandle, lang)}
              hint={label(TEXT.handleHint, lang)}
              error={errors["header.media"]}
            >
              <input
                className={input}
                aria-label={label(TEXT.headerHandle, lang)}
                value={draft.headerMedia.handle}
                onChange={(e) =>
                  patch({ headerMedia: { ...draft.headerMedia, handle: e.target.value } })
                }
              />
            </Field>
          </div>
        )}

        {owns.has("body") && (
          <div className="space-y-1.5">
            <Field
              title={label(TEXT.body, lang)}
              hint={label(TEXT.bodyHint, lang)}
              error={errors.body}
            >
              <textarea
                className={`${input} h-24`}
                aria-label={label(TEXT.body, lang)}
                value={draft.body}
                onChange={(e) => patch({ body: e.target.value })}
              />
            </Field>
            {bodyVars > 0 && (
              <div>
                <span className="text-[12.5px] font-medium">{label(TEXT.examples, lang)}</span>
                {Array.from({ length: bodyVars }, (_, i) => (
                  <input
                    key={i}
                    className={`${input} mt-1`}
                    aria-label={`${label(TEXT.examples, lang)} ${i + 1}`}
                    placeholder={`{{${i + 1}}}`}
                    value={draft.bodyExamples[i] || ""}
                    onChange={(e) => {
                      const next = [...draft.bodyExamples];
                      next[i] = e.target.value;
                      setExamples(next);
                    }}
                  />
                ))}
                {errors["body.examples"] && <p className={err}>{errors["body.examples"]}</p>}
              </div>
            )}
          </div>
        )}

        {owns.has("footer") && (
          <Field title={label(TEXT.footer, lang)} error={errors.footer}>
            <input
              className={input}
              aria-label={label(TEXT.footer, lang)}
              maxLength={LIMITS.footer + 1}
              value={draft.footer}
              onChange={(e) => patch({ footer: e.target.value })}
            />
          </Field>
        )}

        {owns.has("offer") && (
          <div className="grid gap-2 sm:grid-cols-2">
            <Field title={label(TEXT.offerText, lang)} error={errors["offer.text"]}>
              <input
                className={input}
                aria-label={label(TEXT.offerText, lang)}
                value={draft.offer.text}
                onChange={(e) => patch({ offer: { ...draft.offer, text: e.target.value } })}
              />
            </Field>
            <label className="flex items-center gap-2 self-end text-[12.5px]">
              <input
                type="checkbox"
                aria-label={label(TEXT.offerExpiration, lang)}
                checked={draft.offer.hasExpiration}
                onChange={(e) =>
                  patch({ offer: { ...draft.offer, hasExpiration: e.target.checked } })
                }
              />
              {label(TEXT.offerExpiration, lang)}
            </label>
          </div>
        )}

        {owns.has("otp") && (
          <div className="grid gap-2 sm:grid-cols-3">
            <Field title={label(TEXT.otpType, lang)}>
              <select
                className={input}
                aria-label={label(TEXT.otpType, lang)}
                value={draft.otp.otpType}
                onChange={(e) => patch({ otp: { ...draft.otp, otpType: e.target.value } })}
              >
                {OTP_TYPES.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </Field>
            <Field title={label(TEXT.otpMinutes, lang)} error={errors["otp.minutes"]}>
              <input
                className={input}
                aria-label={label(TEXT.otpMinutes, lang)}
                inputMode="numeric"
                value={draft.otp.codeExpirationMinutes}
                onChange={(e) =>
                  patch({ otp: { ...draft.otp, codeExpirationMinutes: e.target.value } })
                }
              />
            </Field>
            <label className="flex items-center gap-2 self-end text-[12.5px]">
              <input
                type="checkbox"
                aria-label={label(TEXT.otpSecurity, lang)}
                checked={draft.otp.addSecurityRecommendation}
                onChange={(e) =>
                  patch({ otp: { ...draft.otp, addSecurityRecommendation: e.target.checked } })
                }
              />
              {label(TEXT.otpSecurity, lang)}
            </label>
          </div>
        )}

        {owns.has("callPermission") && (
          <div>
            <label className="flex items-center gap-2 text-[12.5px]">
              <input
                type="checkbox"
                aria-label={label(TEXT.callPermission, lang)}
                checked={draft.callPermission}
                onChange={(e) => patch({ callPermission: e.target.checked })}
              />
              {label(TEXT.callPermission, lang)}
            </label>
            {errors.shape && <p className={err}>{errors.shape}</p>}
          </div>
        )}

        {owns.has("carousel") && (
          <div className="space-y-2">
            <span className="text-[12.5px] font-medium">{label(TEXT.cards, lang)}</span>
            {errors.carousel && <p className={err}>{errors.carousel}</p>}
            {draft.carousel.map((card, index) => (
              <div key={index} className="rounded-lg border border-border p-2 space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="text-[12px] text-muted-foreground">#{index + 1}</span>
                  <button
                    type="button"
                    aria-label={label(TEXT.removeCard, lang)}
                    className="text-muted-foreground hover:text-destructive"
                    onClick={() =>
                      patch({ carousel: draft.carousel.filter((_, i) => i !== index) })
                    }
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  <select
                    className={input}
                    aria-label={`${label(TEXT.headerFormat, lang)} #${index + 1}`}
                    value={card.headerMedia.format}
                    onChange={(e) =>
                      setCard(index, {
                        headerMedia: { ...card.headerMedia, format: e.target.value },
                      })
                    }
                  >
                    {HEADER_MEDIA_FORMATS.map((f) => (
                      <option key={f} value={f}>
                        {f}
                      </option>
                    ))}
                  </select>
                  <div>
                    <input
                      className={input}
                      aria-label={`${label(TEXT.headerHandle, lang)} #${index + 1}`}
                      value={card.headerMedia.handle}
                      onChange={(e) =>
                        setCard(index, {
                          headerMedia: { ...card.headerMedia, handle: e.target.value },
                        })
                      }
                    />
                    {errors[`carousel.card.${index}.headerMedia`] && (
                      <p className={err}>{errors[`carousel.card.${index}.headerMedia`]}</p>
                    )}
                  </div>
                </div>
                <textarea
                  className={`${input} h-14`}
                  aria-label={`${label(TEXT.cardBody, lang)} #${index + 1}`}
                  value={card.body}
                  onChange={(e) => setCard(index, { body: e.target.value })}
                />
                {errors[`carousel.card.${index}.body`] && (
                  <p className={err}>{errors[`carousel.card.${index}.body`]}</p>
                )}
                <ButtonsEditor
                  buttons={card.buttons}
                  errors={errors}
                  prefix={`carousel.card.${index}.buttons`}
                  lang={lang}
                  max={LIMITS.carouselButtons}
                  onChange={(buttons) => setCard(index, { buttons })}
                />
              </div>
            ))}
            {draft.carousel.length < LIMITS.carouselMax && (
              <button
                type="button"
                className="flex items-center gap-1 text-[12px] text-primary"
                onClick={() => patch({ carousel: [...draft.carousel, newCard()] })}
              >
                <Plus className="h-3.5 w-3.5" /> {label(TEXT.addCard, lang)}
              </button>
            )}
          </div>
        )}

        {owns.has("buttons") && (
          <div className="space-y-1.5">
            <span className="text-[12.5px] font-medium">{label(TEXT.buttons, lang)}</span>
            {errors.buttons && <p className={err}>{errors.buttons}</p>}
            <ButtonsEditor
              buttons={draft.buttons}
              errors={errors}
              prefix="buttons"
              lang={lang}
              max={LIMITS.buttons}
              onChange={(buttons) => patch({ buttons })}
            />
          </div>
        )}

        <div>
          <span className={small}>{label(TEXT.preview, lang)}</span>
          <pre
            data-testid="template-payload-preview"
            className="mt-1 max-h-40 overflow-auto rounded-lg bg-muted/40 p-2 text-[11px] leading-4"
          >
            {JSON.stringify(preview.ok ? preview.payload : preview.errors, null, 1)}
          </pre>
        </div>

        {failure && (
          <p role="alert" className="text-[12.5px] text-destructive">
            {failure}
          </p>
        )}
        {notice && <p className="text-[12.5px] text-emerald-600">{notice}</p>}

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={Boolean(busy)}
            className="rounded-lg border border-border px-3 py-1.5 text-[12.5px] disabled:opacity-50"
            onClick={() => save(false)}
          >
            {busy === "draft" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : label(TEXT.saveDraft, lang)}
          </button>
          <button
            type="button"
            disabled={Boolean(busy)}
            className="rounded-lg bg-primary px-3 py-1.5 text-[12.5px] text-primary-foreground disabled:opacity-50"
            onClick={() => save(true)}
          >
            {busy === "submit" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              label(TEXT.saveSubmit, lang)
            )}
          </button>
        </div>
      </div>
    </SettingCard>
  );
}
