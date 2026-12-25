import React, { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FB } from "@/components/facebook/fbTheme";
import {
  addAlbumPhoto,
  createAlbum,
  createLiveVideo,
  endLiveVideo,
  fetchAlbums,
  fetchBlocked,
  fetchCallToActions,
  fetchEditablePageFields,
  fetchLiveVideos,
  fetchPageRoles,
  fetchPageSettings,
  fetchTaggedPosts,
  fetchVisitorPosts,
  setBlocked,
  setCoverPhoto,
  setProfilePicture,
  updatePageFields,
} from "@/lib/facebookApi";

/**
 * Page management, grouped the way Facebook groups it — details, photos,
 * live, people, activity — instead of one raw form. Every control here is a
 * capability the API really has; read-only facts (roles, settings, the call
 * to action) are shown as facts, never as boxes that cannot save. A tab only
 * fetches its own lists when it is opened.
 */

const DAYS = [
  ["mon", "الاثنين", "Monday"], ["tue", "الثلاثاء", "Tuesday"], ["wed", "الأربعاء", "Wednesday"],
  ["thu", "الخميس", "Thursday"], ["fri", "الجمعة", "Friday"], ["sat", "السبت", "Saturday"],
  ["sun", "الأحد", "Sunday"],
];

const inputCls = "w-full rounded-lg border px-3 py-2 text-[14px] outline-none transition focus:border-[var(--fb-link)] focus:ring-2 focus:ring-[var(--fb-blue-soft)] disabled:opacity-60";
const btnCls = "inline-flex items-center justify-center gap-1.5 rounded-md bg-[var(--ms-divider)] px-3 py-1.5 text-[13px] font-semibold transition hover:bg-[var(--fb-hover-2)] active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50";
const primaryCls = "inline-flex items-center justify-center gap-1.5 rounded-md px-4 py-1.5 text-[13px] font-semibold text-white transition hover:brightness-95 active:scale-[0.98] disabled:cursor-not-allowed disabled:bg-[var(--ms-divider)] disabled:text-[var(--fb-icon)]";
const inputStyle = { borderColor: FB.border, background: FB.card, color: FB.text };

function SkeletonRows({ rows = 3, label }) {
  return (
    <div data-testid="fb-tools-skeleton" role="status" aria-label={label} className="space-y-2 py-1">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} aria-hidden="true" className="flex items-center gap-3">
          <span className="h-9 w-9 shrink-0 rounded-full bg-[var(--fb-hover)] motion-safe:animate-pulse" />
          <span className="min-w-0 flex-1 space-y-1.5">
            <span className="block h-3 rounded bg-[var(--fb-hover)] motion-safe:animate-pulse" style={{ width: `${62 - i * 9}%` }} />
            <span className="block h-3 w-2/5 rounded bg-[var(--fb-hover)] motion-safe:animate-pulse" />
          </span>
        </div>
      ))}
    </div>
  );
}

/** One list's three honest states: loading skeleton, failure with retry, or its rows / empty line. */
function QueryList({ query, ar, empty, children }) {
  if (query.isPending) return <SkeletonRows label={ar ? "جارٍ التحميل" : "Loading"} />;
  if (query.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2 py-1 text-[13px]" style={{ color: FB.red }}>
        <span>{query.error?.message || (ar ? "تعذّر التحميل من فيسبوك" : "Could not load from Facebook")}</span>
        <button type="button" className={btnCls} onClick={() => query.refetch()}>{ar ? "حاول مرة أخرى" : "Retry"}</button>
      </div>
    );
  }
  if (!query.data?.length) return <p className="py-1 text-[13px]" style={{ color: FB.text2 }}>{empty}</p>;
  return <ul className="divide-y" style={{ borderColor: FB.divider }}>{children}</ul>;
}

function Row({ title, sub, badge, action, thumb }) {
  return (
    <li className="flex items-center gap-3 py-2 transition hover:bg-[var(--fb-hover)] motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200">
      {thumb !== undefined && (
        thumb
          ? <img src={thumb} alt="" className="h-9 w-9 shrink-0 rounded-full object-cover" />
          : <span aria-hidden="true" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-[var(--fb-blue-soft)] text-[13px] font-bold text-[var(--fb-link)]">{String(title || "?").trim().charAt(0) || "?"}</span>
      )}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[14px] font-semibold" dir="auto">{title}</span>
        {sub && <span className="block truncate text-[12px]" dir="auto" style={{ color: FB.text2 }}>{sub}</span>}
      </span>
      {badge}
      {action}
    </li>
  );
}

const Pill = ({ children, tone }) => (
  <span className="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold"
    style={tone === "live"
      ? { background: FB.red, color: "#fff" }
      : { background: "var(--fb-hover)", color: FB.text2 }}>{children}</span>
);

function Section({ title, hint, children }) {
  return (
    <section className="rounded-lg border p-3 sm:p-4" style={{ borderColor: FB.divider, background: FB.card }}>
      <h3 className="text-[15px] font-bold">{title}</h3>
      {hint && <p className="mb-3 mt-0.5 text-[12px]" style={{ color: FB.text2 }}>{hint}</p>}
      {!hint && <div className="mb-3" />}
      {children}
    </section>
  );
}

export default function FacebookPageTools({ lang, defaultOpen = false }) {
  const ar = lang === "ar";
  const qc = useQueryClient();
  const [open, setOpen] = useState(defaultOpen);
  const [tab, setTab] = useState("details");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState("");
  const [drafts, setDrafts] = useState({});
  const [photoUrl, setPhotoUrl] = useState("");
  const [albumName, setAlbumName] = useState("");
  const [albumDesc, setAlbumDesc] = useState("");
  const [blockId, setBlockId] = useState("");
  const [liveTitle, setLiveTitle] = useState("");
  const [stream, setStream] = useState(null);

  const on = (name) => open && tab === name;
  const fields = useQuery({ queryKey: ["fb-editable-fields"], queryFn: fetchEditablePageFields, enabled: on("details"), retry: 0 });
  const albums = useQuery({ queryKey: ["fb-albums"], queryFn: fetchAlbums, enabled: on("media"), retry: 0 });
  const live = useQuery({ queryKey: ["fb-live"], queryFn: fetchLiveVideos, enabled: on("live"), retry: 0 });
  const blocked = useQuery({ queryKey: ["fb-blocked"], queryFn: fetchBlocked, enabled: on("people"), retry: 0 });
  const roles = useQuery({ queryKey: ["fb-roles"], queryFn: fetchPageRoles, enabled: on("people"), retry: 0 });
  const cta = useQuery({ queryKey: ["fb-cta"], queryFn: fetchCallToActions, enabled: on("people"), retry: 0 });
  const settings = useQuery({ queryKey: ["fb-settings"], queryFn: fetchPageSettings, enabled: on("people"), retry: 0 });
  const tagged = useQuery({ queryKey: ["fb-tagged"], queryFn: fetchTaggedPosts, enabled: on("activity"), retry: 0 });
  const visitor = useQuery({ queryKey: ["fb-visitor"], queryFn: fetchVisitorPosts, enabled: on("activity"), retry: 0 });

  /** Run one action: pending on its own button, notice/error after Facebook answers, lists refreshed. */
  const run = async (key, fn, { ok, refresh = [] } = {}) => {
    if (pending) return null;
    setPending(key);
    setError("");
    setNotice("");
    try {
      const out = await fn();
      setNotice(ok || (ar ? "تم" : "Done"));
      refresh.forEach((queryKey) => qc.invalidateQueries({ queryKey }));
      return out;
    } catch (e) {
      setError(e?.message || (ar ? "تعذّر التنفيذ" : "That did not go through"));
      return null;
    } finally {
      setPending("");
    }
  };

  // ---- details: current values from Facebook, only changed fields are sent ----
  const current = fields.data || {};
  const textValue = (name) => drafts[name] ?? (name === "category" ? String(current.category?.name || current.category || "") : current[name] ?? "");
  const emailsValue = drafts.emails ?? (Array.isArray(current.emails) ? current.emails.join(", ") : current.emails || "");
  const hours = current.hours && typeof current.hours === "object" ? current.hours : {};
  const multiSlotHours = Object.keys(hours).some((k) => /_2_/.test(k));
  const hoursDraft = drafts.hours ?? hours;
  const changed = useMemo(() => {
    const out = {};
    for (const name of ["about", "description", "website", "phone", "category"]) {
      const before = name === "category" ? String(current.category?.name || current.category || "") : current[name] ?? "";
      if (drafts[name] !== undefined && drafts[name] !== before) out[name] = drafts[name];
    }
    if (drafts.emails !== undefined) {
      const list = drafts.emails.split(",").map((e) => e.trim()).filter(Boolean);
      if (JSON.stringify(list) !== JSON.stringify(current.emails || [])) out.emails = list;
    }
    if (drafts.hours !== undefined && JSON.stringify(drafts.hours) !== JSON.stringify(hours)) out.hours = drafts.hours;
    return out;
  }, [drafts, fields.data]);
  const dirty = Object.keys(changed).length > 0;

  const setHour = (day, edge, value) => {
    const next = { ...hoursDraft };
    if (value) next[`${day}_1_${edge}`] = value;
    else delete next[`${day}_1_${edge}`];
    setDrafts((d) => ({ ...d, hours: next }));
  };

  const photoReady = /^https:\/\/\S+$/.test(photoUrl.trim());
  const tabs = [
    ["details", ar ? "بيانات الصفحة" : "Details"],
    ["media", ar ? "الصور والألبومات" : "Photos & albums"],
    ["live", ar ? "البث المباشر" : "Live"],
    ["people", ar ? "الأشخاص والوصول" : "People & access"],
    ["activity", ar ? "منشورات على الصفحة" : "Posts on the Page"],
  ];

  const postRow = (p) => (
    <Row key={p.id}
      thumb={p.full_picture || ""}
      title={p.message || (ar ? "منشور بلا نص" : "Post with no text")}
      sub={p.created_time ? new Date(p.created_time).toLocaleString(ar ? "ar-EG" : "en-GB") : ""}
      action={p.permalink_url ? (
        <a href={p.permalink_url} target="_blank" rel="noreferrer" className={`${btnCls} shrink-0`}>{ar ? "فتح في فيسبوك" : "Open on Facebook"}</a>
      ) : null} />
  );

  return (
    <section data-testid="fb-page-tools" dir={ar ? "rtl" : "ltr"} className="rounded-lg p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]" style={{ background: FB.card, color: FB.text, fontFamily: FB.font }}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="flex w-full items-center justify-between gap-3 text-start">
        <span>
          <span className="block text-[16px] font-bold">{ar ? "إدارة الصفحة" : "Page management"}</span>
          <span className="block text-[12px]" style={{ color: FB.text2 }}>
            {ar ? "بيانات الصفحة والصور والبث والمحظورون، كما يتيحها فيسبوك" : "Page details, photos, live and blocked people, as Facebook allows"}
          </span>
        </span>
        <span aria-hidden="true" className={`grid h-8 w-8 shrink-0 place-items-center rounded-full bg-[var(--fb-hover)] transition-transform duration-200 ${open ? "rotate-180" : ""}`}>
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M4 6l4 4 4-4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </span>
      </button>

      {open && (
        <div className="mt-3 motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-top-1 motion-safe:duration-200">
          <div role="tablist" aria-label={ar ? "أقسام إدارة الصفحة" : "Page management sections"} className="mb-3 flex gap-1 overflow-x-auto pb-1">
            {tabs.map(([id, label]) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
                className={`shrink-0 rounded-full px-3 py-1.5 text-[13px] font-semibold transition active:scale-[0.98] ${tab === id ? "bg-[var(--ms-selected)] text-[var(--fb-link)]" : "text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)]"}`}>
                {label}
              </button>
            ))}
          </div>

          {(error || notice) && (
            <p role={error ? "alert" : "status"} className="mb-3 flex items-center justify-between gap-2 rounded-lg px-3 py-2 text-[13px] motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150"
              style={{ background: error ? "var(--fb-blue-soft)" : "var(--fb-hover)", color: error ? FB.red : FB.text2 }}>
              <span dir="auto">{error || notice}</span>
              <button type="button" aria-label={ar ? "إغلاق" : "Dismiss"} onClick={() => { setError(""); setNotice(""); }} className="shrink-0 rounded-full px-1 transition hover:bg-[var(--fb-hover-2)]">×</button>
            </p>
          )}

          <div key={tab} className="space-y-3 motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-1 motion-safe:duration-200">
            {tab === "details" && (
              <Section title={ar ? "بيانات الصفحة" : "Page details"}
                hint={ar ? "القيم الحالية من فيسبوك؛ يُحفظ ما غيّرته فقط. اسم الصفحة لا يتغيّر من هنا، تغييره عند ميتا." : "Current values from Facebook; only what you change is saved. The Page name is renamed through Meta, not here."}>
                {fields.isPending ? <SkeletonRows rows={4} label={ar ? "جارٍ تحميل بيانات الصفحة" : "Loading Page details"} />
                  : fields.isError ? (
                    <div role="alert" className="flex flex-wrap items-center gap-2 text-[13px]" style={{ color: FB.red }}>
                      <span>{fields.error?.message || (ar ? "تعذّر تحميل بيانات الصفحة" : "Could not load Page details")}</span>
                      <button type="button" className={btnCls} onClick={() => fields.refetch()}>{ar ? "حاول مرة أخرى" : "Retry"}</button>
                    </div>
                  ) : (
                    <>
                      <div className="grid gap-3 sm:grid-cols-2">
                        {[
                          ["about", ar ? "نبذة قصيرة" : "Short about", "auto"],
                          ["category", ar ? "التصنيف" : "Category", "auto"],
                          ["website", ar ? "الموقع" : "Website", "ltr"],
                          ["phone", ar ? "الهاتف" : "Phone", "ltr"],
                          ["emails", ar ? "البريد (افصل بفاصلة)" : "Emails (comma-separated)", "ltr"],
                        ].map(([name, label, dir]) => (
                          <label key={name} className="block text-[13px] font-semibold" style={{ color: FB.text2 }}>{label}
                            <input className={`${inputCls} mt-1 font-normal`} style={inputStyle} dir={dir}
                              value={name === "emails" ? emailsValue : textValue(name)}
                              onChange={(e) => setDrafts((d) => ({ ...d, [name]: e.target.value }))} />
                          </label>
                        ))}
                        <label className="block text-[13px] font-semibold sm:col-span-2" style={{ color: FB.text2 }}>{ar ? "الوصف" : "Description"}
                          <textarea rows={3} dir="auto" className={`${inputCls} mt-1 resize-none font-normal`} style={inputStyle}
                            value={textValue("description")}
                            onChange={(e) => setDrafts((d) => ({ ...d, description: e.target.value }))} />
                        </label>
                      </div>

                      <h4 className="mb-1 mt-4 text-[13px] font-bold">{ar ? "ساعات العمل" : "Opening hours"}</h4>
                      {multiSlotHours ? (
                        <p className="text-[12px]" style={{ color: FB.text2 }}>
                          {ar ? "للصفحة أكثر من فترة عمل في اليوم؛ تعديلها من فيسبوك حتى لا تُفقد فترة." : "The Page has more than one period a day; edit those on Facebook so none is lost."}
                        </p>
                      ) : (
                        <ul className="divide-y" style={{ borderColor: FB.divider }}>
                          {DAYS.map(([day, arName, enName]) => (
                            <li key={day} className="flex flex-wrap items-center gap-2 py-1.5 text-[13px]">
                              <span className="w-20 shrink-0 font-semibold">{ar ? arName : enName}</span>
                              <input type="time" aria-label={`${ar ? arName : enName} ${ar ? "يفتح" : "opens"}`} className="rounded-lg border px-2 py-1 text-[13px] outline-none transition focus:border-[var(--fb-link)]" style={inputStyle}
                                value={hoursDraft[`${day}_1_open`] || ""} onChange={(e) => setHour(day, "open", e.target.value)} />
                              <span aria-hidden="true" style={{ color: FB.text2 }}>–</span>
                              <input type="time" aria-label={`${ar ? arName : enName} ${ar ? "يغلق" : "closes"}`} className="rounded-lg border px-2 py-1 text-[13px] outline-none transition focus:border-[var(--fb-link)]" style={inputStyle}
                                value={hoursDraft[`${day}_1_close`] || ""} onChange={(e) => setHour(day, "close", e.target.value)} />
                              {!hoursDraft[`${day}_1_open`] && <Pill>{ar ? "مغلق" : "Closed"}</Pill>}
                            </li>
                          ))}
                        </ul>
                      )}

                      <div className="mt-4 flex flex-wrap items-center gap-2">
                        <button type="button" className={primaryCls} style={dirty && !pending ? { background: FB.blue } : undefined}
                          disabled={!dirty || !!pending}
                          onClick={() => run("details", async () => { await updatePageFields(changed); setDrafts({}); },
                            { ok: ar ? "حُفظت بيانات الصفحة" : "Page details saved", refresh: [["fb-editable-fields"]] })}>
                          {pending === "details" ? (ar ? "جارٍ الحفظ..." : "Saving...") : (ar ? "حفظ البيانات" : "Save details")}
                        </button>
                        {dirty && (
                          <button type="button" className={btnCls} disabled={!!pending} onClick={() => setDrafts({})}>
                            {ar ? "تجاهل التغييرات" : "Discard changes"}
                          </button>
                        )}
                        <span className="text-[12px]" style={{ color: FB.text2 }}>
                          {dirty ? (ar ? `${Object.keys(changed).length} تغيير لم يُحفظ` : `${Object.keys(changed).length} unsaved change(s)`) : (ar ? "لا تغييرات" : "No changes")}
                        </span>
                      </div>
                    </>
                  )}
              </Section>
            )}

            {tab === "media" && (
              <>
                <Section title={ar ? "صورة الصفحة والغلاف" : "Profile & cover"}
                  hint={ar ? "فيسبوك يأخذ الصورة من رابط https عام ويجلبها بنفسه." : "Facebook fetches the picture itself from a public https link."}>
                  <div className="flex flex-wrap items-start gap-3">
                    {photoReady
                      ? <img src={photoUrl.trim()} alt={ar ? "معاينة الصورة" : "Picture preview"} className="h-16 w-16 rounded-lg object-cover motion-safe:animate-in motion-safe:fade-in" />
                      : <span aria-hidden="true" className="grid h-16 w-16 shrink-0 place-items-center rounded-lg bg-[var(--fb-hover)] text-[20px] motion-safe:animate-pulse" style={{ color: FB.text2 }}>▧</span>}
                    <div className="min-w-[220px] flex-1">
                      <input className={inputCls} style={inputStyle} dir="ltr" placeholder="https://…" value={photoUrl}
                        onChange={(e) => setPhotoUrl(e.target.value)} aria-label={ar ? "رابط الصورة" : "Photo URL"} />
                      <div className="mt-2 flex flex-wrap gap-2">
                        <button type="button" className={btnCls} disabled={!photoReady || !!pending}
                          onClick={() => run("profile-pic", () => setProfilePicture(photoUrl.trim()), { ok: ar ? "تغيّرت صورة الصفحة" : "Profile picture changed" })}>
                          {pending === "profile-pic" ? (ar ? "جارٍ..." : "Working...") : (ar ? "تعيين كصورة للصفحة" : "Set as profile picture")}
                        </button>
                        <button type="button" className={btnCls} disabled={!photoReady || !!pending}
                          onClick={() => run("cover-pic", () => setCoverPhoto(photoUrl.trim()), { ok: ar ? "تغيّرت صورة الغلاف" : "Cover photo changed" })}>
                          {pending === "cover-pic" ? (ar ? "جارٍ..." : "Working...") : (ar ? "تعيين كصورة غلاف" : "Set as cover photo")}
                        </button>
                      </div>
                    </div>
                  </div>
                </Section>

                <Section title={ar ? "الألبومات" : "Albums"}
                  hint={ar ? "إضافة صورة لألبوم تستخدم رابط الصورة بالأعلى." : "Adding a photo to an album uses the photo link above."}>
                  <QueryList query={albums} ar={ar} empty={ar ? "لا ألبومات بعد" : "No albums yet"}>
                    {(albums.data || []).map((a) => (
                      <Row key={a.id} thumb="" title={a.name} sub={a.description || ""}
                        badge={<Pill>{a.count ?? 0} {ar ? "صورة" : "photos"}</Pill>}
                        action={(
                          <button type="button" className={btnCls} disabled={!photoReady || !!pending}
                            onClick={() => run(`album-${a.id}`, () => addAlbumPhoto(a.id, photoUrl.trim()),
                              { ok: ar ? "أُضيفت الصورة للألبوم" : "Photo added to the album", refresh: [["fb-albums"]] })}>
                            {pending === `album-${a.id}` ? (ar ? "جارٍ..." : "Working...") : (ar ? "إضافة الصورة" : "Add photo")}
                          </button>
                        )} />
                    ))}
                  </QueryList>
                  <div className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
                    <input className={inputCls} style={inputStyle} value={albumName} onChange={(e) => setAlbumName(e.target.value)}
                      placeholder={ar ? "اسم ألبوم جديد" : "New album name"} aria-label={ar ? "اسم ألبوم جديد" : "New album name"} />
                    <input className={inputCls} style={inputStyle} value={albumDesc} onChange={(e) => setAlbumDesc(e.target.value)}
                      placeholder={ar ? "وصف (اختياري)" : "Description (optional)"} aria-label={ar ? "وصف الألبوم" : "Album description"} />
                    <button type="button" className={primaryCls} style={albumName.trim() && !pending ? { background: FB.blue } : undefined}
                      disabled={!albumName.trim() || !!pending}
                      onClick={() => run("album-new", async () => { await createAlbum(albumName.trim(), albumDesc.trim() || undefined); setAlbumName(""); setAlbumDesc(""); },
                        { ok: ar ? "أُنشئ الألبوم" : "Album created", refresh: [["fb-albums"]] })}>
                      {pending === "album-new" ? (ar ? "جارٍ..." : "Working...") : (ar ? "إنشاء ألبوم" : "Create album")}
                    </button>
                  </div>
                </Section>
              </>
            )}

            {tab === "live" && (
              <Section title={ar ? "البث المباشر" : "Live video"}
                hint={ar ? "إنشاء بث يعطيك رابط البث لبرنامج الترميز عندك." : "Creating a broadcast gives you the stream URL for your encoder."}>
                <QueryList query={live} ar={ar} empty={ar ? "لا بث مباشر" : "No live videos"}>
                  {(live.data || []).map((v) => {
                    const isLive = String(v.status || "").toUpperCase().includes("LIVE");
                    return (
                      <Row key={v.id} thumb="" title={v.title || v.id}
                        sub={v.creation_time ? new Date(v.creation_time).toLocaleString(ar ? "ar-EG" : "en-GB") : ""}
                        badge={isLive
                          ? <Pill tone="live"><span className="me-1 inline-block h-1.5 w-1.5 rounded-full bg-white motion-safe:animate-pulse" />{ar ? "مباشر" : "LIVE"}</Pill>
                          : <Pill>{v.status || ""}</Pill>}
                        action={isLive ? (
                          <button type="button" className={btnCls} disabled={!!pending}
                            onClick={() => run(`live-end-${v.id}`, () => endLiveVideo(v.id),
                              { ok: ar ? "انتهى البث" : "Broadcast ended", refresh: [["fb-live"]] })}>
                            {pending === `live-end-${v.id}` ? (ar ? "جارٍ..." : "Working...") : (ar ? "إنهاء البث" : "End broadcast")}
                          </button>
                        ) : v.permalink_url ? (
                          <a href={v.permalink_url} target="_blank" rel="noreferrer" className={btnCls}>{ar ? "فتح في فيسبوك" : "Open on Facebook"}</a>
                        ) : null} />
                    );
                  })}
                </QueryList>
                {stream?.stream_url && (
                  <div className="mt-3 rounded-lg p-3 motion-safe:animate-in motion-safe:fade-in" style={{ background: "var(--fb-hover)" }}>
                    <p className="mb-1 text-[12px] font-semibold" style={{ color: FB.text2 }}>{ar ? "رابط البث لبرنامجك — لا تشاركه" : "Stream URL for your encoder — do not share it"}</p>
                    <div className="flex gap-2">
                      <input readOnly dir="ltr" value={stream.stream_url} aria-label={ar ? "رابط البث" : "Stream URL"}
                        className={`${inputCls} font-mono text-[12px]`} style={inputStyle} onFocus={(e) => e.target.select()} />
                      <button type="button" className={btnCls}
                        onClick={() => run("copy-stream", async () => { await navigator.clipboard.writeText(stream.stream_url); },
                          { ok: ar ? "نُسخ رابط البث" : "Stream URL copied" })}>
                        {ar ? "نسخ" : "Copy"}
                      </button>
                    </div>
                  </div>
                )}
                <div className="mt-3 flex flex-wrap gap-2">
                  <input className={`${inputCls} min-w-[200px] flex-1`} style={inputStyle} value={liveTitle}
                    onChange={(e) => setLiveTitle(e.target.value)} placeholder={ar ? "عنوان البث (اختياري)" : "Broadcast title (optional)"}
                    aria-label={ar ? "عنوان البث" : "Broadcast title"} />
                  <button type="button" className={primaryCls} style={!pending ? { background: FB.blue } : undefined} disabled={!!pending}
                    onClick={() => run("live-new", async () => {
                      const out = await createLiveVideo(liveTitle.trim() || (ar ? "بث مباشر" : "Live"));
                      setStream(out);
                      setLiveTitle("");
                    }, { ok: ar ? "أُنشئ البث" : "Broadcast created", refresh: [["fb-live"]] })}>
                    {pending === "live-new" ? (ar ? "جارٍ الإنشاء..." : "Creating...") : (ar ? "بدء بث جديد" : "Create live broadcast")}
                  </button>
                </div>
              </Section>
            )}

            {tab === "people" && (
              <>
                <Section title={ar ? "المحظورون" : "Blocked people"}
                  hint={ar ? "المحظور لا يستطيع التعليق أو مراسلة الصفحة." : "A blocked person cannot comment on or message the Page."}>
                  <QueryList query={blocked} ar={ar} empty={ar ? "لا محظورين" : "Nobody blocked"}>
                    {(blocked.data || []).map((b) => (
                      <Row key={b.id} thumb="" title={b.name || b.id} sub={b.name ? b.id : ""}
                        action={(
                          <button type="button" className={btnCls} disabled={!!pending}
                            onClick={() => run(`unblock-${b.id}`, () => setBlocked(b.id, false),
                              { ok: ar ? "رُفع الحظر" : "Unblocked", refresh: [["fb-blocked"]] })}>
                            {pending === `unblock-${b.id}` ? (ar ? "جارٍ..." : "Working...") : (ar ? "رفع الحظر" : "Unblock")}
                          </button>
                        )} />
                    ))}
                  </QueryList>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <input className={`${inputCls} min-w-[180px] flex-1`} style={inputStyle} dir="ltr" inputMode="numeric"
                      value={blockId} onChange={(e) => setBlockId(e.target.value)}
                      placeholder={ar ? "رقم الشخص (أرقام فقط)" : "Person id (digits only)"}
                      aria-label={ar ? "رقم الشخص للحظر" : "Person id to block"} />
                    <button type="button" className={btnCls} disabled={!/^\d+$/.test(blockId.trim()) || !!pending}
                      onClick={() => run("block", async () => { await setBlocked(blockId.trim(), true); setBlockId(""); },
                        { ok: ar ? "حُظر الشخص" : "Person blocked", refresh: [["fb-blocked"]] })}>
                      {pending === "block" ? (ar ? "جارٍ..." : "Working...") : (ar ? "حظر" : "Block")}
                    </button>
                  </div>
                </Section>

                <Section title={ar ? "أدوار الصفحة" : "Page roles"}
                  hint={ar ? "كما يقرأها فيسبوك؛ تغيير الأدوار من إعدادات فيسبوك." : "As Facebook reports them; roles change in Facebook's settings."}>
                  <QueryList query={roles} ar={ar} empty={ar ? "لا أدوار مقروءة" : "No roles read"}>
                    {(roles.data || []).map((r) => (
                      <Row key={r.id} thumb="" title={r.name || r.id} sub={r.name ? r.id : ""}
                        badge={r.role ? <Pill>{r.role}</Pill> : null} />
                    ))}
                  </QueryList>
                </Section>

                <Section title={ar ? "زر الإجراء وإعدادات الصفحة" : "Call to action & Page settings"}
                  hint={ar ? "قراءة من فيسبوك؛ لا تُغيَّر من هنا." : "Read from Facebook; not changed from here."}>
                  <QueryList query={cta} ar={ar} empty={ar ? "لا زر إجراء" : "No call to action"}>
                    {(cta.data || []).map((c, i) => (
                      <Row key={c.id || i} thumb="" title={c.type || c.id || ""} sub={c.web_url || c.url || ""} />
                    ))}
                  </QueryList>
                  <div className="mt-2">
                    <QueryList query={settings} ar={ar} empty={ar ? "لا إعدادات مقروءة" : "No settings read"}>
                      {(settings.data || []).map((s) => (
                        <Row key={s.setting} title={s.setting}
                          badge={<Pill>{String(s.value)}</Pill>} />
                      ))}
                    </QueryList>
                  </div>
                </Section>
              </>
            )}

            {tab === "activity" && (
              <>
                <Section title={ar ? "منشورات أُشير فيها للصفحة" : "Posts tagging the Page"}>
                  <QueryList query={tagged} ar={ar} empty={ar ? "لا منشورات أُشير فيها للصفحة" : "No posts tag the Page"}>
                    {(tagged.data || []).map(postRow)}
                  </QueryList>
                </Section>
                <Section title={ar ? "منشورات الزوار" : "Visitor posts"}>
                  <QueryList query={visitor} ar={ar} empty={ar ? "لا منشورات زوار" : "No visitor posts"}>
                    {(visitor.data || []).map(postRow)}
                  </QueryList>
                </Section>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
