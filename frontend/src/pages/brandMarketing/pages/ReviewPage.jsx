import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import {
  DataState, Page, Pill, ShadowNote, ar, btnGhost, btnPrimary, cardCls,
  channelAr, errorAr, fmtDate, formatAr, inputCls, useMarketingData,
} from "../shared";

/**
 * مراجعة المحتوى — merchant decision page. Approval is of the full
 * preview only; any edit returns the post here. In shadow mode the
 * approval is recorded and scheduling stays honestly disabled.
 */
export default function ReviewPage({ workspace, enabled, onActivity, onTalkAbout }) {
  const mode = workspace?.mode;
  const queue = useMarketingData("/marketing/workspace/queue?status=in_review", { enabled });
  const approved = useMarketingData("/marketing/workspace/queue?status=approved", { enabled });
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [reasons, setReasons] = React.useState({});
  const [confirming, setConfirming] = React.useState(null);
  const [forms, setForms] = React.useState({});

  const refresh = async () => {
    await Promise.all([queue.reload(), approved.reload()]);
    onActivity?.();
  };

  const act = async (fn) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  const decide = (post, decision) => {
    if (decision === "changes_requested" && !(reasons[post.spec_id] || "").trim()) {
      setError("اكتب سبب التعديل أولًا ليُجهَّز صحيحًا.");
      return;
    }
    if (decision === "rejected" && confirming !== post.spec_id) {
      setConfirming(post.spec_id);
      return;
    }
    setConfirming(null);
    act(() =>
      api(`/marketing/workspace/posts/${post.spec_id}/decision`, {
        method: "POST",
        body: {
          decision,
          reason: reasons[post.spec_id] || null,
          // Bound to the preview on screen; a post edited since this
          // page loaded refuses instead of deciding unseen bytes.
          expected_revision: post.revision,
          expected_spec_hash: post.spec_hash,
        },
      }),
    );
  };

  const schedule = (post) => {
    const form = forms[post.spec_id] || {};
    const targets = (post.preview?.targets || []).filter((t) => t.account_connected);
    const target = targets[Number(form.target || 0)] || targets[0];
    const when = form.when || (post.preview?.scheduled_at || "").slice(0, 16);
    if (!target || !when) {
      setError("اختر حسابًا مربوطًا وموعدًا للجدولة أولًا.");
      return;
    }
    act(() =>
      api(`/marketing/workspace/posts/${post.spec_id}/schedule`, {
        method: "POST",
        body: {
          platform: target.channel,
          account_id: target.account_id,
          scheduled_at: new Date(when).toISOString(),
        },
      }),
    );
  };

  const posts = queue.data?.items || [];
  const approvedPosts = approved.data?.items || [];

  return (
    <Page title="مراجعة المحتوى" subtitle="كل منشور بمعاينته الكاملة قبل أي خطوة — الموافقة من هنا بس.">
      <ShadowNote mode={mode} />
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}

      <DataState
        state={queue.state === "ready" && posts.length === 0 ? "empty" : queue.state}
        error={queue.error}
        onRetry={queue.reload}
        emptyText="لا توجد منشورات تنتظر موافقتك الآن. بمجرد تجهيز منشور سيظهر هنا."
        emptyCta={<Link className={btnGhost} to="/brand-marketing/chat">اطلب منشور من المحادثة</Link>}
      >
        <div className="space-y-3">
          {posts.map((post) => {
            const p = post.preview || {};
            const headline = p.headline || post.spec?.copy?.headline || "منشور من غير عنوان";
            return (
              <article key={post.spec_id} className={cardCls} aria-label={`مراجعة: ${headline}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="min-w-0 flex-1 font-semibold text-foreground" dir="auto">{headline}</h2>
                  <Pill tone="warn">{ar(post.status)}</Pill>
                  <span className="text-xs text-muted-foreground">نسخة <bdi>{post.revision}</bdi></span>
                </div>
                {(p.targets || []).map((t) => (
                  <div key={t.channel} className="space-y-2">
                    <p className="text-sm text-muted-foreground">
                      {channelAr(t.channel)} —{" "}
                      {t.account_connected ? (
                        <span dir="auto">{t.account_name || "حساب مربوط"}</span>
                      ) : "غير مربوط"}
                      {" "}— {formatAr(t.media_format) || "شكل المحتوى غير معروف"}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {(t.images || []).map((img, i) =>
                        img.storage_ref ? (
                          <img key={i} src={img.storage_ref} alt={`صورة المنشور ${i + 1}`}
                            className="h-40 w-auto rounded-xl border border-border object-contain" />
                        ) : (
                          <p key={i} className="rounded-xl border border-border p-3 text-xs text-muted-foreground">الصورة بعد ما اتصيّرتش</p>
                        ),
                      )}
                      {(t.images || []).length === 0 ? (
                        <p className="rounded-xl border border-border p-3 text-xs text-muted-foreground">لا يوجد صورة مصيّرة للمنشور هذا</p>
                      ) : null}
                    </div>
                  </div>
                ))}
                {p.caption ? (
                  <p className="whitespace-pre-line rounded-xl bg-surface p-3 text-sm text-foreground" dir="auto">{p.caption}</p>
                ) : null}
                <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
                  <div><dt className="text-muted-foreground">المنتج</dt><dd dir="auto">{p.product_title || "—"}</dd></div>
                  <div><dt className="text-muted-foreground">السعر</dt><dd><bdi>{p.price ?? "غير معروف"}</bdi> {p.currency || ""}</dd></div>
                  <div><dt className="text-muted-foreground">المخزون</dt>
                    <dd>{ar(p.availability)}{p.stock_count != null ? <> — <bdi>{p.stock_count}</bdi> قطعة</> : null}</dd></div>
                  <div><dt className="text-muted-foreground">الموعد المقترح</dt><dd>{fmtDate(p.scheduled_at)}</dd></div>
                  <div><dt className="text-muted-foreground">دعوة الإجراء</dt><dd dir="auto">{p.cta || "—"}</dd></div>
                </dl>
                {p.backdrop_generated ? (
                  <p className="text-xs text-muted-foreground">الخلفية مولّدة بالذكاء الاصطناعي، وصورة المنتج حقيقية ومقفولة.</p>
                ) : null}
                {(p.missing || []).length ? (
                  <p className="rounded-xl border border-warning/40 bg-warning/10 p-2 text-sm">
                    ناقص قبل النشر: {p.missing.map((m) => ({
                      image: "صورة مصيّرة", price: "سعر معروف",
                      account: "حساب مربوط", scheduled_at: "موعد مجدول",
                    }[m] || "عنصر ناقص")).join("، ")}.
                  </p>
                ) : null}
                <label className="block text-sm">
                  سبب التعديل (لازم لو طلبت تعديل)
                  <input className={inputCls} dir="auto"
                    value={reasons[post.spec_id] || ""}
                    onChange={(e) => setReasons((r) => ({ ...r, [post.spec_id]: e.target.value }))}
                    placeholder="مثلا: غيّر العنوان وخلّيه أقصر" />
                </label>
                {confirming === post.spec_id ? (
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-destructive/50 p-3 text-sm" role="alert">
                    <p>متأكد إنك هترفض المنشور هذا وتوقّفه؟</p>
                    <button type="button" className={btnPrimary} disabled={busy}
                      onClick={() => decide(post, "rejected")}>أيوه، ارفض ووقّف</button>
                    <button type="button" className={btnGhost} onClick={() => setConfirming(null)}>لا، عد</button>
                  </div>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={btnPrimary} disabled={busy}
                    onClick={() => decide(post, "approved")}>أوافق على المعاينة هذه</button>
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => decide(post, "changes_requested")}>عدّل وعد إليّ</button>
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => decide(post, "rejected")}>ارفض ووقّف</button>
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => onTalkAbout?.({
                      kind: "spec", id: post.spec_id, label: headline,
                      revision: post.revision, spec_hash: post.spec_hash,
                    })}>
                    اتكلم عن المنشور هذا
                  </button>
                </div>
                {/* Shadow is warned once at the top of the page
                    (ShadowNote); repeating it under every post is
                    the duplication the live review flagged. */}
                {mode === "on" ? (
                  <p className="text-xs text-muted-foreground">
                    النشر بعد موافقتك على هذه المعاينة فقط، وأي تعديل يعود إلى المراجعة.
                  </p>
                ) : null}
              </article>
            );
          })}
        </div>
      </DataState>

      {/* The approved list loads separately: its loading/error must
          be visible instead of the page implying nothing is approved
          while the request is still in flight or failed. */}
      {approved.state === "loading" ? (
        <p className="py-2 text-sm text-muted-foreground" aria-live="polite">
          جارٍ تحميل المنشورات المعتمدة…
        </p>
      ) : approved.state === "error" ? (
        <div className="flex flex-wrap items-center gap-3 py-2 text-sm" role="alert">
          <p className="text-destructive">{approved.error || "تعذّر تحميل المنشورات المعتمدة."}</p>
          <button type="button" className={btnGhost} onClick={approved.reload}>حاول مرة أخرى</button>
        </div>
      ) : null}

      {approvedPosts.length > 0 ? (
        <section className="space-y-3" aria-label="منشورات معتمدة مستنية الجدولة">
          <h2 className="text-[15px] font-semibold text-foreground">معتمدة ومستنية الجدولة</h2>
          {approvedPosts.map((post) => {
            const p = post.preview || {};
            const targets = (p.targets || []).filter((t) => t.account_connected);
            const form = forms[post.spec_id] || {};
            return (
              <article key={post.spec_id} className={cardCls}>
                <h3 className="font-semibold text-foreground" dir="auto">{p.headline || "منشور معتمد"}</h3>
                <p className="text-sm text-muted-foreground">
                  {ar(post.status)} — نسخة <bdi>{post.revision}</bdi>
                  {p.scheduled_at ? <> — الموعد المقترح {fmtDate(p.scheduled_at)}</> : null}
                </p>
                {targets.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    لا يوجد حساب مربوط للمنشور هذا.{" "}
                    <Link className="underline" to="/settings/channels">اربط صفحة</Link>
                  </p>
                ) : (
                  <div className="flex flex-wrap items-end gap-2">
                    <label className="block text-sm">القناة والحساب
                      <select className={inputCls} value={form.target || "0"}
                        onChange={(e) => setForms((f) => ({ ...f, [post.spec_id]: { ...form, target: e.target.value } }))}>
                        {targets.map((t, i) => (
                          <option key={`${t.channel}-${i}`} value={i}>
                            {channelAr(t.channel)} — {t.account_name || "حساب مربوط"}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block text-sm">موعد النشر
                      <input type="datetime-local" className={inputCls}
                        value={form.when || (p.scheduled_at || "").slice(0, 16)}
                        onChange={(e) => setForms((f) => ({ ...f, [post.spec_id]: { ...form, when: e.target.value } }))} />
                    </label>
                    <button type="button" className={btnPrimary}
                      disabled={busy || mode !== "on"}
                      onClick={() => schedule(post)}>
                      جدول المنشور
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </section>
      ) : null}
    </Page>
  );
}
