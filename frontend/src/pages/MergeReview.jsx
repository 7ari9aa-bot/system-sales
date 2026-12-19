import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { GitMerge, Search, Undo2 } from "lucide-react";
import { PageHeader, SectionCard, Badge } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * «مراجعة دمج الهويات» — duplicate customer records across channels,
 * queued for a human decision. Detection only queues; merging happens
 * here, with the surviving record chosen explicitly, and every executed
 * merge can be undone from its snapshot in the history below. Contact
 * values arrive masked from the server unless the caller may read them.
 */

const REASONS = {
  same_email: { ar: "البريد الإلكتروني نفسه على السجلين", en: "Same email on both records" },
  phone_matches_channel_identity: {
    ar: "رقم هاتف أحد السجلين هو هوية الآخر على قناة",
    en: "One record's phone is the other's channel identity",
  },
  same_name_and_phone_suffix: {
    ar: "الاسم نفسه ونهاية رقم الهاتف نفسها",
    en: "Same name and same phone suffix",
  },
};

const CHANNELS = {
  whatsapp: { ar: "واتساب", en: "WhatsApp" },
  instagram: { ar: "إنستغرام", en: "Instagram" },
  messenger: { ar: "ماسنجر", en: "Messenger" },
  telegram: { ar: "تيليغرام", en: "Telegram" },
  webchat: { ar: "محادثة الموقع", en: "Website chat" },
  facebook: { ar: "فيسبوك", en: "Facebook" },
};

function CustomerCard({ customer, lang, selected, onSelect, selectable }) {
  const L = (ar, en) => (lang === "ar" ? ar : en);
  return (
    <div
      className={`flex-1 rounded-xl border px-4 py-3 ${
        selected ? "border-primary bg-primary/5" : "border-border bg-card"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[14px] font-semibold text-foreground">{customer.name}</span>
        {customer.merged_away && <Badge tone="muted">{L("مدمج سابقًا", "Already merged")}</Badge>}
      </div>
      <dl className="mt-2 space-y-1 text-[12.5px] text-muted-foreground">
        {customer.phone && (
          <div>
            <dt className="inline font-medium">{L("الهاتف: ", "Phone: ")}</dt>
            <dd className="inline" dir="ltr">{customer.phone}</dd>
          </div>
        )}
        {customer.email && (
          <div>
            <dt className="inline font-medium">{L("البريد: ", "Email: ")}</dt>
            <dd className="inline" dir="ltr">{customer.email}</dd>
          </div>
        )}
        <div>
          <dt className="inline font-medium">{L("المحادثات: ", "Conversations: ")}</dt>
          <dd className="inline">{customer.conversations_count}</dd>
          {" · "}
          <dt className="inline font-medium">{L("الطلبات: ", "Orders: ")}</dt>
          <dd className="inline">{customer.orders_count}</dd>
        </div>
        {customer.identities?.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-1">
            {customer.identities.map((identity, index) => (
              <Badge key={`${identity.channel}-${index}`} tone="muted">
                {CHANNELS[identity.channel]
                  ? L(CHANNELS[identity.channel].ar, CHANNELS[identity.channel].en)
                  : identity.channel}
                {identity.external_id ? ` · ${identity.external_id}` : ""}
              </Badge>
            ))}
          </div>
        )}
      </dl>
      {selectable && (
        <label className="mt-3 inline-flex cursor-pointer items-center gap-2 text-[12.5px] font-medium">
          <input
            type="radio"
            checked={selected}
            onChange={onSelect}
            aria-label={L(`إبقاء سجل ${customer.name}`, `Keep ${customer.name}'s record`)}
          />
          {L("إبقاء هذا السجل", "Keep this record")}
        </label>
      )}
    </div>
  );
}

export default function MergeReview() {
  const { lang } = useI18n();
  const L = (ar, en) => (lang === "ar" ? ar : en);
  const [candidates, setCandidates] = useState([]);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [survivors, setSurvivors] = useState({});
  const [busyId, setBusyId] = useState(null);
  const [detecting, setDetecting] = useState(false);
  const [confirmUndoId, setConfirmUndoId] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [candidateData, eventData] = await Promise.all([
        api("/customers/merge-candidates?status=pending"),
        api("/customers/merge-events"),
      ]);
      setCandidates(Array.isArray(candidateData) ? candidateData : []);
      setEvents(Array.isArray(eventData) ? eventData : []);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل قائمة المراجعة.", "Could not load the review queue."));
    } finally {
      setLoading(false);
    }
  }, [lang]);

  useEffect(() => {
    load();
  }, [load]);

  async function detect() {
    setDetecting(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/customers/merge-candidates/detect", {
        method: "POST",
        body: {},
      });
      setNotice(
        L(
          `وُجدت ${result.detected_pairs} حالة تطابق، وأُضيفت ${result.queued} إلى قائمة المراجعة.`,
          `Found ${result.detected_pairs} matching pairs; ${result.queued} added to the review queue.`
        )
      );
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر البحث عن السجلات المكررة.", "Could not search for duplicates."));
    } finally {
      setDetecting(false);
    }
  }

  async function resolve(candidate, decision) {
    setBusyId(candidate.id);
    setError("");
    setNotice("");
    try {
      await api(`/customers/merge-candidates/${candidate.id}/resolve`, {
        method: "POST",
        body: {
          decision,
          canonical_customer_id:
            decision === "merged"
              ? survivors[candidate.id] || candidate.customer_a.id
              : null,
        },
      });
      setNotice(
        decision === "merged"
          ? L("دُمج السجلان. يمكن التراجع من سجل الدمج بالأسفل.", "Records merged. You can undo it from the history below.")
          : L("حُفظ القرار.", "Decision saved.")
      );
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر تنفيذ القرار.", "Could not apply the decision."));
    } finally {
      setBusyId(null);
    }
  }

  async function undo(event) {
    // Money or goods moved on the survivor after the merge: undo mirrors
    // balances back whole, it does not un-pay or un-ship. Say so and make
    // the merchant confirm with that in front of them.
    const movedAfter =
      (event.post_merge_payments || 0) + (event.post_merge_shipments || 0);
    if (movedAfter > 0 && confirmUndoId !== event.id) {
      setConfirmUndoId(event.id);
      return;
    }
    setConfirmUndoId(null);
    setBusyId(event.id);
    setError("");
    setNotice("");
    try {
      await api(`/customers/merge-events/${event.id}/undo`, { method: "POST", body: {} });
      setNotice(L("تُراجع عن الدمج وعاد السجل كما كان.", "Merge undone; the record is restored."));
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر التراجع عن الدمج.", "Could not undo the merge."));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="mx-auto w-full max-w-5xl space-y-5 p-4 sm:p-6">
      <PageHeader
        title={L("مراجعة دمج الهويات", "Identity merge review")}
        subtitle={L(
          "سجلات عملاء يُحتمل أنها للشخص نفسه عبر قنوات مختلفة. لا يحدث الدمج إلا بقرارك، ويمكن التراجع عنه بعد تنفيذه.",
          "Customer records that may belong to the same person across channels. Nothing merges without your decision, and a merge can be undone."
        )}
      />
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/customers" className="text-[13px] font-medium text-primary hover:underline">
          {L("العودة إلى العملاء", "Back to customers")}
        </Link>
        <button
          type="button"
          onClick={detect}
          disabled={detecting}
          className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3.5 py-1.5 text-[12.5px] font-medium text-foreground transition-colors hover:bg-surface disabled:opacity-50"
        >
          <Search className="h-3.5 w-3.5" aria-hidden="true" />
          {detecting
            ? L("جارٍ البحث…", "Searching…")
            : L("البحث عن سجلات مكررة", "Search for duplicates")}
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

      <SectionCard title={L("بانتظار المراجعة", "Awaiting review")}>
        {loading ? (
          <p className="text-[13px] text-muted-foreground">{L("جارٍ التحميل…", "Loading…")}</p>
        ) : candidates.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {L(
              "لا حالات بانتظار المراجعة. ابحث عن السجلات المكررة لملء القائمة.",
              "Nothing awaiting review. Search for duplicates to fill the queue."
            )}
          </p>
        ) : (
          <ul className="space-y-4">
            {candidates.map((candidate) => {
              const survivorId = survivors[candidate.id] || candidate.customer_a.id;
              const reasons = candidate.evidence?.reasons || [];
              return (
                <li key={candidate.id} className="rounded-xl border border-border bg-card px-4 py-4">
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    <GitMerge className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                    {reasons.length > 0 ? (
                      reasons.map((reason) => (
                        <Badge key={reason} tone="primary">
                          {REASONS[reason] ? L(REASONS[reason].ar, REASONS[reason].en) : reason}
                        </Badge>
                      ))
                    ) : (
                      <Badge tone="muted">{L("تطابق محتمل", "Possible match")}</Badge>
                    )}
                  </div>
                  <div className="flex flex-col gap-3 sm:flex-row">
                    <CustomerCard
                      customer={candidate.customer_a}
                      lang={lang}
                      selectable
                      selected={survivorId === candidate.customer_a.id}
                      onSelect={() =>
                        setSurvivors({ ...survivors, [candidate.id]: candidate.customer_a.id })
                      }
                    />
                    <CustomerCard
                      customer={candidate.customer_b}
                      lang={lang}
                      selectable
                      selected={survivorId === candidate.customer_b.id}
                      onSelect={() =>
                        setSurvivors({ ...survivors, [candidate.id]: candidate.customer_b.id })
                      }
                    />
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={busyId === candidate.id}
                      onClick={() => resolve(candidate, "merged")}
                      className="rounded-full bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
                    >
                      {L("دمج السجلين", "Merge records")}
                    </button>
                    <button
                      type="button"
                      disabled={busyId === candidate.id}
                      onClick={() => resolve(candidate, "rejected")}
                      className="rounded-full border border-border bg-card px-4 py-2 text-[13px] font-medium hover:bg-surface disabled:opacity-50"
                    >
                      {L("ليسا الشخص نفسه", "Not the same person")}
                    </button>
                    <button
                      type="button"
                      disabled={busyId === candidate.id}
                      onClick={() => resolve(candidate, "dismissed")}
                      className="rounded-full border border-border bg-card px-4 py-2 text-[13px] font-medium hover:bg-surface disabled:opacity-50"
                    >
                      {L("تجاهل الآن", "Dismiss for now")}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </SectionCard>

      <SectionCard title={L("سجل الدمج", "Merge history")}>
        {events.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {L("لم يُنفَّذ أي دمج بعد.", "No merges executed yet.")}
          </p>
        ) : (
          <ul className="space-y-3">
            {events.map((event) => (
              <li
                key={event.id}
                className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card px-4 py-3"
              >
                <div className="min-w-0 flex-1 text-[13px]">
                  <span className="font-medium text-foreground">
                    {event.merged_away_name || L("عميل", "Customer")}
                  </span>
                  {" ← "}
                  <span className="font-medium text-foreground">
                    {event.canonical_name || L("عميل", "Customer")}
                  </span>
                  {event.undone_at && (
                    <Badge tone="muted">{L("تُراجع عنه", "Undone")}</Badge>
                  )}
                </div>
                {event.reversible && confirmUndoId !== event.id && (
                  <button
                    type="button"
                    disabled={busyId === event.id}
                    onClick={() => undo(event)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3.5 py-1.5 text-[12.5px] font-medium hover:bg-surface disabled:opacity-50"
                  >
                    <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
                    {L("التراجع عن الدمج", "Undo merge")}
                  </button>
                )}
                {event.reversible && confirmUndoId === event.id && (
                  <span className="flex flex-wrap items-center gap-2">
                    <span role="alert" className="text-[12.5px] font-medium text-destructive">
                      {L(
                        `تنبيه: حدثت ${event.post_merge_payments || 0} حركة دفع و${event.post_merge_shipments || 0} شحنة بعد الدمج. التراجع يعيد الأرصدة كما كانت قبل الدمج ولا يلغي دفعًا أو شحنة حدثت فعلًا.`,
                        `Warning: ${event.post_merge_payments || 0} payment(s) and ${event.post_merge_shipments || 0} shipment(s) happened after the merge. Undo restores pre-merge balances; it does not cancel a payment or shipment that already happened.`
                      )}
                    </span>
                    <button
                      type="button"
                      disabled={busyId === event.id}
                      onClick={() => undo(event)}
                      className="rounded-full bg-destructive px-3.5 py-1.5 text-[12.5px] font-medium text-destructive-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
                    >
                      {L("التراجع رغم ذلك", "Undo anyway")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmUndoId(null)}
                      className="rounded-full border border-border bg-card px-3.5 py-1.5 text-[12.5px] font-medium hover:bg-surface"
                    >
                      {L("إلغاء", "Cancel")}
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </SectionCard>
    </div>
  );
}
