import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { GitMerge, Search, Undo2 } from "lucide-react";
import { Card, DsButton, Notice, PageHeader, PageState, StatusBadge } from "@/components/ds";
import "@/components/ds/ds.css";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * «مراجعة دمج الهويات» — duplicate customer records across channels,
 * queued for a human decision. Detection only queues; merging happens
 * here, with the surviving record chosen explicitly, and every executed
 * merge can be undone from its snapshot in the history below. Contact
 * values arrive masked from the server unless the caller may read them.
 *
 * Teal ds identity at cashier (ledger) density, like the products
 * catalog: DsButton for every action, StatusBadge for state, Notice /
 * PageState for the data states, --ds-* tokens for every colour.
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

const MUTED = "text-[var(--ds-ink-muted)]";
const FOCUS_LINK = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";

function CustomerCard({ customer, lang, selected, onSelect, selectable }) {
  const L = (ar, en) => (lang === "ar" ? ar : en);
  return (
    <div
      className={`min-w-0 flex-1 rounded-[var(--ds-radius-lg)] border px-4 py-3 ${
        selected
          ? "border-[var(--ds-action)] bg-[var(--ds-selected)]"
          : "border-[var(--ds-line)] bg-[var(--ds-surface)]"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 truncate text-[14px] font-semibold" title={customer.name}>
          <bdi>{customer.name}</bdi>
        </span>
        {customer.merged_away && <StatusBadge tone="neutral">{L("مدمج سابقًا", "Already merged")}</StatusBadge>}
      </div>
      <dl className={`mt-2 space-y-1 text-[13px] ${MUTED}`}>
        {customer.phone && (
          <div className="min-w-0">
            <dt className="inline font-medium">{L("الهاتف: ", "Phone: ")}</dt>
            <dd className="inline break-all" dir="ltr"><bdi>{customer.phone}</bdi></dd>
          </div>
        )}
        {customer.email && (
          <div className="min-w-0">
            <dt className="inline font-medium">{L("البريد: ", "Email: ")}</dt>
            <dd className="inline break-all" dir="ltr"><bdi>{customer.email}</bdi></dd>
          </div>
        )}
        <div>
          <dt className="inline font-medium">{L("المحادثات: ", "Conversations: ")}</dt>
          <dd className="inline tabular-nums">{customer.conversations_count}</dd>
          {" · "}
          <dt className="inline font-medium">{L("الطلبات: ", "Orders: ")}</dt>
          <dd className="inline tabular-nums">{customer.orders_count}</dd>
        </div>
        {customer.identities?.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-1">
            {customer.identities.map((identity, index) => (
              <StatusBadge key={`${identity.channel}-${index}`} tone="neutral">
                {CHANNELS[identity.channel]
                  ? L(CHANNELS[identity.channel].ar, CHANNELS[identity.channel].en)
                  : identity.channel}
                {identity.external_id ? ` · ${identity.external_id}` : ""}
              </StatusBadge>
            ))}
          </div>
        )}
      </dl>
      {selectable && (
        <label className="mt-3 inline-flex min-h-11 cursor-pointer sm:min-h-9 items-center gap-2 text-[13px] font-medium">
          <input
            type="radio"
            checked={selected}
            onChange={onSelect}
            aria-label={L(`إبقاء سجل ${customer.name}`, `Keep ${customer.name}'s record`)}
            className="h-4 w-4 shrink-0 accent-[var(--ds-action)]"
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
    <div data-density="ledger" className="mx-auto flex w-full min-w-0 max-w-5xl flex-col gap-4 text-[var(--ds-ink)]">
      <PageHeader
        title={L("مراجعة دمج الهويات", "Identity merge review")}
        description={L(
          "سجلات عملاء يُحتمل أنها للشخص نفسه عبر قنوات مختلفة. لا يحدث الدمج إلا بقرارك، ويمكن التراجع عنه بعد تنفيذه.",
          "Customer records that may belong to the same person across channels. Nothing merges without your decision, and a merge can be undone."
        )}
        actions={(
          <>
            <Link
              to="/customers"
              className={`ds-btn ds-btn--secondary ${FOCUS_LINK}`}
            >
              {L("العودة إلى العملاء", "Back to customers")}
            </Link>
            <DsButton variant="secondary" onClick={detect} loading={detecting}>
              {!detecting && <Search className="h-4 w-4" aria-hidden />}
              {detecting
                ? L("جارٍ البحث…", "Searching…")
                : L("البحث عن سجلات مكررة", "Search for duplicates")}
            </DsButton>
          </>
        )}
      />
      {error && (
        <Notice
          tone="danger"
          action={{ label: L("إعادة المحاولة", "Retry"), onClick: load }}
        >
          {error}
        </Notice>
      )}
      {notice && <Notice tone="success">{notice}</Notice>}

      <Card aria-label={L("بانتظار المراجعة", "Awaiting review")} className="min-w-0">
        <h2 className="mb-3 text-[15px] font-bold">{L("بانتظار المراجعة", "Awaiting review")}</h2>
        {loading && candidates.length === 0 ? (
          <PageState kind="loading" title={L("جارٍ التحميل…", "Loading…")} />
        ) : candidates.length === 0 && !error ? (
          <PageState
            kind="empty-first"
            title={L("لا حالات بانتظار المراجعة", "Nothing awaiting review")}
            body={L(
              "ابحث عن السجلات المكررة لملء القائمة.",
              "Search for duplicates to fill the queue."
            )}
            action={{
              label: detecting ? L("جارٍ البحث…", "Searching…") : L("البحث عن سجلات مكررة", "Search for duplicates"),
              onClick: detect,
            }}
          />
        ) : candidates.length === 0 ? null : (
          <>
            {loading && (
              <p role="status" className={`mb-3 text-[12px] ${MUTED}`}>
                {L("جارٍ تحديث القائمة…", "Updating the queue…")}
              </p>
            )}
            <ul className="space-y-3">
              {candidates.map((candidate) => {
                const survivorId = survivors[candidate.id] || candidate.customer_a.id;
                const reasons = candidate.evidence?.reasons || [];
                const busy = busyId === candidate.id;
                return (
                  <li
                    key={candidate.id}
                    className="min-w-0 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-4 py-3"
                  >
                    <div className="mb-3 flex flex-wrap items-center gap-2">
                      <GitMerge className={`h-4 w-4 ${MUTED}`} aria-hidden />
                      {reasons.length > 0 ? (
                        reasons.map((reason) => (
                          <StatusBadge key={reason} tone="action">
                            {REASONS[reason] ? L(REASONS[reason].ar, REASONS[reason].en) : reason}
                          </StatusBadge>
                        ))
                      ) : (
                        <StatusBadge tone="neutral">{L("تطابق محتمل", "Possible match")}</StatusBadge>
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
                      <DsButton loading={busy} onClick={() => resolve(candidate, "merged")}>
                        {L("دمج السجلين", "Merge records")}
                      </DsButton>
                      <DsButton variant="secondary" disabled={busy} onClick={() => resolve(candidate, "rejected")}>
                        {L("ليسا الشخص نفسه", "Not the same person")}
                      </DsButton>
                      <DsButton variant="ghost" disabled={busy} onClick={() => resolve(candidate, "dismissed")}>
                        {L("تجاهل الآن", "Dismiss for now")}
                      </DsButton>
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </Card>

      <Card aria-label={L("سجل الدمج", "Merge history")} className="min-w-0">
        <h2 className="mb-3 text-[15px] font-bold">{L("سجل الدمج", "Merge history")}</h2>
        {loading && events.length === 0 ? (
          <PageState kind="loading" title={L("جارٍ التحميل…", "Loading…")} />
        ) : events.length === 0 ? (
          error ? null : (
            <p className={`text-[13px] ${MUTED}`}>
              {L("لم يُنفَّذ أي دمج بعد.", "No merges executed yet.")}
            </p>
          )
        ) : (
          <ul className="space-y-2">
            {events.map((event) => (
              <li
                key={event.id}
                className="flex flex-wrap items-center gap-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-4 py-3"
              >
                <div className="min-w-0 flex-1 text-[13px]">
                  <span className="font-medium">
                    <bdi>{event.merged_away_name || L("عميل", "Customer")}</bdi>
                  </span>
                  {" ← "}
                  <span className="font-medium">
                    <bdi>{event.canonical_name || L("عميل", "Customer")}</bdi>
                  </span>{" "}
                  {event.undone_at && (
                    <StatusBadge tone="neutral">{L("تُراجع عنه", "Undone")}</StatusBadge>
                  )}
                </div>
                {event.reversible && confirmUndoId !== event.id && (
                  <DsButton
                    variant="secondary"
                    size="sm"
                    loading={busyId === event.id}
                    onClick={() => undo(event)}
                  >
                    {busyId !== event.id && <Undo2 className="h-4 w-4" aria-hidden />}
                    {L("التراجع عن الدمج", "Undo merge")}
                  </DsButton>
                )}
                {event.reversible && confirmUndoId === event.id && (
                  <span className="flex min-w-0 flex-wrap items-center gap-2">
                    <span role="alert" className="min-w-0 text-[13px] font-medium text-[var(--ds-danger)]">
                      {L(
                        `تنبيه: حدثت ${event.post_merge_payments || 0} حركة دفع و${event.post_merge_shipments || 0} شحنة بعد الدمج. التراجع يعيد الأرصدة كما كانت قبل الدمج ولا يلغي دفعًا أو شحنة حدثت فعلًا.`,
                        `Warning: ${event.post_merge_payments || 0} payment(s) and ${event.post_merge_shipments || 0} shipment(s) happened after the merge. Undo restores pre-merge balances; it does not cancel a payment or shipment that already happened.`
                      )}
                    </span>
                    <DsButton
                      variant="danger"
                      size="sm"
                      loading={busyId === event.id}
                      onClick={() => undo(event)}
                    >
                      {L("التراجع رغم ذلك", "Undo anyway")}
                    </DsButton>
                    <DsButton
                      variant="secondary"
                      size="sm"
                      onClick={() => setConfirmUndoId(null)}
                    >
                      {L("إلغاء", "Cancel")}
                    </DsButton>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
