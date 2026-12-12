import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

/**
 * Brand Marketing workspace (HAMED): independent full screen with embedded
 * chat. Activation is automatic; posts publish only after merchant
 * approval; edit returns to review; reject stops. When the backend flag
 * is off the API answers 404 and this page says so honestly.
 */
export default function BrandMarketing() {
  const [data, setData] = useState(null);
  const [queue, setQueue] = useState([]);
  const [tab, setTab] = useState("approval");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [chat, setChat] = useState([]);
  const [message, setMessage] = useState("");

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

  const sendChat = async () => {
    const text = message.trim();
    if (!text) return;
    setMessage("");
    setChat((c) => [...c, { role: "merchant", body: text }]);
    try {
      const reply = await api("/marketing/workspace/chat", {
        method: "POST",
        body: { message: text },
      });
      setChat((c) => [...c, { role: "assistant", body: reply.body }]);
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
            className={`rounded-full px-4 py-2 text-sm ${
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
          <div className="min-h-40 space-y-2 rounded-xl border p-4">
            {chat.length === 0 ? (
              <p className="text-sm opacity-70">
                اطلب فكرة أو بوست، وهيتجهز للمراجعة. الشات ما بينشرش ولا
                بيوافق بدالك.
              </p>
            ) : (
              chat.map((m, i) => (
                <p
                  key={i}
                  className={`whitespace-pre-line rounded-lg p-2 text-sm ${
                    m.role === "merchant" ? "bg-black/5" : "border"
                  }`}
                >
                  {m.body}
                </p>
              ))
            )}
          </div>
          <div className="flex gap-2">
            <input
              className="min-w-0 flex-1 rounded-lg border px-3 py-2"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && sendChat()}
              placeholder="اكتب طلبك للتسويق…"
              aria-label="رسالة لشات التسويق"
            />
            <button
              className="rounded-lg bg-black px-4 py-2 text-white"
              onClick={sendChat}
            >
              ابعت
            </button>
          </div>
        </section>
      )}
    </main>
  );
}
