import React from "react";
import { bm, useBmLang } from "../i18n";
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
  const lang = useBmLang();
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
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  const decide = (post, decision) => {
    if (decision === "changes_requested" && !(reasons[post.spec_id] || "").trim()) {
      setError(bm(lang, "اكتب سبب التعديل أولًا ليُجهَّز بصورة صحيحة.", "Write the reason for the change first so it can be prepared properly."));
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
      setError(bm(lang, "اختر حسابًا مرتبطًا وموعدًا للجدولة أولًا.", "Choose a connected account and a time to schedule first."));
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
    <Page title={bm(lang, "مراجعة المحتوى", "Content review")} subtitle={bm(lang, "كل منشور بمعاينته الكاملة قبل أي خطوة — الموافقة من هنا فقط.", "Every post with its full preview before any step — approval happens only here.")}>
      <ShadowNote mode={mode} />
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}

      <DataState
        state={queue.state === "ready" && posts.length === 0 ? "empty" : queue.state}
        error={queue.error}
        onRetry={queue.reload}
        emptyText={bm(lang, "لا توجد منشورات بانتظار موافقتك الآن. بمجرد تجهيز منشور سيظهر هنا.", "No posts are awaiting your approval now. Once a post is prepared, it appears here.")}
        emptyCta={<Link className={btnGhost} to="/brand-marketing/chat">{bm(lang, "طلب منشور من المحادثة", "Request a post from the chat")}</Link>}
      >
        <div className="space-y-3">
          {posts.map((post) => {
            const p = post.preview || {};
            const headline = p.headline || post.spec?.copy?.headline || bm(lang, "منشور دون عنوان", "Untitled post");
            return (
              <article key={post.spec_id} className={cardCls} aria-label={bm(lang, `مراجعة: ${headline}`, `Review: ${headline}`)}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="min-w-0 flex-1 font-semibold text-foreground" dir="auto">{headline}</h2>
                  <Pill tone="warn">{ar(post.status, lang)}</Pill>
                  <span className="text-xs text-muted-foreground">{bm(lang, "نسخة", "Version")} <bdi>{post.revision}</bdi></span>
                </div>
                {(p.targets || []).map((t) => (
                  <div key={t.channel} className="space-y-2">
                    <p className="text-sm text-muted-foreground">
                      {channelAr(t.channel, lang)} —{" "}
                      {t.account_connected ? (
                        <span dir="auto">{t.account_name || bm(lang, "حساب مرتبط", "Connected account")}</span>
                      ) : bm(lang, "غير مرتبط", "Not connected")}
                      {" "}— {formatAr(t.media_format, lang) || bm(lang, "شكل المحتوى غير معروف", "Unknown content format")}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {(t.images || []).map((img, i) =>
                        img.storage_ref ? (
                          <img key={i} src={img.storage_ref} alt={bm(lang, `صورة المنشور ${i + 1}`, `Post image ${i + 1}`)}
                            className="h-40 w-auto rounded-xl border border-border object-contain" />
                        ) : (
                          <p key={i} className="rounded-xl border border-border p-3 text-xs text-muted-foreground">{bm(lang, "لم تُصيَّر الصورة بعد", "The image has not been rendered yet")}</p>
                        ),
                      )}
                      {(t.images || []).length === 0 ? (
                        <p className="rounded-xl border border-border p-3 text-xs text-muted-foreground">{bm(lang, "لا توجد بعد صورة مُصيَّرة لهذا المنشور", "There is no rendered image for this post yet")}</p>
                      ) : null}
                    </div>
                  </div>
                ))}
                {p.caption ? (
                  <p className="whitespace-pre-line rounded-xl bg-surface p-3 text-sm text-foreground" dir="auto">{p.caption}</p>
                ) : null}
                <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
                  <div><dt className="text-muted-foreground">{bm(lang, "المنتج", "Product")}</dt><dd dir="auto">{p.product_title || "—"}</dd></div>
                  <div><dt className="text-muted-foreground">{bm(lang, "السعر", "Price")}</dt><dd><bdi>{p.price ?? bm(lang, "غير معروف", "Unknown")}</bdi> {p.currency || ""}</dd></div>
                  <div><dt className="text-muted-foreground">{bm(lang, "المخزون", "Stock")}</dt>
                    <dd>{ar(p.availability, lang)}{p.stock_count != null ? <> — <bdi>{p.stock_count}</bdi> {bm(lang, "قطعة", "pieces")}</> : null}</dd></div>
                  <div><dt className="text-muted-foreground">{bm(lang, "الموعد المقترح", "Proposed time")}</dt><dd>{fmtDate(p.scheduled_at, lang)}</dd></div>
                  <div><dt className="text-muted-foreground">{bm(lang, "دعوة الإجراء", "Call to action")}</dt><dd dir="auto">{p.cta || "—"}</dd></div>
                </dl>
                {p.backdrop_generated ? (
                  <p className="text-xs text-muted-foreground">{bm(lang, "الخلفية مولّدة بالذكاء الاصطناعي، وصورة المنتج حقيقية ومثبّتة.", "The backdrop is AI-generated; the product image is real and fixed.")}</p>
                ) : null}
                {(p.missing || []).length ? (
                  <p className="rounded-xl border border-warning/40 bg-warning/10 p-2 text-sm">
{bm(lang, "ينقص قبل النشر:", "Missing before publishing:")} {p.missing.map((m) => ({
                      image: bm(lang, "صورة مصيّرة", "Rendered image"), price: bm(lang, "سعر معروف", "Known price"),
                      account: bm(lang, "حساب مرتبط", "Connected account"), scheduled_at: bm(lang, "موعد مجدول", "Scheduled time"),
                    }[m] || bm(lang, "عنصر ناقص", "Missing item"))).join(bm(lang, "، ", ", "))}.
                  </p>
                ) : null}
                <label className="block text-sm">
{bm(lang, "سبب التعديل (مطلوب إن طلبت تعديلًا)", "Reason for the change (required if you request a change)")}
<input className={inputCls} dir="auto"
                    value={reasons[post.spec_id] || ""}
                    onChange={(e) => setReasons((r) => ({ ...r, [post.spec_id]: e.target.value }))}
                    placeholder={bm(lang, "مثالًا: غيّر العنوان واجعله أقصر", "e.g. change the headline and make it shorter")} />
                </label>
                {confirming === post.spec_id ? (
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-destructive/50 p-3 text-sm" role="alert">
                    <p>{bm(lang, "هل أنت متأكد أنك سترفض هذا المنشور وتوقفه؟", "Are you sure you want to reject this post and stop it?")}</p>
                    <button type="button" className={btnPrimary} disabled={busy}
                      onClick={() => decide(post, "rejected")}>{bm(lang, "نعم، ارفض وأوقف", "Yes, reject and stop")}</button>
                    <button type="button" className={btnGhost} onClick={() => setConfirming(null)}>{bm(lang, "لا، عودة", "No, go back")}</button>
                  </div>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={btnPrimary} disabled={busy}
                    onClick={() => decide(post, "approved")}>{bm(lang, "أوافق على هذه المعاينة", "I approve this preview")}</button>
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => decide(post, "changes_requested")}>{bm(lang, "عدّل وارجع إليّ", "Change it and come back to me")}</button>
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => decide(post, "rejected")}>{bm(lang, "ارفض ووقّف", "Reject and stop")}</button>
                  <button type="button" className={btnGhost} disabled={busy}
                    onClick={() => onTalkAbout?.({
                      kind: "spec", id: post.spec_id, label: headline,
                      revision: post.revision, spec_hash: post.spec_hash,
                    })}>
{bm(lang, "الحديث عن هذا المنشور", "Talk about this post")}
</button>
                </div>
                {/* Shadow is warned once at the top of the page
                    (ShadowNote); repeating it under every post is
                    the duplication the live review flagged. */}
                {mode === "on" ? (
                  <p className="text-xs text-muted-foreground">
{bm(lang, "النشر بعد موافقتك على هذه المعاينة فقط، وأي تعديل يعود إلى المراجعة.", "Publishing happens only after your approval of this preview; any change returns to review.")}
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
{bm(lang, "جارٍ تحميل المنشورات المعتمدة…", "Loading approved posts…")}
</p>
      ) : approved.state === "error" ? (
        <div className="flex flex-wrap items-center gap-3 py-2 text-sm" role="alert">
          <p className="text-destructive">{approved.error || bm(lang, "تعذّر تحميل المنشورات المعتمدة.", "Could not load approved posts.")}</p>
          <button type="button" className={btnGhost} onClick={approved.reload}>{bm(lang, "حاول مرة أخرى", "Try again")}</button>
        </div>
      ) : null}

      {approvedPosts.length > 0 ? (
        <section className="space-y-3" aria-label={bm(lang, "منشورات معتمدة بانتظار الجدولة", "Approved posts awaiting scheduling")}>
          <h2 className="text-[15px] font-semibold text-foreground">{bm(lang, "معتمدة وبانتظار الجدولة", "Approved, awaiting scheduling")}</h2>
          {approvedPosts.map((post) => {
            const p = post.preview || {};
            const targets = (p.targets || []).filter((t) => t.account_connected);
            const form = forms[post.spec_id] || {};
            return (
              <article key={post.spec_id} className={cardCls}>
                <h3 className="font-semibold text-foreground" dir="auto">{p.headline || bm(lang, "منشور معتمد", "approved posts")}</h3>
                <p className="text-sm text-muted-foreground">
                  {ar(post.status, lang)} {bm(lang, "— نسخة", "— version")} <bdi>{post.revision}</bdi>
                  {p.scheduled_at ? <> {bm(lang, "— الموعد المقترح", "— Proposed time")} {fmtDate(p.scheduled_at, lang)}</> : null}
                </p>
                {targets.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
{bm(lang, "لا يوجد حساب مرتبط لهذا المنشور.", "There is no connected account for this post.")}{" "}
                    <Link className="underline" to="/settings/channels">{bm(lang, "اربط صفحة", "Connect a page")}</Link>
                  </p>
                ) : (
                  <div className="flex flex-wrap items-end gap-2">
                    <label className="block text-sm">{bm(lang, "القناة والحساب", "Channel and account")}
<select className={inputCls} value={form.target || "0"}
                        onChange={(e) => setForms((f) => ({ ...f, [post.spec_id]: { ...form, target: e.target.value } }))}>
                        {targets.map((t, i) => (
                          <option key={`${t.channel}-${i}`} value={i}>
                            {channelAr(t.channel, lang)} — {t.account_name || bm(lang, "حساب مرتبط", "Connected account")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block text-sm">{bm(lang, "موعد النشر", "Publishing time")}
<input type="datetime-local" className={inputCls}
                        value={form.when || (p.scheduled_at || "").slice(0, 16)}
                        onChange={(e) => setForms((f) => ({ ...f, [post.spec_id]: { ...form, when: e.target.value } }))} />
                    </label>
                    <button type="button" className={btnPrimary}
                      disabled={busy || mode !== "on"}
                      onClick={() => schedule(post)}>
{bm(lang, "جدولة المنشور", "Schedule the post")}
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
