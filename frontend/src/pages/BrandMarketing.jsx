import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

/**
 * Brand Marketing workspace (HAMED): independent full screen with embedded
 * chat. Activation is automatic; posts publish only after merchant
 * approval; edit returns to review; reject stops. When the backend flag
 * is off the API answers 404 and this page says so honestly.
 */

const btn =
  "min-h-12 rounded-lg px-4 py-2 text-sm focus-visible:outline-2 disabled:opacity-50";
const btnPrimary = `${btn} bg-black text-white`;
const btnGhost = `${btn} border`;

/** Decision / confirmation / clarification / provenance / status cards.
 * Decisions and confirmations execute only from these cards — free-text
 * approval in chat approves nothing. */
function Card({ card, busy, onDecide, onConfirm, onSelect, onNavigate }) {
  if (!card) return null;
  if (card.kind === "decision") {
    return (
      <article className="space-y-2 rounded-xl border-2 border-black/60 p-4" aria-label="كارت قرار">
        <h3 className="font-semibold">{card.title}</h3>
        {card.headline ? <p className="text-sm">{card.headline}</p> : null}
        <p className="text-xs opacity-70">نسخة رقم {card.revision} — {card.note}</p>
        <div className="flex flex-wrap gap-2">
          {card.actions.map((a) => (
            <button key={a.id} className={a.id === "approved" ? btnPrimary : btnGhost}
              disabled={busy} onClick={() => onDecide(card.spec_id, a.id)}>
              {a.label}
            </button>
          ))}
        </div>
      </article>
    );
  }
  if (card.kind === "confirmation") {
    return (
      <article className="space-y-2 rounded-xl border-2 border-amber-600/60 p-4" aria-label="كارت تأكيد">
        <h3 className="font-semibold">{card.title}</h3>
        {card.preview?.diff ? (
          <ul className="space-y-1 text-sm">
            {card.preview.diff.map((d, i) => (
              <li key={i}><bdi dir="ltr">{d.path}</bdi>: {String(d.before ?? "—")} ← {String(d.after ?? "—")}</li>
            ))}
          </ul>
        ) : null}
        {card.preview?.effect ? <p className="text-sm">{card.preview.effect}</p> : null}
        <p className="text-xs opacity-70">
          {card.note} التأكيد بينتهي {new Date(card.expires_at).toLocaleTimeString("ar-EG")}.
        </p>
        <button className={btnPrimary} disabled={busy}
          onClick={() => onConfirm(card.confirmation_token)}>أكّد التنفيذ</button>
      </article>
    );
  }
  if (card.kind === "clarification") {
    return (
      <article className="space-y-2 rounded-xl border p-4" aria-label="اختيار العنصر">
        <h3 className="font-semibold">{card.title}</h3>
        <p className="text-sm opacity-80">{card.reason}</p>
        <div className="flex flex-wrap gap-2">
          {(card.candidates || []).map((c) => (
            <button key={`${c.kind}-${c.id}`} className={btnGhost} disabled={busy}
              onClick={() => onSelect(c)}>{c.headline || c.title || c.id}</button>
          ))}
        </div>
      </article>
    );
  }
  if (card.kind === "provenance") {
    return (
      <article className="space-y-2 rounded-xl border p-4 text-sm" aria-label="مصدر العنصر">
        <h3 className="font-semibold">{card.title}</h3>
        {card.source ? (
          <p>المصدر: {card.source} — كتبه {card.authored_by}
            {card.backdrop_generated ? " — الخلفية مولّدة بالذكاء الاصطناعي" : ""}
            {card.product_image_locked ? " — صورة المنتج حقيقية ومقفولة" : ""}</p>
        ) : null}
        {card.facts_note ? <p className="opacity-80">{card.facts_note}</p> : null}
        {(card.revisions || []).map((r) => (
          <p key={r.revision} className="text-xs opacity-70">
            نسخة {r.revision} بواسطة {r.author}
            {r.changed_paths?.length ? ` — اتغيّر: ${r.changed_paths.join("، ")}` : ""}
          </p>
        ))}
        {card.approval ? (
          <p>الموافقة: {card.approval.live
            ? `سارية من ${card.approval.decided_by}` : "مش سارية على النسخة الحالية"}</p>
        ) : null}
      </article>
    );
  }
  if (card.kind === "status" || card.kind === "performance") {
    return (
      <article className="space-y-2 rounded-xl border p-4 text-sm" aria-label={card.title}>
        <h3 className="font-semibold">{card.title}</h3>
        {card.profile_status ? <p>حالة التسويق: {card.profile_status}</p> : null}
        {card.queue_count !== undefined ? <p>بوستات مستنية موافقتك: {card.queue_count}</p> : null}
        {card.publish_counts ? (
          <p>النشر: {Object.entries(card.publish_counts)
            .map(([k, v]) => `${k}: ${v}`).join(" — ") || "لسه مفيش نشر"}</p>
        ) : null}
        {card.unknown_note ? (
          <p className="rounded-lg border border-amber-600/60 p-2">{card.unknown_note}</p>
        ) : null}
        {card.scope ? <p className="text-xs opacity-70">{card.scope}</p> : null}
      </article>
    );
  }
  if (card.kind === "navigation") {
    return (
      <article className="space-y-2 rounded-xl border p-4 text-sm" aria-label="فتح شاشة">
        <h3 className="font-semibold">{card.title}</h3>
        {card.reason ? <p className="opacity-80">{card.reason}</p> : null}
        <button className={btnGhost} disabled={busy} onClick={() => onNavigate(card)}>
          افتح الشاشة
        </button>
      </article>
    );
  }
  if (["request", "result", "refusal"].includes(card.kind)) {
    return (
      <article className="space-y-1 rounded-xl border p-4 text-sm" aria-label={card.title}>
        <h3 className="font-semibold">{card.title}</h3>
        {card.note ? <p className="opacity-80">{card.note}</p> : null}
        {card.reason ? <p className="opacity-80">{card.reason}</p> : null}
        {card.navigation ? (
          <button className={btnGhost} disabled={busy}
            onClick={() => onNavigate(card.navigation)}>افتح الشاشة</button>
        ) : null}
      </article>
    );
  }
  if (card.kind === "element") {
    return (
      <p className="rounded-lg bg-black/5 p-2 text-xs">
        العنصر المحدد: {card.element?.headline || card.element?.id} — {card.element?.status}
      </p>
    );
  }
  return null;
}

export default function BrandMarketing() {
  const [data, setData] = useState(null);
  const [queue, setQueue] = useState([]);
  const [tab, setTab] = useState("approval");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [chat, setChat] = useState([]);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState(null);

  const load = useCallback(async () => {
    try {
      const workspace = await api("/marketing/workspace");
      setData(workspace);
      const q = await api("/marketing/workspace/queue?status=in_review");
      setQueue(q.items || []);
      setError("");
    } catch (e) {
      setError(
        e?.status === 404
          ? "تسويق البراند مش مفعّل لسه في البيئة دي."
          : "حصلت مشكلة واحنا بنحمّل مساحة التسويق، جرّب تاني.",
      );
    }
  }, []);

  useEffect(() => {
    // Deep link from the assistant / navigation card:
    // /brand-marketing?tab=week&selected_kind=spec&selected_id=...
    const params = new URLSearchParams(window.location.search);
    const wantedTab = params.get("tab");
    if (["approval", "week", "studio", "chat"].includes(wantedTab)) setTab(wantedTab);
    const kind = params.get("selected_kind");
    const id = params.get("selected_id");
    if (kind && id) setSelected({ kind, id });
    load();
  }, [load]);

  const act = async (fn) => {
    setBusy(true);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e?.message || "العملية ما كملتش، جرّب تاني.");
    } finally {
      setBusy(false);
    }
  };

  const decide = (specId, decision) =>
    act(() =>
      api(`/marketing/workspace/posts/${specId}/decision`, {
        method: "POST",
        body: { decision },
      }),
    );

  const confirm = (token) =>
    act(async () => {
      const result = await api("/marketing/control/confirm", {
        method: "POST",
        body: { confirmation_token: token },
      });
      setChat((c) => [...c, { role: "assistant", body: result.title, cards: [result] }]);
    });

  const navigate = (card) => {
    if (card.tab && card.tab !== "overview") setTab(card.tab);
    if (card.selected) setSelected(card.selected);
  };

  const selectCandidate = (candidate) => {
    setSelected({
      kind: candidate.kind,
      id: candidate.id,
      revision: candidate.revision,
      spec_hash: candidate.spec_hash,
    });
    setTab("chat");
  };

  const sendChat = async (intent = null, textOverride = null) => {
    const text = (textOverride ?? message).trim();
    if (!text && !intent) return;
    setMessage("");
    if (text) setChat((c) => [...c, { role: "merchant", body: text }]);
    try {
      const reply = await api("/marketing/workspace/chat", {
        method: "POST",
        body: {
          message: text || intent,
          intent,
          // The chat knows the screen + selected element; the server
          // resolves them tenant-scoped and clarifies when ambiguous.
          context: { screen: tab, selected },
        },
      });
      setChat((c) => [
        ...c,
        { role: "assistant", body: reply.body, cards: reply.cards || [] },
      ]);
      await load();
    } catch (e) {
      setChat((c) => [
        ...c,
        { role: "assistant", body: "مش قادر أرد دلوقتي، جرّب تاني بعد شوية." },
      ]);
    }
  };

  if (error && !data) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl p-6">
        <h1 className="text-2xl font-bold">تسويق البراند</h1>
        <p className="mt-4 rounded-xl border p-4">{error}</p>
      </main>
    );
  }
  if (!data) {
    return (
      <main dir="rtl" className="mx-auto max-w-3xl p-6">
        <p>بنجهز مساحة التسويق…</p>
      </main>
    );
  }

  const profile = data.profile;
  const plan = data.week_plan;
  const tabs = [
    ["approval", `الموافقة (${data.queue_count})`],
    ["week", "خطة الأسبوع"],
    ["studio", "الاستوديو"],
    ["chat", "الشات"],
  ];

  return (
    <main dir="rtl" className="mx-auto max-w-6xl space-y-4 p-4 sm:p-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">تسويق البراند</h1>
          <p className="text-sm opacity-70">
            {profile
              ? `${profile.store_name || "محلك"} — الحالة: ${profile.status}`
              : "لسه ما اتفعّلش"}
          </p>
        </div>
        <div className="flex gap-2">
          {!profile || profile.status === "inactive" ? (
            <button
              className="rounded-lg bg-black px-4 py-2 text-white disabled:opacity-50"
              disabled={busy}
              onClick={() =>
                act(() => api("/marketing/workspace/activate", { method: "POST" }))
              }
            >
              فعّل التسويق
            </button>
          ) : profile.status === "paused" ? (
            <button
              className="rounded-lg border px-4 py-2 disabled:opacity-50"
              disabled={busy}
              onClick={() =>
                act(() => api("/marketing/workspace/resume", { method: "POST" }))
              }
            >
              كمّل التسويق
            </button>
          ) : (
            <button
              className="rounded-lg border px-4 py-2 disabled:opacity-50"
              disabled={busy}
              onClick={() =>
                act(() => api("/marketing/workspace/pause", { method: "POST" }))
              }
            >
              وقّف مؤقتا
            </button>
          )}
        </div>
      </header>

      {error ? <p className="rounded-xl border p-3 text-sm">{error}</p> : null}
      {profile?.profile?.empty_catalog ? (
        <p className="rounded-xl border p-3 text-sm">
          الكتالوج فاضي لسه، فمش هنخترع منتجات. ضيف منتجات بصور وأسعار وهنجهز
          الأفكار والبوستات للمراجعة.
        </p>
      ) : null}
      {profile?.profile?.no_page_connected ? (
        <p className="rounded-xl border p-3 text-sm">
          مفيش صفحة مربوطة لسه. هنجهز المحتوى للمراجعة، والنشر هيستنى ربط
          الصفحة وموافقتك.
        </p>
      ) : null}

      <nav className="flex flex-wrap gap-2" aria-label="أقسام التسويق">
        {tabs.map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            aria-pressed={tab === id}
            className={`min-h-12 rounded-full px-4 py-2 text-sm ${
              tab === id ? "bg-black text-white" : "border"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {tab === "approval" && (
        <section className="space-y-3">
          {queue.length === 0 ? (
            <p className="rounded-xl border p-4">مفيش بوستات مستنية موافقتك دلوقتي.</p>
          ) : (
            queue.map((post) => (
              <article key={post.spec_id} className="space-y-2 rounded-xl border p-4">
                <h2 className="font-semibold">
                  {post.spec?.copy?.headline || post.spec_id}
                </h2>
                <p className="whitespace-pre-line text-sm opacity-80">
                  {post.spec?.copy?.body || ""}
                </p>
                <p className="text-xs opacity-60">
                  مراجعة رقم {post.revision} — النشر بعد موافقتك بس، وأي تعديل
                  بيرجع للمراجعة.
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    className="rounded-lg bg-black px-4 py-2 text-white disabled:opacity-50"
                    disabled={busy}
                    onClick={() => decide(post.spec_id, "approved")}
                  >
                    أوافق
                  </button>
                  <button
                    className="rounded-lg border px-4 py-2 disabled:opacity-50"
                    disabled={busy}
                    onClick={() => decide(post.spec_id, "changes_requested")}
                  >
                    عدّل وارجع لي
                  </button>
                  <button
                    className="rounded-lg border px-4 py-2 disabled:opacity-50"
                    disabled={busy}
                    onClick={() => decide(post.spec_id, "rejected")}
                  >
                    ارفض ووقّف
                  </button>
                  <button
                    className="rounded-lg border px-4 py-2 disabled:opacity-50"
                    disabled={busy}
                    onClick={() =>
                      selectCandidate({
                        kind: "spec",
                        id: post.spec_id,
                        revision: post.revision,
                        spec_hash: post.spec_hash,
                      })
                    }
                  >
                    اتكلم عن البوست ده
                  </button>
                </div>
              </article>
            ))
          )}
        </section>
      )}

      {tab === "week" && (
        <section className="space-y-3">
          <button
            className="rounded-lg bg-black px-4 py-2 text-white disabled:opacity-50"
            disabled={busy || !profile}
            onClick={() =>
              act(() => api("/marketing/workspace/week-plan", { method: "POST" }))
            }
          >
            جهّز خطة الأسبوع
          </button>
          {!plan ? (
            <p className="rounded-xl border p-4">لسه مفيش خطة أسبوع.</p>
          ) : (
            <>
              <p className="text-sm opacity-70">
                أسبوع يبدأ {new Date(plan.week_start).toLocaleDateString("ar-EG")} —
                الحالة: {plan.status}
              </p>
              {plan.items.length === 0 ? (
                <p className="rounded-xl border p-4">
                  الخطة فاضية عشان مفيش منتجات جاهزة للتسويق لسه.
                </p>
              ) : (
                <ul className="space-y-2">
                  {plan.items.map((item) => (
                    <li key={item.id} className="rounded-xl border p-3 text-sm">
                      {new Date(item.scheduled_at).toLocaleString("ar-EG")} —{" "}
                      {item.channel} — {item.status}
                      {item.note ? ` — ${item.note}` : ""}
                    </li>
                  ))}
                </ul>
              )}
              {plan.status === "in_review" && (
                <div className="flex gap-2">
                  <button
                    className="rounded-lg bg-black px-4 py-2 text-white disabled:opacity-50"
                    disabled={busy}
                    onClick={() =>
                      act(() =>
                        api(`/marketing/workspace/week-plan/${plan.id}/decision`, {
                          method: "POST",
                          body: { decision: "approved" },
                        }),
                      )
                    }
                  >
                    أوافق على الأسبوع
                  </button>
                  <button
                    className="rounded-lg border px-4 py-2 disabled:opacity-50"
                    disabled={busy}
                    onClick={() =>
                      act(() =>
                        api(`/marketing/workspace/week-plan/${plan.id}/decision`, {
                          method: "POST",
                          body: { decision: "rejected" },
                        }),
                      )
                    }
                  >
                    ارفض الخطة
                  </button>
                </div>
              )}
            </>
          )}
        </section>
      )}

      {tab === "studio" && (
        <section className="rounded-xl border p-4 text-sm">
          الاستوديو بيجهز صورة المنتج الحقيقية مقفولة زي ما هي، والخلفية بس هي
          اللي ممكن تتولد. السعر والتوفر بييجوا من الكتالوج وقت التجهيز
          والموافقة والنشر، فلو اتغيروا البوست بيرجع لمراجعتك.
        </section>
      )}

      {tab === "chat" && (
        <section className="space-y-3">
          {selected ? (
            <p className="rounded-lg bg-black/5 p-2 text-sm">
              بتتكلم عن: {selected.kind} — <bdi>{selected.id}</bdi>
              <button className="ms-2 underline" onClick={() => setSelected(null)}>
                إلغاء التحديد
              </button>
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2" aria-label="إجراءات سريعة">
            {[
              ["view_status", "ايه الحالة؟"],
              ["view_performance", "الأداء"],
              ["explain_provenance", "ده جه منين؟"],
              ["request_post", "جهّز بوست"],
              ["request_campaign", "جهّز حملة"],
              ["request_week", "خطة الأسبوع"],
            ].map(([intent, label]) => (
              <button
                key={intent}
                className={`${btnGhost} rounded-full`}
                disabled={busy}
                onClick={() => sendChat(intent, label)}
              >
                {label}
              </button>
            ))}
          </div>
          <div
            className="min-h-40 space-y-3 rounded-xl border p-4"
            aria-live="polite"
            aria-label="محادثة التسويق"
          >
            {chat.length === 0 ? (
              <p className="text-sm opacity-70">
                اطلب فكرة أو بوست، وهيتجهز للمراجعة. الشات ما بينشرش ولا
                بيوافق بدالك، والموافقة من كارت القرار بس.
              </p>
            ) : (
              chat.map((m, i) => (
                <div key={i} className="space-y-2">
                  <p
                    className={`whitespace-pre-line rounded-lg p-2 text-sm ${
                      m.role === "merchant" ? "bg-black/5" : "border"
                    }`}
                  >
                    {m.body}
                  </p>
                  {(m.cards || []).map((card, j) => (
                    <Card
                      key={j}
                      card={card}
                      busy={busy}
                      onDecide={decide}
                      onConfirm={confirm}
                      onSelect={selectCandidate}
                      onNavigate={navigate}
                    />
                  ))}
                </div>
              ))
            )}
          </div>
          <div className="flex gap-2">
            <input
              className="min-h-12 min-w-0 flex-1 rounded-lg border px-3 py-2"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && sendChat()}
              placeholder="اكتب طلبك للتسويق…"
              aria-label="رسالة لشات التسويق"
              dir="auto"
            />
            <button className={btnPrimary} onClick={() => sendChat()}>
              ابعت
            </button>
          </div>
        </section>
      )}
    </main>
    );
  }
