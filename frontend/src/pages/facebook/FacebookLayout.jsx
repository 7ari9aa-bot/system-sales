import React, { useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { messengerTarget } from "./messengerTarget";
import { InboxProvider, useInbox } from "@/pages/inbox/InboxProvider";
import ChannelSwitcher from "@/components/inbox/ChannelSwitcher";
import FacebookNewPostDialog from "@/components/facebook/FacebookNewPostDialog";
import FbAvatar from "@/components/facebook/FbAvatar";
import { FB } from "@/components/facebook/fbTheme";
import { FbBell, FbChannels, FbChart, FbHome, FbLogo, FbMessenger, FbPlus, FbReels } from "@/components/facebook/fbIcons";
import { cn } from "@/lib/utils";
import { fetchPageActivity, markPageActivityRead } from "@/lib/facebookApi";
import { needsAnswer, useFacebookData } from "./useFacebookData";
import "@/components/inbox/whatsapp/whatsapp-theme.css";
import "@/components/inbox/channel-theme.css";
import "@/components/facebook/facebook.css";

function Badge({ count }) {
  if (!count) return null;
  return (
    <span className="absolute -end-2 -top-1.5 grid h-[18px] min-w-[18px] place-items-center rounded-full px-1 text-[11px] font-bold leading-none text-white" style={{ background: FB.red }}>
      {count > 99 ? "99+" : count}
    </span>
  );
}

/**
 * The small round badge Facebook pins on a notification's avatar, per kind: a blue comment
 * bubble, a red heart for a reaction, a blue page glyph for a post, and so on. Only kinds
 * the Page API/webhook actually delivers get a badge; anything else gets the bell.
 * (Duplicated in FacebookActivityPage — this task may not add a shared module.)
 */
const KIND_BADGE = {
  comment: { bg: "var(--fb-link)", label: { ar: "تعليق", en: "Comment" }, path: "M12 3C6.5 3 2 6.6 2 11c0 2.3 1.2 4.4 3.2 5.8L4.5 21l4.3-2c1 .2 2.1.3 3.2.3 5.5 0 10-3.6 10-8S17.5 3 12 3z" },
  mention: { bg: "var(--fb-green)", label: { ar: "إشارة", en: "Mention" }, path: "M12 2a10 10 0 1 0 4 19.3V18a7 7 0 1 1 3-6.2V14a2 2 0 0 1-4 0v-1.5A3.5 3.5 0 1 0 11.5 16 3.5 3.5 0 0 0 15 12.5V9h-2v1.2A5 5 0 1 0 7 12a5 5 0 0 0 5 5c.8 0 1.6-.2 2.3-.6A4 4 0 0 0 19 14v-2.8A10 10 0 0 0 12 2z" },
  reaction: { bg: "#f33e58", label: { ar: "تفاعل", en: "Reaction" }, path: "M12 21s-7.5-4.7-10-9.3C.4 8.6 2.4 5 5.8 5c2 0 3.4 1.1 4.2 2.4h4C14.8 6.1 16.2 5 18.2 5c3.4 0 5.4 3.6 3.8 6.7C19.5 16.3 12 21 12 21z" },
  post: { bg: "var(--fb-link)", label: { ar: "منشور", en: "Post" }, path: "M6 2h9l5 5v15H6V2zm8 1.5V8h4.5L14 3.5zM8 12h8v2H8v-2zm0 4h8v2H8v-2z" },
  post_edit: { bg: "#f7b125", label: { ar: "تعديل منشور", en: "Post edited" }, path: "M3 17.2V21h3.8L17.9 9.9l-3.8-3.8L3 17.2zM20.7 7.1a1 1 0 0 0 0-1.4l-2.4-2.4a1 1 0 0 0-1.4 0l-1.8 1.8 3.8 3.8 1.8-1.8z" },
  post_delete: { bg: "#65676b", label: { ar: "حذف منشور", en: "Post deleted" }, path: "M6 7h12l-1 14H7L6 7zm3-4h6l1 2h4v2H4V5h4l1-2z" },
  video: { bg: "#7b3fe4", label: { ar: "فيديو", en: "Video" }, path: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zm6 3.5v7l6-3.5-6-3.5z" },
};

export function NotificationTypeBadge({ kind, lang }) {
  const b = KIND_BADGE[kind] || { bg: "var(--fb-link)", label: { ar: "إشعار", en: "Notification" }, path: "M18 9a6 6 0 1 0-12 0c0 7-3 8-3 8h18s-3-1-3-8ZM13.7 21a2 2 0 0 1-3.4 0" };
  const label = b.label[lang === "ar" ? "ar" : "en"];
  return (
    <span data-testid={`fb-notif-badge-${kind || "other"}`} title={label}
      className="absolute -bottom-1 -end-1 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white" style={{ background: b.bg }}>
      <svg width="12" height="12" viewBox="0 0 24 24" fill="#fff" aria-hidden="true"><path d={b.path} /></svg>
      <span className="sr-only">{label}</span>
    </span>
  );
}

/** Close a popover on Escape or a press outside it — Facebook's panels do both. */
function useDismiss(open, close, ref) {
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") close(); };
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) close(); };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, [open, close, ref]);
}

/**
 * Facebook's notifications panel: 360px, hanging from the bell, newest first. It shows what
 * the API gives — comments still waiting for the Page's answer and the Page events the
 * webhook recorded — and every row opens the post it belongs to. "See all" is the full
 * activity page; "Mark all as read" is the server's read mark, the same one that page uses.
 */
function NotificationsPanel({ lang, onClose }) {
  const ar = lang === "ar";
  const { posts, canAct } = useFacebookData();
  const queryClient = useQueryClient();
  const activity = useQuery({
    queryKey: ["facebook", "activity"],
    queryFn: () => fetchPageActivity({ limit: 100 }),
    enabled: canAct,
    staleTime: 60_000,
  });
  const markRead = useMutation({
    mutationFn: markPageActivityRead,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["facebook", "activity"] }),
  });
  const rows = useMemo(() => {
    const out = [];
    for (const post of posts || []) {
      const walk = (list) => (list || []).forEach((c) => {
        if (!c.isPage) out.push({ id: `c:${c.id}`, kind: !c.text && !c.author ? "mention" : "comment", at: c.commentedAt || "", unread: needsAnswer(c), href: `/facebook/posts/${encodeURIComponent(post.id)}`, name: c.author || "", text: c.text || "", when: c.timeLabel || "" });
        walk(c.replies);
      });
      walk(post.comments);
    }
    for (const event of activity.data?.items || []) {
      if (event.kind === "comment") continue; // already above, from the post list
      const at = event.occurred_at ? new Date(event.occurred_at) : null;
      out.push({
        id: `e:${event.id}`, kind: event.kind, at: event.occurred_at || "", unread: !event.read,
        href: event.parent_id ? `/facebook/posts/${encodeURIComponent(event.parent_id)}` : "/facebook/activity",
        name: event.actor_name || "", text: event.summary || "",
        when: at && !Number.isNaN(at.getTime()) ? at.toLocaleString(ar ? "ar-EG" : "en-GB") : "",
      });
    }
    return out.sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 30);
  }, [posts, activity.data, ar]);

  return (
    <section data-testid="fb-notifications-panel" role="dialog" aria-label={ar ? "الإشعارات" : "Notifications"}
      className="fb-pop absolute end-0 top-[calc(100%+6px)] z-30 flex max-h-[calc(100vh-76px)] w-[360px] max-w-[calc(100vw-16px)] flex-col overflow-hidden rounded-lg bg-white shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]"
      style={{ color: FB.text }}>
      <div className="flex items-center justify-between px-4 pb-1 pt-3">
        <h2 className="text-[24px] font-bold leading-7">{ar ? "الإشعارات" : "Notifications"}</h2>
        {canAct && rows.some((r) => r.unread) && (
          <button type="button" data-testid="fb-notif-mark-all" disabled={markRead.isPending}
            onClick={() => markRead.mutate()}
            className="fb-press rounded-md px-2 py-1 text-[13px] font-semibold text-[var(--fb-link)] transition-colors hover:bg-[var(--fb-hover)] disabled:opacity-50">
            {ar ? "تمييز الكل كمقروء" : "Mark all as read"}
          </button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {activity.isLoading && rows.length === 0 && (
          <div role="status" aria-label={ar ? "جارٍ التحميل" : "Loading"} className="space-y-1 p-1">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex items-center gap-3 p-2">
                <span className="fb-skeleton h-14 w-14 shrink-0 rounded-full" />
                <span className="min-w-0 flex-1 space-y-2">
                  <span className="fb-skeleton block h-3 w-4/5 rounded" />
                  <span className="fb-skeleton block h-3 w-2/5 rounded" />
                </span>
              </div>
            ))}
          </div>
        )}
        {!activity.isLoading && rows.length === 0 && (
          <p className="px-3 py-8 text-center text-[15px]" style={{ color: FB.text2 }}>
            {ar ? "لا إشعارات بعد. عندما يعلّق أحد على منشورات الصفحة ستراه هنا." : "No notifications yet. When someone comments on the Page's posts, you'll see it here."}
          </p>
        )}
        <ul>
          {rows.map((r) => (
            <li key={r.id}>
              <Link to={r.href} onClick={onClose}
                className={cn("flex items-center gap-3 rounded-lg p-2 transition-colors hover:bg-[var(--fb-hover)] active:bg-[var(--ms-divider)]", r.unread && "bg-[var(--fb-blue-soft)]/50")}>
                <span className="relative shrink-0">
                  <FbAvatar src="" name={r.name} size="h-14 w-14" />
                  <NotificationTypeBadge kind={r.kind} lang={lang} />
                </span>
                <span className="min-w-0 flex-1 text-[15px] leading-5" style={{ color: r.unread ? FB.text : FB.text2 }}>
                  {r.kind === "mention" && !r.text
                    ? <span className="font-semibold">{ar ? "أشار إليك أحدهم" : "Someone mentioned you"}</span>
                    : <span dir="auto">{r.name && <b>{r.name} </b>}{r.kind === "comment" ? (ar ? "علّق: " : "commented: ") : ""}<span dir="auto">{r.text}</span></span>}
                  {r.when && <span className="mt-0.5 block text-[13px] font-medium" style={{ color: r.unread ? FB.blue : FB.text2 }}>{r.when}</span>}
                </span>
                {r.unread && <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: FB.blue }} role="img" aria-label={ar ? "غير مقروء" : "Unread"} />}
              </Link>
            </li>
          ))}
        </ul>
      </div>
      <Link to="/facebook/activity" onClick={onClose} data-testid="fb-notif-see-all"
        className="fb-press border-t px-4 py-2.5 text-center text-[15px] font-semibold text-[var(--fb-link)] transition-colors hover:bg-[var(--fb-hover)]"
        style={{ borderColor: FB.divider }}>
        {ar ? "عرض كل الإشعارات" : "See all notifications"}
      </Link>
    </section>
  );
}

const circleBtn = "fb-press relative grid h-10 w-10 place-items-center rounded-full bg-[var(--ms-divider)] text-[var(--ms-text)] transition-colors duration-150 hover:bg-[var(--fb-hover-2)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]";

/** Facebook's top bar, limited to what the Pages API lets a Page do. */
function TopBar({ onCreate }) {
  const { lang, unreadMessages, unanswered, pageName, pageAvatar, canAct } = useFacebookData();
  const { pathname } = useLocation();
  const { setActiveChannel, channels } = useInbox();
  const navigate = useNavigate();
  const ar = lang === "ar";
  const [panel, setPanel] = useState(null); // "notifications" | "profile" | null
  const barRef = useRef(null);
  useDismiss(panel !== null, () => setPanel(null), barRef);

  // Unread Page events join the waiting comments on the bell, the way Facebook counts both.
  const activity = useQuery({
    queryKey: ["facebook", "activity"],
    queryFn: () => fetchPageActivity({ limit: 100 }),
    enabled: canAct,
    staleTime: 60_000,
  });
  const bellCount = (unanswered || 0) + (activity.data?.unread || 0);

  const tabs = [
    { to: "/facebook/posts", label: ar ? "المنشورات" : "Posts", active: pathname === "/facebook" || pathname.startsWith("/facebook/posts"), Icon: FbHome },
    { to: "/facebook/reels", label: ar ? "الريلز والستوري" : "Reels and Stories", active: pathname.startsWith("/facebook/reels"), Icon: FbReels },
    { to: "/facebook/insights", label: ar ? "الإحصاءات" : "Insights", active: pathname.startsWith("/facebook/insights"), Icon: FbChart },
  ];
  const activeIdx = tabs.findIndex((t) => t.active);

  return (
    <header ref={barRef} className="relative z-20 flex shrink-0 flex-wrap items-center gap-x-2 border-b bg-white px-3 shadow-[0_1px_2px_rgba(0,0,0,0.1)] sm:h-14 sm:flex-nowrap" style={{ borderColor: FB.divider }}>
      <NavLink to="/facebook/posts" aria-label={ar ? "الصفحة الرئيسية" : "Home"} className="fb-press my-2 shrink-0 rounded-full transition-transform hover:scale-105 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)] sm:my-0"><FbLogo size={40} /></NavLink>
      <nav aria-label={ar ? "تنقل فيسبوك" : "Facebook navigation"} className="relative order-last flex h-12 w-full min-w-0 items-stretch border-t sm:order-none sm:mx-auto sm:h-full sm:w-[330px] sm:border-t-0" style={{ borderColor: FB.divider }}>
        {tabs.map(({ to, label, active, Icon }) => (
          <NavLink key={to} to={to} aria-label={label} title={label} aria-current={active ? "page" : undefined}
            className={cn(
              "group relative grid min-w-0 flex-1 place-items-center rounded-lg transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--fb-link)]",
              active ? "text-[var(--fb-link)]" : "text-[var(--ms-secondary)] hover:bg-[var(--fb-hover)]",
            )}>
            <span className="transition-transform duration-150 group-hover:scale-110 group-active:scale-90"><Icon filled={active} size={26} /></span>
          </NavLink>
        ))}
        {/* One underline that slides to the active tab instead of blinking between tabs. */}
        {activeIdx >= 0 && (
          <span aria-hidden="true" data-testid="fb-tab-underline"
            className="pointer-events-none absolute bottom-0 h-[3px] rounded-t-full transition-all duration-300 ease-out"
            style={{ background: FB.blue, width: `${100 / tabs.length}%`, insetInlineStart: `${(activeIdx * 100) / tabs.length}%` }} />
        )}
      </nav>
      <div className="relative ms-auto flex shrink-0 items-center gap-2">
        {onCreate && (
          <button type="button" onClick={onCreate} aria-label={ar ? "إنشاء منشور" : "Create post"} title={ar ? "إنشاء منشور" : "Create post"} className={circleBtn}>
            <FbPlus size={20} />
          </button>
        )}
        <NavLink to="/inbox" aria-label={ar ? "كل القنوات" : "All channels"} title={ar ? "كل القنوات" : "All channels"} className={circleBtn}>
          <FbChannels size={20} />
        </NavLink>
        <button type="button" data-testid="fb-messenger-link" onClick={() => { const target = messengerTarget(channels); if (target.kind === "channel") setActiveChannel(target.id); else navigate(target.path); }} aria-label="Messenger" title={messengerTarget(channels).kind === "channel" ? (ar ? "افتح قناة ماسنجر" : "Open the Messenger channel") : (ar ? "ماسنجر غير متصل، اربطه من القنوات" : "Messenger is not connected, connect it in Channels")} className={circleBtn}>
          <FbMessenger size={20} /><Badge count={unreadMessages} />
        </button>
        <button type="button" data-testid="fb-notifications-bell" aria-label={ar ? "الإشعارات" : "Notifications"} title={ar ? "الإشعارات" : "Notifications"}
          aria-haspopup="dialog" aria-expanded={panel === "notifications"}
          onClick={() => setPanel((p) => (p === "notifications" ? null : "notifications"))}
          className={cn(circleBtn, panel === "notifications" && "bg-[var(--ms-selected)] text-[var(--fb-link)] hover:bg-[var(--ms-selected)]")}>
          <FbBell filled={panel === "notifications"} size={20} /><Badge count={bellCount} />
        </button>
        {/* The Page avatar is a real menu, like Facebook's profile button: the Page's own
            tools, every entry a working route — never a dead button. */}
        <button type="button" data-testid="fb-profile-button" aria-haspopup="menu" aria-expanded={panel === "profile"}
          aria-label={pageName ? `${pageName} — ${ar ? "أدوات الصفحة" : "Page tools"}` : (ar ? "أدوات الصفحة" : "Page tools")}
          title={pageName}
          onClick={() => setPanel((p) => (p === "profile" ? null : "profile"))}
          className="fb-press grid h-10 w-10 shrink-0 place-items-center overflow-hidden rounded-full bg-[var(--ms-selected)] text-[15px] font-bold text-[var(--fb-link)] ring-[var(--fb-link)] transition-shadow duration-150 hover:ring-2 focus-visible:outline-none focus-visible:ring-2">
          {pageAvatar ? <img src={pageAvatar} alt="" className="h-full w-full object-cover" /> : (pageName || "F").slice(0, 1)}
        </button>
        {panel === "notifications" && <NotificationsPanel lang={lang} onClose={() => setPanel(null)} />}
        {panel === "profile" && (
          <section data-testid="fb-profile-menu" role="menu" aria-label={ar ? "أدوات الصفحة" : "Page tools"}
            className="fb-pop absolute end-0 top-[calc(100%+6px)] z-30 w-[300px] max-w-[calc(100vw-16px)] rounded-lg bg-white p-2 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]"
            style={{ color: FB.text }}>
            <Link to="/facebook/posts" role="menuitem" onClick={() => setPanel(null)}
              className="fb-press mb-1 flex items-center gap-3 rounded-lg p-2 shadow-[0_1px_2px_rgba(0,0,0,0.15)] transition-colors hover:bg-[var(--fb-hover)]">
              <span className="grid h-10 w-10 shrink-0 place-items-center overflow-hidden rounded-full bg-[var(--ms-selected)] text-[15px] font-bold text-[var(--fb-link)]">
                {pageAvatar ? <img src={pageAvatar} alt="" className="h-full w-full object-cover" /> : (pageName || "F").slice(0, 1)}
              </span>
              <span className="min-w-0">
                <span className="block truncate text-[17px] font-semibold leading-5" dir="auto">{pageName || (ar ? "صفحة فيسبوك" : "Facebook Page")}</span>
                <span className="block text-[13px]" style={{ color: FB.text2 }}>{ar ? "عرض منشورات الصفحة" : "See the Page's posts"}</span>
              </span>
            </Link>
            {[
              { to: "/facebook/reels", label: ar ? "الريلز والستوري" : "Reels and Stories" },
              { to: "/facebook/activity", label: ar ? "الإشعارات" : "Notifications" },
              { to: "/facebook/insights", label: ar ? "الإحصاءات" : "Insights" },
              { to: "/settings/channels", label: ar ? "إعدادات القنوات" : "Channel settings" },
            ].map((item) => (
              <Link key={item.to} to={item.to} role="menuitem" onClick={() => setPanel(null)}
                className="fb-press block rounded-lg px-3 py-2.5 text-[15px] font-medium transition-colors hover:bg-[var(--fb-hover)]">
                {item.label}
              </Link>
            ))}
          </section>
        )}
      </div>
      {!canAct && <span className="sr-only">demo</span>}
    </header>
  );
}

function FacebookShell() {
  const { lang, canAct, live, pageError, pageRefetch, posts } = useFacebookData();
  const [errorDismissed, setErrorDismissed] = useState(false);
  const { channels, unreadByChannel, setActiveChannel, activeChannel, t } = useInbox();
  const [creating, setCreating] = useState(false);
  const ar = lang === "ar";
  return (
    <div dir="ltr" className="grid h-full min-h-0 grid-cols-[minmax(0,1fr)_52px] overflow-hidden">
      <div dir={ar ? "rtl" : "ltr"} data-testid="facebook-app" className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden" style={{ background: FB.bg, color: FB.text, fontFamily: FB.font }}>
        <TopBar onCreate={canAct ? () => setCreating(true) : null} />
        {(pageError || live.error) && !errorDismissed && (
          <div role="alert" className="flex flex-wrap items-center gap-3 border-b bg-white px-4 py-2 text-[13px]" style={{ borderColor: FB.divider, color: FB.red }}>
            <span className="min-w-0 flex-1">{posts.length
              ? (ar ? "تعذّر تحديث بعض بيانات الصفحة، والمعروض آخر نسخة وصلتنا." : "Some Page data could not refresh; showing the last copy we received.")
              : (pageError || live.error)}</span>
            <button type="button" data-testid="fb-error-retry" className="shrink-0 font-semibold underline"
              onClick={() => { setErrorDismissed(false); void pageRefetch(); void live.refresh(); }}>
              {ar ? "إعادة المحاولة" : "Retry"}
            </button>
            <button type="button" aria-label={ar ? "إغلاق" : "Dismiss"} className="shrink-0 font-semibold"
              onClick={() => setErrorDismissed(true)}>×</button>
          </div>
        )}
        <main className="min-h-0 min-w-0 flex-1 overflow-hidden"><Outlet /></main>
      </div>
      {/* Same channel strip as the inbox, pinned to the physical right edge whatever the language direction. */}
      <aside className="z-10 flex min-h-0 min-w-0 flex-col items-center border-l border-border/80 bg-card" aria-label={t("inbox.title")}>
        <ChannelSwitcher channels={channels} active={activeChannel} unreadByChannel={unreadByChannel} onSelect={setActiveChannel} />
      </aside>
      {creating && canAct && <FacebookNewPostDialog lang={lang} pageName={pageName} pageAvatar={pageAvatar} onPublish={live.publish} onClose={() => setCreating(false)} />}
    </div>
  );
}

export default function FacebookLayout() {
  return (
    <InboxProvider>
      <FacebookShell />
    </InboxProvider>
  );
}
