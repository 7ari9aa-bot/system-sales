import React, { useState } from "react";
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
 * Page management the API provides and the screen never showed: editable
 * fields (read first, not blind), blocked people, albums, live, profile/cover
 * picture, CTA, roles, settings, tagged/visitor posts.
 */
export default function FacebookPageTools({ lang }) {
  const ar = lang === "ar";
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [about, setAbout] = useState(null);
  const [website, setWebsite] = useState(null);
  const [phone, setPhone] = useState(null);
  const [albumName, setAlbumName] = useState("");
  const [photoUrl, setPhotoUrl] = useState("");
  const [blockId, setBlockId] = useState("");

  const fields = useQuery({ queryKey: ["fb-editable-fields"], queryFn: fetchEditablePageFields, enabled: open, retry: 0 });
  const blocked = useQuery({ queryKey: ["fb-blocked"], queryFn: fetchBlocked, enabled: open, retry: 0 });
  const albums = useQuery({ queryKey: ["fb-albums"], queryFn: fetchAlbums, enabled: open, retry: 0 });
  const live = useQuery({ queryKey: ["fb-live"], queryFn: fetchLiveVideos, enabled: open, retry: 0 });
  const cta = useQuery({ queryKey: ["fb-cta"], queryFn: fetchCallToActions, enabled: open, retry: 0 });
  const roles = useQuery({ queryKey: ["fb-roles"], queryFn: fetchPageRoles, enabled: open, retry: 0 });
  const settings = useQuery({ queryKey: ["fb-settings"], queryFn: fetchPageSettings, enabled: open, retry: 0 });
  const tagged = useQuery({ queryKey: ["fb-tagged"], queryFn: fetchTaggedPosts, enabled: open, retry: 0 });
  const visitor = useQuery({ queryKey: ["fb-visitor"], queryFn: fetchVisitorPosts, enabled: open, retry: 0 });

  const run = async (fn, ok) => {
    setError("");
    setNotice("");
    try {
      const out = await fn();
      setNotice(ok || (ar ? "تم" : "Done"));
      qc.invalidateQueries({ queryKey: ["fb-blocked"] });
      qc.invalidateQueries({ queryKey: ["fb-albums"] });
      qc.invalidateQueries({ queryKey: ["fb-live"] });
      qc.invalidateQueries({ queryKey: ["fb-editable-fields"] });
      return out;
    } catch (e) {
      setError(e?.message || (ar ? "تعذّر التنفيذ" : "That did not go through"));
      return null;
    }
  };

  const input = "w-full rounded-md border px-2 py-1.5 text-[14px]";
  const btn = "rounded-md bg-[var(--ms-divider)] px-3 py-1.5 text-[13px] font-semibold hover:bg-[var(--fb-hover-2)]";
  const section = "rounded-lg bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.2)]";

  return (
    <section data-testid="fb-page-tools" className={section}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="flex w-full items-center justify-between text-start">
        <span className="text-[16px] font-bold">{ar ? "إدارة الصفحة" : "Page management"}</span>
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="mt-3 space-y-4">
          {error && <p role="alert" className="text-[13px]" style={{ color: FB.red }}>{error}</p>}
          {notice && <p role="status" className="text-[13px]" style={{ color: FB.text2 }}>{notice}</p>}

          <div>
            <h3 className="mb-2 text-[14px] font-bold">{ar ? "بيانات الصفحة" : "Page details"}</h3>
            <label className="mb-1 block text-[13px]" style={{ color: FB.text2 }}>{ar ? "نبذة" : "About"}
              <input className={input} value={about ?? fields.data?.about ?? ""} onChange={(e) => setAbout(e.target.value)} />
            </label>
            <label className="mb-1 block text-[13px]" style={{ color: FB.text2 }}>{ar ? "الموقع" : "Website"}
              <input className={input} dir="ltr" value={website ?? fields.data?.website ?? ""} onChange={(e) => setWebsite(e.target.value)} />
            </label>
            <label className="mb-2 block text-[13px]" style={{ color: FB.text2 }}>{ar ? "الهاتف" : "Phone"}
              <input className={input} dir="ltr" value={phone ?? fields.data?.phone ?? ""} onChange={(e) => setPhone(e.target.value)} />
            </label>
            <button type="button" className={btn} onClick={() => run(() => updatePageFields({
              ...(about !== null ? { about } : {}),
              ...(website !== null ? { website } : {}),
              ...(phone !== null ? { phone } : {}),
            }))}>{ar ? "حفظ البيانات" : "Save details"}</button>
            <p className="mt-1 text-[12px]" style={{ color: FB.text2 }}>{ar ? "اسم الصفحة لا يتغيّر من هنا؛ تغييره عند ميتا." : "The Page name is renamed through Meta, not here."}</p>
          </div>

          <div>
            <h3 className="mb-2 text-[14px] font-bold">{ar ? "صورة الصفحة والغلاف" : "Profile & cover"}</h3>
            <input className={input} dir="ltr" placeholder="https://…" value={photoUrl} onChange={(e) => setPhotoUrl(e.target.value)} aria-label={ar ? "رابط الصورة" : "Photo URL"} />
            <div className="mt-2 flex gap-2">
              <button type="button" className={btn} disabled={!photoUrl} onClick={() => run(() => setProfilePicture(photoUrl))}>{ar ? "صورة الصفحة" : "Profile picture"}</button>
              <button type="button" className={btn} disabled={!photoUrl} onClick={() => run(() => setCoverPhoto(photoUrl))}>{ar ? "صورة الغلاف" : "Cover photo"}</button>
            </div>
          </div>

          <div>
            <h3 className="mb-2 text-[14px] font-bold">{ar ? "الألبومات" : "Albums"}</h3>
            <ul className="mb-2 space-y-1 text-[14px]">
              {(albums.data || []).map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-2">
                  <span>{a.name} <span style={{ color: FB.text2 }}>({a.count ?? 0})</span></span>
                  <button type="button" className={btn} disabled={!photoUrl} onClick={() => run(() => addAlbumPhoto(a.id, photoUrl))}>{ar ? "إضافة الصورة بالأعلى" : "Add photo above"}</button>
                </li>
              ))}
              {albums.data && albums.data.length === 0 && <li style={{ color: FB.text2 }}>{ar ? "لا ألبومات" : "No albums"}</li>}
            </ul>
            <div className="flex gap-2">
              <input className={input} value={albumName} onChange={(e) => setAlbumName(e.target.value)} placeholder={ar ? "اسم ألبوم جديد" : "New album name"} aria-label={ar ? "اسم ألبوم جديد" : "New album name"} />
              <button type="button" className={btn} disabled={!albumName.trim()} onClick={() => run(async () => { await createAlbum(albumName.trim()); setAlbumName(""); })}>{ar ? "إنشاء" : "Create"}</button>
            </div>
          </div>

          <div>
            <h3 className="mb-2 text-[14px] font-bold">{ar ? "البث المباشر" : "Live video"}</h3>
            <ul className="mb-2 space-y-1 text-[14px]">
              {(live.data || []).map((v) => (
                <li key={v.id} className="flex items-center justify-between gap-2">
                  <span>{v.title || v.id} <span style={{ color: FB.text2 }}>{v.status || ""}</span></span>
                  {String(v.status || "").toUpperCase().includes("LIVE") && (
                    <button type="button" className={btn} onClick={() => run(() => endLiveVideo(v.id))}>{ar ? "إنهاء" : "End"}</button>
                  )}
                </li>
              ))}
              {live.data && live.data.length === 0 && <li style={{ color: FB.text2 }}>{ar ? "لا بث" : "No live videos"}</li>}
            </ul>
            <button type="button" className={btn} onClick={() => run(async () => {
              const out = await createLiveVideo(ar ? "بث مباشر" : "Live");
              if (out?.stream_url) setNotice(`${ar ? "رابط البث لبرنامجك:" : "Stream URL for your encoder:"} ${out.stream_url}`);
            })}>{ar ? "بدء بث جديد" : "Create live broadcast"}</button>
          </div>

          <div>
            <h3 className="mb-2 text-[14px] font-bold">{ar ? "المحظورون" : "Blocked people"}</h3>
            <ul className="mb-2 space-y-1 text-[14px]">
              {(blocked.data || []).map((b) => (
                <li key={b.id} className="flex items-center justify-between gap-2">
                  <span>{b.name || b.id}</span>
                  <button type="button" className={btn} onClick={() => run(() => setBlocked(b.id, false))}>{ar ? "رفع الحظر" : "Unblock"}</button>
                </li>
              ))}
              {blocked.data && blocked.data.length === 0 && <li style={{ color: FB.text2 }}>{ar ? "لا محظورين" : "Nobody blocked"}</li>}
            </ul>
            <div className="flex gap-2">
              <input className={input} dir="ltr" value={blockId} onChange={(e) => setBlockId(e.target.value)} placeholder={ar ? "رقم الشخص" : "Person id"} aria-label={ar ? "رقم الشخص للحظر" : "Person id to block"} />
              <button type="button" className={btn} disabled={!blockId.trim()} onClick={() => run(async () => { await setBlocked(blockId.trim(), true); setBlockId(""); })}>{ar ? "حظر" : "Block"}</button>
            </div>
          </div>

          <div className="grid gap-3 text-[13px]" style={{ color: FB.text2 }}>
            <p>{ar ? "زر الإجراء:" : "Call to action:"} {(cta.data || []).map((c) => c.type || c.id).join(", ") || (ar ? "لا شيء" : "none")}</p>
            <p>{ar ? "الأدوار:" : "Roles:"} {(roles.data || []).map((r) => `${r.name || r.id}${r.role ? ` (${r.role})` : ""}`).join(", ") || (ar ? "لا شيء" : "none")}</p>
            <p>{ar ? "إعدادات الصفحة:" : "Page settings:"} {(settings.data || []).map((s) => `${s.setting}: ${s.value}`).join(", ") || (ar ? "لا شيء" : "none")}</p>
            <p>{ar ? "منشورات أُشير فيها للصفحة:" : "Tagged posts:"} {(tagged.data || []).length} · {ar ? "منشورات الزوار:" : "Visitor posts:"} {(visitor.data || []).length}</p>
          </div>
        </div>
      )}
    </section>
  );
}
