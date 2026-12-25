import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, UserMinus, UserRound } from "lucide-react";
import { cn } from "@/lib/utils";
import { assigneeLabel } from "@/lib/inboxAssignment";

const WORDS = {
  ar: {
    assign: "إسناد المحادثة",
    assignToMe: "إسناد إليّ",
    unassign: "إلغاء الإسناد",
    assigning: "جارٍ الإسناد…",
    team: "أعضاء الفريق",
    rosterFailed: "تعذر تحميل أعضاء الفريق.",
    rosterEmpty: "لا أعضاء آخرين في الفريق.",
    rules: "قواعد الإسناد التلقائي",
  },
  en: {
    assign: "Assign conversation",
    assignToMe: "Assign to me",
    unassign: "Unassign",
    assigning: "Assigning…",
    team: "Team members",
    rosterFailed: "Could not load team members.",
    rosterEmpty: "No other team members.",
    rules: "Automatic assignment rules",
  },
};

/**
 * Who owns this conversation, and the menu that changes it: assign to me,
 * assign to a team member, or unassign. One thin FIHRIST control in the
 * chat header of every channel — the channel's own header, bubbles and
 * composer are untouched. It reports the choice through ``onAssign`` and
 * stays open when that resolves false, so a refusal keeps its context
 * next to the error the caller shows; the label always reads the
 * assignee the server last confirmed.
 */
export default function AssignmentMenu({
  conversation,
  assignees = [],
  assigneesError = "",
  currentUserId = null,
  lang = "ar",
  assigning = false,
  onAssign,
  onOpen,
  initialOpen = false,
  className = "",
}) {
  const w = WORDS[lang] || WORDS.en;
  const [open, setOpen] = useState(initialOpen);
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
  const assigneeUserId = conversation?.assigneeUserId || null;
  const label = assigneeLabel(assignees, assigneeUserId, currentUserId, lang);
  const colleagues = (assignees || []).filter((member) => member.id !== currentUserId);

  useEffect(() => {
    if (!open) return undefined;
    rootRef.current?.querySelector("[role='menu'] button:not([disabled])")?.focus({ preventScroll: true });
    function onKey(event) {
      if (event.key === "Escape") {
        event.stopPropagation();
        setOpen(false);
        buttonRef.current?.focus({ preventScroll: true });
        return;
      }
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      const items = [...(rootRef.current?.querySelectorAll("[role='menu'] button:not([disabled])") || [])];
      if (!items.length) return;
      event.preventDefault();
      const at = items.indexOf(document.activeElement);
      items[(at + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length].focus({ preventScroll: true });
    }
    function onDown(event) {
      if (rootRef.current && !rootRef.current.contains(event.target)) setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open]);

  useEffect(() => { setOpen(false); }, [conversation?.id]);

  async function choose(userId) {
    if (assigning || !conversation) return;
    const done = await onAssign?.(conversation, userId);
    if (done !== false) {
      setOpen(false);
      buttonRef.current?.focus({ preventScroll: true });
    }
  }

  const item = "flex w-full items-center gap-2.5 px-3.5 py-2 text-start text-[13px] text-foreground hover:bg-surface focus-visible:bg-surface focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50";

  return (
    <div ref={rootRef} className={cn("relative shrink-0", className)}>
      <button
        ref={buttonRef}
        type="button"
        data-testid="assignment-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-busy={assigning || undefined}
        aria-label={`${w.assign}: ${label}`}
        title={`${w.assign}: ${label}`}
        onClick={() => {
          if (!open) onOpen?.();
          setOpen((value) => !value);
        }}
        className="flex max-w-[180px] items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
      >
        <UserRound className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
        <span className="truncate">{assigning ? w.assigning : label}</span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      </button>
      {open && (
        <div
          role="menu"
          aria-label={w.assign}
          data-testid="assignment-menu"
          dir={lang === "ar" ? "rtl" : "ltr"}
          className="absolute end-0 top-full z-40 mt-1.5 w-60 max-w-[calc(100vw-16px)] overflow-hidden rounded-xl border border-border bg-card py-1.5 shadow-lg"
        >
          <div className="px-3.5 pb-1 pt-1.5 text-[11.5px] font-semibold text-muted-foreground">{w.assign}</div>
          <button
            type="button"
            role="menuitem"
            data-testid="assign-to-me"
            disabled={assigning || !currentUserId || assigneeUserId === currentUserId}
            className={item}
            onClick={() => void choose(currentUserId)}
          >
            <UserRound className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="flex-1">{w.assignToMe}</span>
            {assigneeUserId && assigneeUserId === currentUserId && <Check className="h-4 w-4 shrink-0" aria-hidden="true" />}
          </button>
          <div className="px-3.5 pb-1 pt-2 text-[11.5px] font-semibold text-muted-foreground">{w.team}</div>
          {colleagues.length ? (
            <div className="max-h-56 overflow-y-auto">
              {colleagues.map((member) => (
                <button
                  key={member.id}
                  type="button"
                  role="menuitem"
                  data-testid={`assign-to-${member.id}`}
                  disabled={assigning || assigneeUserId === member.id}
                  className={item}
                  onClick={() => void choose(member.id)}
                >
                  <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-surface text-[11px] font-semibold text-muted-foreground" aria-hidden="true">
                    {String(member.name || "?").trim().charAt(0) || "?"}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{member.name}</span>
                  {assigneeUserId === member.id && <Check className="h-4 w-4 shrink-0" aria-hidden="true" />}
                </button>
              ))}
            </div>
          ) : (
            <p className="px-3.5 py-1.5 text-[12px] text-muted-foreground">
              {assigneesError || w.rosterEmpty}
            </p>
          )}
          {assigneeUserId && (
            <>
              <div className="mx-3.5 my-1.5 border-t border-border" aria-hidden="true" />
              <button
                type="button"
                role="menuitem"
                data-testid="assign-unassign"
                disabled={assigning}
                className={item}
                onClick={() => void choose(null)}
              >
                <UserMinus className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                <span className="flex-1">{w.unassign}</span>
              </button>
            </>
          )}
          <div className="mx-3.5 my-1.5 border-t border-border" aria-hidden="true" />
          <a href="/inbox/assignment-rules" role="menuitem" className={item}>
            <span className="flex-1">{w.rules}</span>
          </a>
        </div>
      )}
    </div>
  );
}
