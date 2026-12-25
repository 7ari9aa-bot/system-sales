import React, { useEffect, useState } from "react";
import { ChevronDown, Palette, Search, Star, Tag, User, X } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { isSafeMediaLink, safeMediaUrl } from "@/lib/safeMediaUrl";
import ConversationAvatar from "@/components/inbox/ConversationAvatar";
import { messengerSharedItems } from "./messengerChat";

// Messenger's own details panel: the person, three round actions, and four folded sections.
// Only what the platform really has is shown: no mute, no members and no encryption claim, because
// the Page API offers none of them.
const SECTIONS = (isAr) => [
  { id: "info", label: isAr ? "معلومات الدردشة" : "Chat info" },
  { id: "customize", label: isAr ? "تخصيص الدردشة" : "Customize chat" },
  { id: "media", label: isAr ? "الوسائط والملفات والروابط" : "Media, files and links" },
  { id: "labels", label: isAr ? "التصنيفات" : "Labels" },
];

function Action({ icon: Icon, label, onClick, testId }) {
  return (
    <button type="button" data-testid={testId} onClick={onClick} className="flex w-[72px] flex-col items-center gap-3 text-[12px] text-[var(--ms-text)]">
      <span className="grid h-9 w-9 place-items-center rounded-full bg-[var(--ms-divider)]"><Icon className="h-[18px] w-[18px]" /></span>
      <span className="text-center leading-tight">{label}</span>
    </button>
  );
}

export default function MessengerDetails({ conversation, customerName, isAr, onClose, onOpenCustomerProfile, onSearch, onTheme }) {
  const [open, setOpen] = useState(null);
  const [labels, setLabels] = useState(null);
  const [mine, setMine] = useState([]);
  const [labelName, setLabelName] = useState("");
  const [labelError, setLabelError] = useState("");
  const [notice, setNotice] = useState("");
  const shared = messengerSharedItems(conversation?.messages);
  const conversationId = conversation?.id;

  useEffect(() => {
    if (open !== "labels" || !conversationId || labels !== null) return;
    let live = true;
    Promise.all([
      api("/messenger/labels").catch(() => ({ labels: [] })),
      api(`/conversations/${conversationId}/messenger/labels`).catch(() => ({ labels: [] })),
    ]).then(([all, own]) => {
      if (!live) return;
      setLabels(all.labels || []);
      setMine((own.labels || []).map((l) => String(l.id)));
    });
    return () => { live = false; };
  }, [open, conversationId, labels]);

  async function toggleLabel(label) {
    const id = String(label.id);
    const has = mine.includes(id);
    setLabelError("");
    try {
      if (has) await api(`/conversations/${conversationId}/messenger/labels/${id}`, { method: "DELETE" });
      else await api(`/conversations/${conversationId}/messenger/labels`, { method: "POST", body: { label_id: id } });
      setMine((prev) => (has ? prev.filter((x) => x !== id) : [...prev, id]));
    } catch (e) {
      setLabelError(e?.message || (isAr ? "ميتا رفضت التصنيف" : "Meta refused the label"));
    }
  }

  async function createLabel() {
    const name = labelName.trim();
    if (!name) return;
    setLabelError("");
    try {
      const created = await api("/messenger/labels", { method: "POST", body: { name } });
      setLabels((prev) => [...(prev || []), created]);
      setLabelName("");
    } catch (e) {
      setLabelError(e?.message || (isAr ? "ميتا رفضت إنشاء التصنيف" : "Meta refused the label"));
    }
  }

  async function sendFeedback() {
    setNotice("");
    try {
      await api(`/conversations/${conversationId}/messenger/feedback`, { method: "POST", body: {} });
      setNotice(isAr ? "اتبعث طلب التقييم — رد العميل هيظهر في المحادثة" : "Feedback request sent — the rating will appear in the thread");
    } catch (e) {
      setNotice(e?.message || (isAr ? "تعذر إرسال طلب التقييم" : "Could not send the feedback request"));
    }
  }

  async function handover(action) {
    setNotice("");
    try {
      await api(`/conversations/${conversationId}/messenger/handover`, { method: "POST", body: { action } });
      setNotice(action === "take"
        ? (isAr ? "استلمنا المحادثة من التطبيق التاني" : "Thread control taken back")
        : (isAr ? "طلبنا استلام المحادثة" : "Thread control requested"));
    } catch (e) {
      setNotice(e?.message || (isAr ? "ميتا رفضت التسليم" : "Meta refused the handover"));
    }
  }
  return (
    <div data-testid="messenger-details" className="flex min-h-0 flex-1 flex-col bg-white text-[var(--ms-text)]">
      <div className="flex h-12 shrink-0 items-center justify-end px-3">
        <button type="button" onClick={onClose} aria-label={isAr ? "إغلاق" : "Close"} className="grid h-8 w-8 place-items-center rounded-full text-[var(--ms-secondary)] hover:bg-[var(--ms-hover)]"><X className="h-5 w-5" /></button>
      </div>
      <div className="flex-1 overflow-y-auto px-4 pb-4">
        <div className="flex flex-col items-center gap-3 pb-4">
          <ConversationAvatar conversation={conversation} className="h-[72px] w-[72px] text-[22px]" />
          <h4 className="text-[17px] font-bold" dir="auto">{customerName}</h4>
        </div>
        <div className="flex justify-center gap-3 pb-4">
          {onOpenCustomerProfile && <Action testId="messenger-action-profile" icon={User} label={isAr ? "ملف العميل" : "Profile"} onClick={() => { onClose(); onOpenCustomerProfile(conversation); }} />}
          <Action testId="messenger-action-search" icon={Search} label={isAr ? "بحث" : "Search"} onClick={() => onSearch?.()} />
        </div>
        {SECTIONS(isAr).map((section) => (
          <div key={section.id}>
            <button type="button" data-testid={`messenger-section-${section.id}`} aria-expanded={open === section.id} onClick={() => setOpen(open === section.id ? null : section.id)} className="flex h-11 w-full items-center justify-between rounded-lg px-2 text-[15px] font-semibold hover:bg-[var(--ms-hover)]">
              <span>{section.label}</span>
              <ChevronDown className={cn("h-4 w-4 text-[var(--ms-secondary)] transition-transform", open === section.id && "rotate-180")} />
            </button>
            {open === section.id && (
              <div className="px-2 pb-2 text-[14px]">
                {section.id === "info" && (
                  <div className="space-y-1">
                    <div className="text-[var(--ms-secondary)]">{isAr ? "قناة" : "Channel"}: Messenger</div>
                    <button type="button" data-testid="messenger-send-feedback" onClick={sendFeedback} className="flex h-10 w-full items-center gap-3 rounded-lg px-2 hover:bg-[var(--ms-hover)]">
                      <Star className="h-5 w-5 text-[var(--ms-accent)]" /><span>{isAr ? "اطلب تقييم العميل" : "Ask for a rating"}</span>
                    </button>
                    <button type="button" data-testid="messenger-handover-take" onClick={() => handover("take")} className="flex h-10 w-full items-center gap-3 rounded-lg px-2 hover:bg-[var(--ms-hover)]">
                      <User className="h-5 w-5 text-[var(--ms-accent)]" /><span>{isAr ? "استلم المحادثة هنا" : "Take thread control here"}</span>
                    </button>
                    <button type="button" data-testid="messenger-handover-request" onClick={() => handover("request")} className="flex h-10 w-full items-center gap-3 rounded-lg px-2 hover:bg-[var(--ms-hover)]">
                      <User className="h-5 w-5 text-[var(--ms-accent)]" /><span>{isAr ? "اطلب استلام المحادثة" : "Request thread control"}</span>
                    </button>
                    {notice && <div data-testid="messenger-details-notice" className="px-2 py-1 text-[13px] text-[var(--ms-secondary)]">{notice}</div>}
                  </div>
                )}
                {section.id === "labels" && (
                  <div className="space-y-2" data-testid="messenger-labels">
                    {labels === null ? (
                      <div className="py-2 text-[var(--ms-secondary)]">{isAr ? "بنقرأ التصنيفات من ميتا…" : "Reading labels from Meta…"}</div>
                    ) : labels.length === 0 ? (
                      <div className="py-2 text-[var(--ms-secondary)]">{isAr ? "لا توجد تصنيفات بعد — أنشئ أول تصنيف" : "No labels yet — create the first"}</div>
                    ) : labels.map((label) => (
                      <label key={label.id} className="flex h-10 cursor-pointer items-center gap-3 rounded-lg px-2 hover:bg-[var(--ms-hover)]">
                        <input type="checkbox" data-testid={`messenger-label-${label.id}`} checked={mine.includes(String(label.id))} onChange={() => toggleLabel(label)} />
                        <Tag className="h-4 w-4 text-[var(--ms-accent)]" />
                        <span dir="auto">{label.name}</span>
                      </label>
                    ))}
                    <div className="flex items-center gap-2 px-2">
                      <input value={labelName} onChange={(e) => setLabelName(e.target.value)} placeholder={isAr ? "تصنيف جديد" : "New label"} data-testid="messenger-label-name" className="min-w-0 flex-1 rounded-lg border border-[var(--ms-divider)] px-2 py-1.5 text-[14px] outline-none" />
                      <button type="button" data-testid="messenger-label-create" onClick={createLabel} className="shrink-0 rounded-lg bg-[var(--ms-hover)] px-3 py-1.5 font-semibold">{isAr ? "إنشاء" : "Create"}</button>
                    </div>
                    {labelError && <div className="px-2 text-[13px] text-[var(--ms-danger)]">{labelError}</div>}
                  </div>
                )}
                {section.id === "customize" && (
                  <button type="button" data-testid="messenger-action-theme" onClick={() => onTheme?.()} className="flex h-10 w-full items-center gap-3 rounded-lg px-2 hover:bg-[var(--ms-hover)]">
                    <Palette className="h-5 w-5 text-[var(--ms-accent)]" /><span>{isAr ? "السمة" : "Theme"}</span>
                  </button>
                )}
                {section.id === "media" && (
                  shared.media.length + shared.files.length + shared.links.length === 0 ? (
                    <div data-testid="messenger-shared-empty" className="py-2 text-[var(--ms-secondary)]">{isAr ? "لا توجد وسائط أو ملفات أو روابط بعد" : "No media, files or links yet"}</div>
                  ) : (
                    <div className="space-y-4">
                      {shared.media.length > 0 && (
                        <div className="grid grid-cols-3 gap-1">
                          {shared.media.map((m) => {
                            // F22: a stored `javascript:`/`data:` URL never becomes an <img> src.
                            const src = safeMediaUrl(m.mediaUrl);
                            return src ? <img key={m.id} src={src} alt="" loading="lazy" className="aspect-square w-full rounded object-cover" /> : null;
                          })}
                        </div>
                      )}
                      {shared.files.map((m) => {
                        // F22: an unsafe file URL renders as plain text, never as a link —
                        // a `javascript:` href would run in the staff member's session.
                        const href = isSafeMediaLink(m.mediaUrl) ? m.mediaUrl : null;
                        return href ? (
                          <a key={m.id} href={href} target="_blank" rel="noreferrer" className="block truncate text-[var(--ms-link)]">{m.fileName || m.mediaUrl}</a>
                        ) : (
                          <span key={m.id} className="block truncate text-[var(--ms-secondary)]">{m.fileName || m.mediaUrl}</span>
                        );
                      })}
                      {shared.links.map((l, i) => <a key={`${l.id}-${i}`} href={l.url} target="_blank" rel="noreferrer" className="block truncate text-[var(--ms-link)]" dir="ltr">{l.url}</a>)}
                    </div>
                  )
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
