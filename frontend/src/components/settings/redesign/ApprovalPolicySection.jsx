/**
 * Approval-required registry policies (security.*, billing.*).
 *
 * These keys are APPROVAL_REQUIRED in the registry: a direct bulk write
 * is refused by design. The honest flow is the existing one — edit,
 * submit a change request (POST /settings/change-requests via
 * applySave), approve it in «كل الإعدادات». The screen never pretends
 * the value changed before approval: after submitting it says the
 * request is pending and links to the approval list.
 */
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { applySave } from "@/components/settings/saveChanges";
import { SettingsButton, SettingsNotice } from "@/components/settings/ui";
import { Switch } from "@/components/ui/switch";
import { ToggleStateWord } from "@/components/settings/redesign/SettingsRow";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

/** IPv4 / IPv4-CIDR, the registry's own item rule in plain form. */
export function isValidIpOrCidr(value) {
  const m = String(value || "").trim().match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:\/(\d{1,2}))?$/);
  if (!m) return false;
  if (m.slice(1, 5).some((octet) => Number(octet) > 255)) return false;
  return m[5] === undefined || Number(m[5]) <= 32;
}

export function parseIpList(text) {
  return String(text || "")
    .split(/[\n,]/)
    .map((v) => v.trim())
    .filter(Boolean);
}

/** Arabic validation for one field value; "" when valid. */
export function policyFieldError(field, value, lang = "ar") {
  const en = lang === "en";
  if (field.type === "number") {
    const n = Number(value);
    if (!Number.isFinite(n)) return en ? `“${field.label}” must be a number.` : `«${field.label}» لازم يكون رقم.`;
    if (field.min !== undefined && n < field.min) return en ? `“${field.label}” minimum is ${field.min}.` : `«${field.label}» أقل قيمة ليه ${field.min}.`;
    if (field.max !== undefined && n > field.max) return en ? `“${field.label}” maximum is ${field.max}.` : `«${field.label}» أكبر قيمة ليه ${field.max}.`;
  }
  if (field.type === "list") {
    const bad = parseIpList(value).find((v) => !isValidIpOrCidr(v));
    if (bad) return en
      ? `“${bad}” isn't a valid IP address. Write it like 203.0.113.5 or 203.0.113.0/24.`
      : `العنوان «${bad}» مش عنوان IP صحيح. اكتبه زي 203.0.113.5 أو 203.0.113.0/24.`;
  }
  return "";
}

function toDraft(field, value) {
  if (field.type === "list") return Array.isArray(value) ? value.join("\n") : "";
  if (field.type === "bool") return Boolean(value ?? field.default);
  return value ?? field.default ?? "";
}
function fromDraft(field, draft) {
  if (field.type === "list") return parseIpList(draft);
  if (field.type === "number") return Number(draft);
  return draft;
}

export default function ApprovalPolicySection({ fields, testId }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const keyString = fields.map((f) => f.key).join(",");
  const [original, setOriginal] = React.useState(null);
  const [draft, setDraft] = React.useState({});
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [pending, setPending] = React.useState(false);

  React.useEffect(() => {
    let alive = true;
    api(`/settings/effective?keys=${keyString}`)
      .then((eff) => {
        if (!alive) return;
        const next = {};
        for (const field of fields) next[field.key] = toDraft(field, eff?.[field.key]?.value);
        setOriginal(next);
        setDraft(next);
      })
      .catch(() => {
        if (alive) setError(t("rd.approval.loadError", "تعذّر تحميل السياسات الحالية. جرّب تحدّث الصفحة."));
      });
    return () => {
      alive = false;
    };
  }, [keyString]);

  const changed = original
    ? fields.filter((f) => JSON.stringify(fromDraft(f, draft[f.key])) !== JSON.stringify(fromDraft(f, original[f.key])))
    : [];

  async function submit() {
    for (const field of changed) {
      const message = policyFieldError(field, draft[field.key], lang);
      if (message) {
        setError(message);
        return;
      }
    }
    setBusy(true);
    setError("");
    const needsApproval = {};
    for (const field of changed) needsApproval[field.key] = fromDraft(field, draft[field.key]);
    const outcome = await applySave({ api, needsApproval, scope: "tenant" });
    setBusy(false);
    if (outcome.error) {
      setError(outcome.error?.message || t("rd.approval.submitError", "تعذّر إرسال طلب التغيير. حاول مرة أخرى."));
      return;
    }
    setPending(true);
    setOriginal({ ...draft });
  }

  if (!original && !error) {
    return <div className="px-4 py-3"><SettingsContentSkeleton rows={2} /></div>;
  }

  return (
    <div data-testid={testId}>
      {fields.map((field) => (
        <div
          key={field.key}
          data-search-highlight-target="true"
          className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border px-4 py-2 min-h-[46px] last:border-b-0"
        >
          <div className="min-w-0 flex-1">
            <label htmlFor={`policy-${field.key}`} className="block text-[14px] font-medium leading-5">
              {field.label}
            </label>
            {field.desc ? (
              <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">{field.desc}</p>
            ) : null}
          </div>
          {field.type === "bool" ? (
            <>
            <ToggleStateWord on={Boolean(draft[field.key])} />
            <Switch
              id={`policy-${field.key}`}
              aria-label={field.label}
              data-testid={`policy-${field.key}`}
              checked={Boolean(draft[field.key])}
              onCheckedChange={(v) => setDraft((d) => ({ ...d, [field.key]: v }))}
            />
            </>
          ) : field.type === "list" ? (
            <textarea
              id={`policy-${field.key}`}
              data-testid={`policy-${field.key}`}
              dir="ltr"
              rows={2}
              placeholder={"203.0.113.5\n203.0.113.0/24"}
              value={draft[field.key] ?? ""}
              onChange={(e) => setDraft((d) => ({ ...d, [field.key]: e.target.value }))}
              className="w-full min-w-[220px] max-w-[320px] rounded-lg border border-border bg-background px-3 py-2 text-[13px]"
            />
          ) : (
            <span className="flex items-center gap-2">
              <input
                id={`policy-${field.key}`}
                data-testid={`policy-${field.key}`}
                type="number"
                dir="ltr"
                min={field.min}
                max={field.max}
                value={draft[field.key] ?? ""}
                onChange={(e) => setDraft((d) => ({ ...d, [field.key]: e.target.value }))}
                className="h-9 w-[96px] rounded-lg border border-border bg-background px-3 text-[14px]"
              />
              {field.unit ? <span className="text-[12.5px] text-muted-foreground">{field.unit}</span> : null}
            </span>
          )}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3 px-4 py-3">
        <SettingsButton
          type="button"
          size="sm"
          disabled={busy || changed.length === 0}
          onClick={() => void submit()}
          data-testid="policy-submit"
        >
          {busy ? "…" : t("rd.approval.requestChange", "اطلب التغيير")}
        </SettingsButton>
        <p className="text-[12.5px] text-muted-foreground">
          {t("rd.approval.sensitiveNote", "هذه سياسات حساسة: يُنفَّذ التغيير بعد اعتماده من مسؤول آخر إن وُجد (إذا كنت المسؤول الوحيد فيمكنك اعتماده بنفسك) من")}{" "}
          <Link to="/settings/shop/approvals" className="font-medium text-primary hover:underline">
            {t("rd.approval.allSettings", "طلبات الاعتماد")}
          </Link>
          .
        </p>
      </div>
      {error && (
        <SettingsNotice tone="error" className="mx-4 mb-3">
          {error}
        </SettingsNotice>
      )}
      {pending && !error && (
        <SettingsNotice tone="success" className="mx-4 mb-3" testId="policy-pending">
          {t("rd.approval.pending", "أُرسل طلب التغيير وهو بانتظار الاعتماد — القيم الحالية ما تزال تعمل إلى أن يُعتمد.")}
        </SettingsNotice>
      )}
    </div>
  );
}
