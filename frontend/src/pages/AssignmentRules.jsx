import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Play, Plus, Trash2 } from "lucide-react";
import { PageHeader, SectionCard, Badge } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * «قواعد الإسناد التلقائي» — merchant rules that hand unassigned inbox
 * conversations to a human: a named pool (empty = every eligible member),
 * the channels covered, round-robin or least-loaded, an open-conversation
 * cap, and an optional wait-time escalation. The server re-checks
 * eligibility at assignment time, so this page never promises work to
 * someone who cannot open it.
 */

const CHANNELS = [
  { id: "whatsapp", ar: "واتساب", en: "WhatsApp" },
  { id: "instagram", ar: "إنستغرام", en: "Instagram" },
  { id: "messenger", ar: "ماسنجر", en: "Messenger" },
  { id: "telegram", ar: "تيليغرام", en: "Telegram" },
  { id: "webchat", ar: "محادثة الموقع", en: "Website chat" },
  { id: "facebook", ar: "فيسبوك", en: "Facebook" },
];

const EMPTY_FORM = {
  name: "",
  strategy: "round_robin",
  channels: [],
  member_user_ids: [],
  max_open_per_member: "",
  escalate_after_minutes: "",
  priority: 100,
  enabled: true,
};

export default function AssignmentRules() {
  const { lang } = useI18n();
  const L = (ar, en) => (lang === "ar" ? ar : en);
  const [rules, setRules] = useState([]);
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState(EMPTY_FORM);
  const [editingId, setEditingId] = useState(null);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [ruleData, memberData] = await Promise.all([
        api("/inbox/assignment-rules"),
        api("/inbox/assignees"),
      ]);
      setRules(Array.isArray(ruleData) ? ruleData : []);
      setMembers(Array.isArray(memberData) ? memberData : []);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل قواعد الإسناد.", "Could not load assignment rules."));
    } finally {
      setLoading(false);
    }
  }, [lang]);

  useEffect(() => {
    load();
  }, [load]);

  function toggle(listName, value) {
    setForm((current) => ({
      ...current,
      [listName]: current[listName].includes(value)
        ? current[listName].filter((item) => item !== value)
        : [...current[listName], value],
    }));
  }

  function startEdit(rule) {
    setEditingId(rule.id);
    setForm({
      name: rule.name,
      strategy: rule.strategy,
      channels: rule.channels || [],
      member_user_ids: (rule.members || []).map((member) => member.user_id),
      max_open_per_member: rule.max_open_per_member ?? "",
      escalate_after_minutes: rule.escalate_after_minutes ?? "",
      priority: rule.priority,
      enabled: rule.enabled,
    });
  }

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    const body = {
      name: form.name.trim(),
      strategy: form.strategy,
      channels: form.channels,
      member_user_ids: form.member_user_ids,
      max_open_per_member:
        form.max_open_per_member === "" ? null : Number(form.max_open_per_member),
      escalate_after_minutes:
        form.escalate_after_minutes === "" ? null : Number(form.escalate_after_minutes),
      priority: form.priority === "" ? 100 : Number(form.priority),
      enabled: form.enabled,
    };
    try {
      if (editingId) {
        await api(`/inbox/assignment-rules/${editingId}`, { method: "PUT", body });
      } else {
        await api("/inbox/assignment-rules", { method: "POST", body });
      }
      setForm(EMPTY_FORM);
      setEditingId(null);
      setNotice(L("حُفظت القاعدة.", "Rule saved."));
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر حفظ القاعدة.", "Could not save the rule."));
    } finally {
      setSaving(false);
    }
  }

  async function remove(rule) {
    setError("");
    try {
      await api(`/inbox/assignment-rules/${rule.id}`, { method: "DELETE" });
      if (editingId === rule.id) {
        setEditingId(null);
        setForm(EMPTY_FORM);
      }
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر حذف القاعدة.", "Could not delete the rule."));
    }
  }

  async function runNow() {
    setRunning(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/inbox/assignment-rules/run", { method: "POST", body: {} });
      setNotice(
        L(
          `أُسندت ${result.assigned} محادثة وصُعّدت ${result.escalated} محادثة.`,
          `Assigned ${result.assigned} conversations and escalated ${result.escalated}.`
        )
      );
    } catch (e) {
      setError(e?.message || L("تعذّر تشغيل القواعد.", "Could not run the rules."));
    } finally {
      setRunning(false);
    }
  }

  const inputClass =
    "w-full rounded-lg border border-border bg-card px-3 py-2 text-[13px] text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40";
  const labelClass = "mb-1.5 block text-[12.5px] font-medium text-foreground";

  return (
    <div className="mx-auto w-full max-w-5xl space-y-5 p-4 sm:p-6">
      <PageHeader
        title={L("قواعد الإسناد التلقائي", "Automatic assignment rules")}
        subtitle={L(
          "تُسند المحادثات غير المسندة إلى أعضاء الفريق تلقائيًا عند وصول رسالة العميل، وتُصعّد المحادثة إذا انتظر العميل الرد طويلًا. لا تُرسل أي رسالة إلى العميل.",
          "Unassigned conversations go to team members automatically when a customer writes, and a long-waiting conversation escalates. Nothing is ever sent to the customer."
        )}
      />
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/inbox" className="text-[13px] font-medium text-primary hover:underline">
          {L("العودة إلى صندوق الوارد", "Back to the inbox")}
        </Link>
        <button
          type="button"
          onClick={runNow}
          disabled={running}
          className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3.5 py-1.5 text-[12.5px] font-medium text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" aria-hidden="true" />
          {running ? L("جارٍ التشغيل…", "Running…") : L("تشغيل القواعد الآن", "Run rules now")}
        </button>
      </div>
      {error && (
        <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-[13px] text-destructive">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="rounded-lg border border-border bg-surface px-4 py-3 text-[13px] text-foreground">
          {notice}
        </p>
      )}

      <SectionCard
        title={editingId ? L("تعديل القاعدة", "Edit rule") : L("قاعدة جديدة", "New rule")}
      >
        <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className={labelClass} htmlFor="rule-name">
              {L("اسم القاعدة", "Rule name")}
            </label>
            <input
              id="rule-name"
              className={inputClass}
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              required
              maxLength={127}
            />
          </div>
          <div>
            <label className={labelClass} htmlFor="rule-strategy">
              {L("طريقة التوزيع", "Distribution")}
            </label>
            <select
              id="rule-strategy"
              className={inputClass}
              value={form.strategy}
              onChange={(event) => setForm({ ...form, strategy: event.target.value })}
            >
              <option value="round_robin">{L("بالتناوب بين الأعضاء", "Round-robin")}</option>
              <option value="least_loaded">
                {L("إلى الأقل محادثات مفتوحة", "Least open conversations")}
              </option>
            </select>
          </div>
          <fieldset>
            <legend className={labelClass}>
              {L("القنوات (اتركها فارغة لكل القنوات)", "Channels (empty means all)")}
            </legend>
            <div className="flex flex-wrap gap-2">
              {CHANNELS.map((channel) => (
                <label
                  key={channel.id}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-[12.5px]"
                >
                  <input
                    type="checkbox"
                    checked={form.channels.includes(channel.id)}
                    onChange={() => toggle("channels", channel.id)}
                  />
                  {L(channel.ar, channel.en)}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className={labelClass}>
              {L(
                "أعضاء الفريق (اتركها فارغة لكل المؤهلين)",
                "Team members (empty means everyone eligible)"
              )}
            </legend>
            <div className="flex flex-wrap gap-2">
              {members.map((member) => (
                <label
                  key={member.id}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-[12.5px]"
                >
                  <input
                    type="checkbox"
                    checked={form.member_user_ids.includes(member.id)}
                    onChange={() => toggle("member_user_ids", member.id)}
                  />
                  {member.name}
                </label>
              ))}
              {form.member_user_ids
                .filter((id) => !members.some((member) => member.id === id))
                .map((id) => (
                  <label
                    key={id}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-destructive/40 bg-destructive/5 px-3 py-1.5 text-[12.5px] text-destructive"
                  >
                    <input
                      type="checkbox"
                      checked
                      onChange={() => toggle("member_user_ids", id)}
                    />
                    {L(
                      "عضو لم يعد مؤهلًا — أزِله قبل الحفظ",
                      "No longer eligible — remove before saving"
                    )}
                  </label>
                ))}
              {members.length === 0 && form.member_user_ids.length === 0 && (
                <span className="text-[12.5px] text-muted-foreground">
                  {L("لا أعضاء مؤهلين حاليًا.", "No eligible members yet.")}
                </span>
              )}
            </div>
          </fieldset>
          <div>
            <label className={labelClass} htmlFor="rule-cap">
              {L(
                "الحد الأقصى للمحادثات المفتوحة لكل عضو (اختياري)",
                "Max open conversations per member (optional)"
              )}
            </label>
            <input
              id="rule-cap"
              type="number"
              min="1"
              className={inputClass}
              value={form.max_open_per_member}
              onChange={(event) => setForm({ ...form, max_open_per_member: event.target.value })}
            />
          </div>
          <div>
            <label className={labelClass} htmlFor="rule-escalate">
              {L(
                "تصعيد بعد انتظار العميل (بالدقائق، اختياري)",
                "Escalate after the customer waits (minutes, optional)"
              )}
            </label>
            <input
              id="rule-escalate"
              type="number"
              min="1"
              className={inputClass}
              value={form.escalate_after_minutes}
              onChange={(event) =>
                setForm({ ...form, escalate_after_minutes: event.target.value })
              }
            />
          </div>
          <div>
            <label className={labelClass} htmlFor="rule-priority">
              {L("الأولوية (الأصغر يُطبَّق أولًا)", "Priority (lower applies first)")}
            </label>
            <input
              id="rule-priority"
              type="number"
              min="0"
              className={inputClass}
              value={form.priority}
              onChange={(event) => setForm({ ...form, priority: event.target.value })}
            />
          </div>
          <label className="inline-flex items-center gap-2 self-end pb-2 text-[13px]">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
            />
            {L("القاعدة مفعّلة", "Rule enabled")}
          </label>
          <div className="flex gap-2 sm:col-span-2">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-full bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              {saving
                ? L("جارٍ الحفظ…", "Saving…")
                : editingId
                  ? L("حفظ التعديل", "Save changes")
                  : L("إضافة القاعدة", "Add rule")}
            </button>
            {editingId && (
              <button
                type="button"
                onClick={() => {
                  setEditingId(null);
                  setForm(EMPTY_FORM);
                }}
                className="rounded-full border border-border bg-card px-4 py-2 text-[13px] font-medium hover:bg-surface"
              >
                {L("إلغاء التعديل", "Cancel editing")}
              </button>
            )}
          </div>
        </form>
      </SectionCard>

      <SectionCard title={L("القواعد الحالية", "Current rules")}>
        {loading ? (
          <p className="text-[13px] text-muted-foreground">{L("جارٍ التحميل…", "Loading…")}</p>
        ) : rules.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {L(
              "لا قواعد بعد. أضف قاعدة ليتولى النظام إسناد المحادثات الجديدة.",
              "No rules yet. Add one and new conversations will be assigned for you."
            )}
          </p>
        ) : (
          <ul className="space-y-3">
            {rules.map((rule) => (
              <li
                key={rule.id}
                className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card px-4 py-3"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[13.5px] font-semibold text-foreground">{rule.name}</span>
                    <Badge tone={rule.enabled ? "success" : "muted"}>
                      {rule.enabled ? L("مفعّلة", "Enabled") : L("متوقفة", "Disabled")}
                    </Badge>
                    <Badge tone="muted">
                      {rule.strategy === "least_loaded"
                        ? L("الأقل حملًا", "Least loaded")
                        : L("بالتناوب", "Round-robin")}
                    </Badge>
                  </div>
                  <p className="mt-1 text-[12.5px] text-muted-foreground">
                    {L("القنوات: ", "Channels: ")}
                    {rule.channels?.length
                      ? rule.channels
                          .map((id) => {
                            const channel = CHANNELS.find((item) => item.id === id);
                            return channel ? L(channel.ar, channel.en) : id;
                          })
                          .join("، ")
                      : L("كل القنوات", "All channels")}
                    {" · "}
                    {L("الأعضاء: ", "Members: ")}
                    {rule.members?.length
                      ? rule.members.map((member) => member.name || L("عضو لم يعد مؤهلًا", "No longer eligible")).join("، ")
                      : L("كل المؤهلين", "Everyone eligible")}
                    {rule.max_open_per_member
                      ? ` · ${L(`الحد الأقصى ${rule.max_open_per_member} لكل عضو`, `Cap ${rule.max_open_per_member} per member`)}`
                      : ""}
                    {rule.escalate_after_minutes
                      ? ` · ${L(`تصعيد بعد ${rule.escalate_after_minutes} دقيقة`, `Escalates after ${rule.escalate_after_minutes} minutes`)}`
                      : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => startEdit(rule)}
                  className="rounded-full border border-border bg-card px-3.5 py-1.5 text-[12.5px] font-medium hover:bg-surface"
                >
                  {L("تعديل", "Edit")}
                </button>
                <button
                  type="button"
                  onClick={() => remove(rule)}
                  aria-label={L(`حذف قاعدة ${rule.name}`, `Delete rule ${rule.name}`)}
                  className="inline-flex items-center gap-1 rounded-full border border-border bg-card px-3.5 py-1.5 text-[12.5px] font-medium text-destructive hover:bg-surface"
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  {L("حذف", "Delete")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>
    </div>
  );
}
