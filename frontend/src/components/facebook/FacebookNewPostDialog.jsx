import React, { useEffect, useMemo, useRef, useState } from "react";
import FbAvatar from "@/components/facebook/FbAvatar";
import { FB } from "@/components/facebook/fbTheme";
import { FbClock, FbGlobe, FbPhoto } from "@/components/facebook/fbIcons";
import { FB_LIMITS, FB_PICTURE_TYPES, addPictures, facebookPostProblem } from "@/lib/facebookApi";

const pad = (n) => String(n).padStart(2, "0");
const local = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;

/** The audience targeting Meta accepts on a Page post, built from the composer's
 *  fields — or null when the owner set none of them (the post goes to everyone). */
export function buildTargeting({ ageMin = "", ageMax = "", gender = "all", countries = "" } = {}) {
  const targeting = {};
  const min = Number(ageMin);
  const max = Number(ageMax);
  if (ageMin !== "" && Number.isFinite(min)) targeting.age_min = min;
  if (ageMax !== "" && Number.isFinite(max)) targeting.age_max = max;
  if (gender === "men") targeting.genders = [1];
  if (gender === "women") targeting.genders = [2];
  const codes = String(countries).split(",").map((c) => c.trim().toUpperCase()).filter(Boolean);
  if (codes.length) targeting.geo_locations = { countries: codes };
  return Object.keys(targeting).length ? targeting : null;
}

/** Why the backdated time or the audience cannot be sent, or "". Meta takes a
 *  backdated post only in the past, never together with a schedule, and an
 *  audience age between 13 and 65. */
export function facebookComposerExtraProblem({ backdatedAt = "", scheduleAt = "", ageMin = "", ageMax = "", countries = "" } = {}, lang = "ar", now = Date.now()) {
  const ar = lang === "ar";
  if (backdatedAt && scheduleAt) return ar ? "المنشور مجدول أو بتاريخ سابق، ليس الاثنين" : "A post is scheduled or backdated, not both";
  if (backdatedAt) {
    const at = new Date(backdatedAt).getTime();
    if (!Number.isFinite(at)) return ar ? "التاريخ السابق غير صالح" : "The backdated time is not valid";
    if (at >= now) return ar ? "التاريخ السابق يجب أن يكون في الماضي" : "A backdated post must be dated in the past";
  }
  const min = ageMin === "" ? null : Number(ageMin);
  const max = ageMax === "" ? null : Number(ageMax);
  if ((min != null && (min < 13 || min > 65)) || (max != null && (max < 13 || max > 65))) {
    return ar ? "العمر بين 13 و65" : "Age must be between 13 and 65";
  }
  if (min != null && max != null && min > max) return ar ? "أصغر عمر أكبر من أكبر عمر" : "The youngest age is above the oldest";
  const codes = String(countries).split(",").map((c) => c.trim()).filter(Boolean);
  if (codes.some((c) => !/^[A-Za-z]{2}$/.test(c))) return ar ? "رمز الدولة حرفان، مثل EG" : "A country code is two letters, like EG";
  return "";
}

/** Facebook's "Create post" box, 500px wide: the Page's identity and audience on top, text,
 *  optional pictures (an album) or a link (not both), a schedule or a backdated time, and
 *  audience targeting. Nothing is sent until Meta accepts it; the publish button stays
 *  Facebook's grey until the post can go. */
export default function FacebookNewPostDialog({ lang = "ar", pageName = "", pageAvatar = "", initialMode = "", onPublish, onClose }) {
  const ar = lang === "ar";
  const [message, setMessage] = useState("");
  const [link, setLink] = useState("");
  const [showLink, setShowLink] = useState(initialMode === "link");
  const [pictures, setPictures] = useState([]);
  const picker = useRef(null);
  const previews = useMemo(() => pictures.map((f) => URL.createObjectURL(f)), [pictures]);
  useEffect(() => () => { previews.forEach((u) => URL.revokeObjectURL(u)); }, [previews]);
  useEffect(() => { if (initialMode === "photo") picker.current?.click(); }, [initialMode]);
  const [schedule, setSchedule] = useState(initialMode === "schedule");
  const [scheduleAt, setScheduleAt] = useState(local(new Date(Date.now() + 60 * 60000)));
  const [backdated, setBackdated] = useState(false);
  const [backdatedAt, setBackdatedAt] = useState(local(new Date(Date.now() - 86400000)));
  const [audience, setAudience] = useState(false);
  const [ageMin, setAgeMin] = useState("");
  const [ageMax, setAgeMax] = useState("");
  const [gender, setGender] = useState("all");
  const [countries, setCountries] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const targeting = audience ? buildTargeting({ ageMin, ageMax, gender, countries }) : null;
  const input = {
    message,
    link: showLink && !pictures.length ? link : "",
    pictures,
    scheduleAt: schedule ? scheduleAt : "",
    backdatedAt: backdated ? backdatedAt : "",
    targeting,
  };
  const problem = facebookPostProblem(input, lang)
    || facebookComposerExtraProblem({ backdatedAt: input.backdatedAt, scheduleAt: input.scheduleAt, ageMin: audience ? ageMin : "", ageMax: audience ? ageMax : "", countries: audience ? countries : "" }, lang);
  const canPost = !problem && !busy && !done;
  const touched = Boolean(message || link || pictures.length || backdated || targeting);

  const submit = async (event) => {
    event.preventDefault();
    if (problem || busy) return;
    setBusy(true);
    setError("");
    try {
      const out = await onPublish(input);
      setDone(out?.scheduled ? (ar ? "تمت جدولة المنشور" : "Post scheduled") : (ar ? "تم نشر المنشور" : "Post published"));
      window.setTimeout(onClose, 900);
    } catch (e) {
      setError(e?.message || (ar ? "تعذّر النشر" : "Could not publish"));
      setBusy(false);
    }
  };

  const pill = (on) => `fb-press rounded-full px-3 py-1.5 text-[13px] font-semibold ${on ? "bg-[var(--ms-selected)] text-[var(--fb-link)]" : "text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)]"}`;
  const field = "rounded-lg border px-2 py-1.5 text-[14px] outline-none focus:border-[var(--fb-link)]";
  return (
    <div role="dialog" aria-modal="true" aria-label={ar ? "إنشاء منشور" : "Create post"} dir={ar ? "rtl" : "ltr"} className="fixed inset-0 z-50 grid place-items-center bg-white/80 p-3 backdrop-blur-[2px]" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <form onSubmit={submit} className="fb-pop max-h-[92vh] w-full max-w-[500px] overflow-y-auto rounded-xl bg-white shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]" style={{ fontFamily: FB.font, color: FB.text }}>
        <div className="relative border-b px-4 py-4 text-center" style={{ borderColor: FB.divider }}>
          <h2 className="text-[20px] font-bold">{ar ? "إنشاء منشور" : "Create post"}</h2>
          <button type="button" onClick={onClose} disabled={busy} aria-label={ar ? "إغلاق" : "Close"} className="fb-press absolute end-4 top-3 grid h-9 w-9 place-items-center rounded-full bg-[var(--ms-divider)] text-[20px] leading-none text-[var(--ms-secondary)] hover:bg-[var(--fb-hover-2)] disabled:opacity-50">×</button>
        </div>
        <div className="px-4 pt-3">
          <div className="mb-1 flex items-center gap-2.5">
            <FbAvatar src={pageAvatar} name={pageName || "F"} size="h-10 w-10" />
            <div className="min-w-0">
              {pageName && <p className="truncate text-[15px] font-semibold leading-tight">{pageName}</p>}
              <button type="button" aria-pressed={audience} onClick={() => setAudience((v) => !v)} title={ar ? "جمهور المنشور" : "Post audience"} className="fb-press mt-0.5 inline-flex items-center gap-1 rounded-md bg-[var(--ms-divider)] px-2 py-0.5 text-[13px] font-semibold text-[var(--ms-secondary)] hover:bg-[var(--fb-hover-2)]">
                <FbGlobe size={13} />{targeting ? (ar ? "جمهور مخصّص" : "Custom audience") : (ar ? "عام" : "Public")}<span aria-hidden="true" className="text-[10px]">▾</span>
              </button>
            </div>
          </div>
          <textarea autoFocus value={message} onChange={(e) => setMessage(e.target.value)} maxLength={FB_LIMITS.maxPostChars} rows={5} dir="auto" placeholder={ar ? "بماذا تفكر؟" : "What's on your mind?"} className="w-full resize-none border-0 bg-transparent text-[20px] leading-snug outline-none placeholder:text-[var(--ms-secondary)]" />
          {pictures.length > 0 && (
            <div data-testid="fb-album" className={`mb-2 grid gap-1 overflow-hidden rounded-lg border ${pictures.length === 1 ? "grid-cols-1" : "grid-cols-2"}`} style={{ borderColor: FB.border }}>
              {pictures.map((file, i) => (
                <div key={`${file.name}-${file.size}-${i}`} className="relative" style={{ background: FB.bg }}>
                  <img src={previews[i]} alt={ar ? `الصورة ${i + 1}` : `Picture ${i + 1}`} className={`fb-fade-in w-full object-cover ${pictures.length === 1 ? "max-h-[260px] object-contain" : "h-[130px]"}`} />
                  <button type="button" onClick={() => setPictures((list) => list.filter((_, k) => k !== i))} disabled={busy} aria-label={ar ? `إزالة الصورة ${i + 1}` : `Remove picture ${i + 1}`} className="fb-press absolute end-2 top-2 grid h-8 w-8 place-items-center rounded-full bg-white text-[18px] leading-none shadow-[0_1px_3px_rgba(0,0,0,0.3)] hover:bg-[var(--fb-hover)]">×</button>
                </div>
              ))}
            </div>
          )}
          {showLink && !pictures.length && (
            <input value={link} onChange={(e) => setLink(e.target.value)} dir="ltr" inputMode="url" placeholder="https://" aria-label={ar ? "الرابط" : "Link"} className="mb-2 w-full rounded-lg border px-3 py-2 text-[15px] outline-none focus:border-[var(--fb-link)]" style={{ borderColor: FB.border, background: FB.bg }} />
          )}
          {schedule && (
            <label className="mb-2 flex items-center gap-2 text-[14px]" style={{ color: FB.text2 }}>
              <FbClock size={18} />
              <span>{ar ? "النشر في" : "Publish at"}</span>
              <input type="datetime-local" value={scheduleAt} min={local(new Date(Date.now() + FB_LIMITS.scheduleMinMinutes * 60000))} max={local(new Date(Date.now() + FB_LIMITS.scheduleMaxDays * 86400000))} onChange={(e) => setScheduleAt(e.target.value)} aria-label={ar ? "موعد النشر" : "Publish time"} className={field} style={{ borderColor: FB.border, color: FB.text }} />
            </label>
          )}
          {backdated && (
            <label className="mb-2 flex items-center gap-2 text-[14px]" style={{ color: FB.text2 }}>
              <FbClock size={18} />
              <span>{ar ? "تاريخ المنشور" : "Post date"}</span>
              <input type="datetime-local" data-testid="fb-backdated-at" value={backdatedAt} max={local(new Date())} onChange={(e) => setBackdatedAt(e.target.value)} aria-label={ar ? "تاريخ سابق للمنشور" : "Backdated post time"} className={field} style={{ borderColor: FB.border, color: FB.text }} />
            </label>
          )}
          {audience && (
            <fieldset data-testid="fb-targeting" className="mb-2 rounded-lg border p-3" style={{ borderColor: FB.border }}>
              <legend className="px-1 text-[13px] font-semibold" style={{ color: FB.text2 }}>{ar ? "جمهور مخصّص" : "Custom audience"}</legend>
              <div className="flex flex-wrap items-center gap-2 text-[14px]" style={{ color: FB.text2 }}>
                <label className="flex items-center gap-1.5">{ar ? "العمر من" : "Age from"}
                  <input type="number" min="13" max="65" value={ageMin} onChange={(e) => setAgeMin(e.target.value)} aria-label={ar ? "أصغر عمر" : "Youngest age"} className={`${field} w-[70px]`} style={{ borderColor: FB.border, color: FB.text }} />
                </label>
                <label className="flex items-center gap-1.5">{ar ? "إلى" : "to"}
                  <input type="number" min="13" max="65" value={ageMax} onChange={(e) => setAgeMax(e.target.value)} aria-label={ar ? "أكبر عمر" : "Oldest age"} className={`${field} w-[70px]`} style={{ borderColor: FB.border, color: FB.text }} />
                </label>
                <label className="flex items-center gap-1.5">{ar ? "النوع" : "Gender"}
                  <select value={gender} onChange={(e) => setGender(e.target.value)} aria-label={ar ? "النوع" : "Gender"} className={field} style={{ borderColor: FB.border, color: FB.text }}>
                    <option value="all">{ar ? "الكل" : "Everyone"}</option>
                    <option value="men">{ar ? "رجال" : "Men"}</option>
                    <option value="women">{ar ? "نساء" : "Women"}</option>
                  </select>
                </label>
                <label className="flex items-center gap-1.5">{ar ? "الدول" : "Countries"}
                  <input value={countries} onChange={(e) => setCountries(e.target.value)} dir="ltr" placeholder="EG, SA" aria-label={ar ? "رموز الدول" : "Country codes"} className={`${field} w-[110px]`} style={{ borderColor: FB.border, color: FB.text }} />
                </label>
              </div>
              <p className="mt-1.5 text-[12px]" style={{ color: FB.text2 }}>{ar ? "اتركها فارغة ليصل المنشور للجميع. رمز الدولة حرفان." : "Leave blank to reach everyone. Country codes are two letters."}</p>
            </fieldset>
          )}
        </div>
        <div className="mx-4 mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2" style={{ borderColor: FB.border }}>
          <span className="text-[15px] font-semibold">{ar ? "إضافة إلى منشورك" : "Add to your post"}</span>
          <span className="flex flex-wrap gap-1">
            <button type="button" onClick={() => picker.current?.click()} disabled={busy} aria-label={ar ? "صورة" : "Photo"} title={ar ? "صورة" : "Photo"} className={`fb-press grid h-8 w-8 place-items-center rounded-full ${pictures.length ? "bg-[var(--ms-selected)] text-[var(--fb-link)]" : "text-[#45bd62] hover:bg-[var(--fb-hover)]"} disabled:opacity-50`}><FbPhoto size={20} /></button>
            <input ref={picker} data-testid="fb-picture-input" type="file" multiple accept={FB_PICTURE_TYPES.join(",")} hidden onChange={(e) => { const next = addPictures(pictures, e.target.files); if (e.target.files?.length) { setPictures([...next]); setShowLink(false); setError(next.left ? (ar ? `أُضيفت ${FB_LIMITS.maxPictures} صور فقط، وهذا الحد الأقصى` : `Only ${FB_LIMITS.maxPictures} pictures fit in one post`) : ""); } e.target.value = ""; }} />
            <button type="button" aria-pressed={showLink} onClick={() => { setShowLink((v) => !v); setPictures([]); }} className={pill(showLink)}>{ar ? "رابط" : "Link"}</button>
            <button type="button" aria-pressed={schedule} onClick={() => { setSchedule((v) => !v); setBackdated(false); }} className={pill(schedule)}>{ar ? "جدولة" : "Schedule"}</button>
            <button type="button" data-testid="fb-backdated-toggle" aria-pressed={backdated} onClick={() => { setBackdated((v) => !v); setSchedule(false); }} className={pill(backdated)}>{ar ? "تاريخ سابق" : "Backdate"}</button>
            <button type="button" data-testid="fb-audience-toggle" aria-pressed={audience} onClick={() => setAudience((v) => !v)} className={pill(audience)}>{ar ? "الجمهور" : "Audience"}</button>
          </span>
        </div>
        <div className="px-4 pb-4">
          {(error || (problem && touched)) && <p role="alert" className="mb-2 text-[13px]" style={{ color: FB.red }}>{error || problem}</p>}
          {done && <p role="status" className="mb-2 text-[13px]" style={{ color: FB.green }}>{done}</p>}
          <button type="submit" disabled={!canPost} className="fb-press h-9 w-full rounded-md text-[15px] font-semibold transition-colors disabled:cursor-not-allowed disabled:bg-[var(--ms-divider)] disabled:text-[var(--fb-icon)]" style={canPost ? { background: FB.blue, color: "#fff" } : undefined}>
            {busy ? (ar ? "جارٍ النشر..." : "Posting...") : schedule ? (ar ? "جدولة" : "Schedule") : (ar ? "نشر" : "Post")}
          </button>
        </div>
      </form>
    </div>
  );
}
