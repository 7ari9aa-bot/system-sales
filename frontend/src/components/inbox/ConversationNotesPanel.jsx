import React, { useCallback, useEffect, useRef, useState } from "react";
import { Send, StickyNote, X } from "lucide-react";
import { api } from "@/lib/api";

const WORDS = {
  ar: {
    title: "ملاحظات داخلية",
    hint: "يراها فريقك فقط، ولا تصل إلى العميل أبدًا.",
    placeholder: "اكتب ملاحظة للفريق…",
    mention: "تنبيه عضو من الفريق",
    send: "إضافة الملاحظة",
    sending: "جارٍ الإضافة…",
    empty: "لا ملاحظات داخلية على هذه المحادثة بعد.",
    loading: "جارٍ تحميل الملاحظات…",
    loadFailed: "تعذّر تحميل الملاحظات الداخلية.",
    sendFailed: "تعذّر إضافة الملاحظة.",
    close: "إغلاق الملاحظات الداخلية",
    teamMember: "عضو الفريق",
  },
  en: {
    title: "Internal notes",
    hint: "Only your team sees these; they never reach the customer.",
    placeholder: "Write a note for the team…",
    mention: "Notify a team member",
    send: "Add note",
    sending: "Adding…",
    empty: "No internal notes on this conversation yet.",
    loading: "Loading notes…",
    loadFailed: "Could not load internal notes.",
    sendFailed: "Could not add the note.",
    close: "Close internal notes",
    teamMember: "Team member",
  },
};

/**
 * Internal notes on one conversation, with @mentions. A FIHRIST panel
 * beside the channel's own chat — the channel header, bubbles and
 * composer are untouched, and a note is never a message: the server
 * stores it apart so no outbound path can send it to the customer.
 */
export default function ConversationNotesPanel({
  conversationId,
  channel,
  lang = "ar",
  currentUserId = null,
  onClose,
}) {
  const w = WORDS[lang] || WORDS.en;
  const [notes, setNotes] = useState([]);
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [body, setBody] = useState("");
  const [mentioned, setMentioned] = useState([]);
  const [sending, setSending] = useState(false);
  // One idempotency key per draft, held until the server confirms the
  // note: a retry after a lost response replays the same key and gets the
  // note it already created instead of posting a duplicate.
  const draftKeyRef = useRef(null);

  const load = useCallback(async () => {
    if (!conversationId) return;
    setLoading(true);
    try {
      const [noteData, memberData] = await Promise.all([
        api(`/conversations/${conversationId}/notes`),
        api(
          channel
            ? `/inbox/assignees?channel=${encodeURIComponent(channel)}`
            : "/inbox/assignees"
        ),
      ]);
      setNotes(Array.isArray(noteData) ? noteData : []);
      setMembers(
        (Array.isArray(memberData) ? memberData : []).filter(
          (member) => member.id !== currentUserId
        )
      );
      setError("");
    } catch (e) {
      setError(e?.message || w.loadFailed);
    } finally {
      setLoading(false);
    }
  }, [conversationId, channel, currentUserId]);

  useEffect(() => {
    load();
  }, [load]);

  // A draft key belongs to one conversation: carrying it to another would
  // replay the first conversation's note there.
  useEffect(() => {
    draftKeyRef.current = null;
  }, [conversationId]);

  async function submit(event) {
    event.preventDefault();
    if (!body.trim() || sending) return;
    setSending(true);
    setError("");
    if (!draftKeyRef.current) {
      draftKeyRef.current =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random()}`;
    }
    try {
      const note = await api(`/conversations/${conversationId}/notes`, {
        method: "POST",
        body: {
          body: body.trim(),
          mentioned_user_ids: mentioned,
          idempotency_key: draftKeyRef.current,
        },
      });
      draftKeyRef.current = null;
      setNotes((current) =>
        current.some((existing) => existing.id === note.id) ? current : [...current, note]
      );
      setBody("");
      setMentioned([]);
    } catch (e) {
      setError(e?.message || w.sendFailed);
    } finally {
      setSending(false);
    }
  }

  return (
    <section
      aria-label={w.title}
      data-testid="conversation-notes-panel"
      className="flex max-h-[45%] shrink-0 flex-col border-b border-border bg-surface"
      dir={lang === "ar" ? "rtl" : "ltr"}
    >
      <div className="flex items-center gap-2 px-4 pt-3">
        <StickyNote className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
        <h3 className="text-[13px] font-semibold text-foreground">{w.title}</h3>
        <span className="text-[11.5px] text-muted-foreground">{w.hint}</span>
        <button
          type="button"
          onClick={onClose}
          aria-label={w.close}
          className="ms-auto grid h-8 w-8 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-card"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {loading ? (
          <p className="text-[12.5px] text-muted-foreground">{w.loading}</p>
        ) : notes.length === 0 ? (
          <p className="text-[12.5px] text-muted-foreground">{w.empty}</p>
        ) : (
          <ul className="space-y-2.5">
            {notes.map((note) => (
              <li key={note.id} className="rounded-xl border border-border bg-card px-3.5 py-2.5">
                <div className="flex flex-wrap items-baseline gap-x-2 text-[11.5px] text-muted-foreground">
                  <span className="font-semibold text-foreground">
                    {note.author_name || w.teamMember}
                  </span>
                  {note.mentions?.length > 0 && (
                    <span>
                      {note.mentions
                        .map((mention) => `@${mention.name || w.teamMember}`)
                        .join(" ")}
                    </span>
                  )}
                </div>
                <p className="mt-1 whitespace-pre-wrap text-[13px] text-foreground">{note.body}</p>
              </li>
            ))}
          </ul>
        )}
        {error && (
          <p role="alert" className="mt-2 text-[12.5px] text-destructive">
            {error}
          </p>
        )}
      </div>
      <form onSubmit={submit} className="space-y-2 px-4 pb-3">
        {members.length > 0 && (
          <fieldset>
            <legend className="mb-1.5 text-[11.5px] font-medium text-muted-foreground">
              {w.mention}
            </legend>
            <div className="flex flex-wrap gap-1.5">
              {members.map((member) => (
                <label
                  key={member.id}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px]"
                >
                  <input
                    type="checkbox"
                    checked={mentioned.includes(member.id)}
                    onChange={() =>
                      setMentioned((current) =>
                        current.includes(member.id)
                          ? current.filter((id) => id !== member.id)
                          : [...current, member.id]
                      )
                    }
                  />
                  @{member.name}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="flex items-end gap-2">
          <textarea
            value={body}
            onChange={(event) => setBody(event.target.value)}
            placeholder={w.placeholder}
            aria-label={w.placeholder}
            rows={2}
            maxLength={4000}
            className="min-w-0 flex-1 resize-none rounded-xl border border-border bg-card px-3 py-2 text-[13px] text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
          />
          <button
            type="submit"
            disabled={sending || !body.trim()}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-primary px-3.5 py-2 text-[12.5px] font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" aria-hidden="true" />
            {sending ? w.sending : w.send}
          </button>
        </div>
      </form>
    </section>
  );
}
