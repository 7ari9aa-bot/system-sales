import React, { useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { Menu } from "lucide-react";
import ActivitySetupGate from "@/applications/apparel/components/setup/ActivitySetupGate";
import AppGate from "@/components/dashboard/AppGate";
import Sidebar from "@/components/dashboard/Sidebar";
import { cn } from "@/lib/utils";
import { useI18n } from "@/lib/i18n";

/**
 * The shop application's own chrome.
 *
 * The till used to be drawn inside the platform's dashboard shell: a sidebar whose groups were
 * written in the code (the assistant, analytics, the website), a home row pointing at the
 * platform dashboard, and a top banner belonging to the platform. A merchant who bought one
 * application saw the platform's menu around it.
 *
 * Here the application owns its frame: the navigation is only what the server's shell answer
 * lists for this shop, the brand row is the shop's own name, and the account menu is the same
 * one every screen uses. Nothing about the platform dashboard is drawn inside the shop.
 *
 * A fixed-height work surface (the till, returns, exchanges) keeps the page still and lets the
 * table scroll inside it, exactly as it did under /cashier.
 */
const WORK_SURFACE = /^\/(apparel|cashier)\/(pos|returns|exchanges)\/?$/;

export default function ApparelShell({ title }) {
  const { pathname } = useLocation();
  const { lang } = useI18n();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    if (typeof window === "undefined") return false;
    return localStorage.getItem("fihrist:collapsed") === "1";
  });
  const fixed = WORK_SURFACE.test(pathname);

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try { localStorage.setItem("fihrist:collapsed", next ? "1" : "0"); } catch {}
      return next;
    });
  };

  return (
    <div data-dashboard-theme-scope className="min-h-screen bg-background">
      <Sidebar
        apparelOnly
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        collapsed={collapsed}
        onToggleCollapse={toggleCollapsed}
      />
      <div className={cn("transition-[padding] duration-300", collapsed ? "lg:pl-[68px]" : "lg:pl-[248px]")}>
        <div className="flex h-12 items-center gap-3 px-4 sm:px-6">
          <button
            type="button"
            onClick={() => setSidebarOpen(true)}
            aria-label={lang === "ar" ? "فتح القائمة" : "Open navigation menu"}
            className="grid h-9 w-9 place-items-center rounded-lg border border-border text-muted-foreground hover:bg-surface lg:hidden"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-[13.5px] font-medium text-muted-foreground truncate">{title}</span>
        </div>
        {/* First-run "what kind of shop is this?" — the same gate the rest of the app uses. */}
        <ActivitySetupGate />
        <main
          className={cn(
            "w-full min-w-0",
            fixed ? "h-[calc(100dvh-48px)] overflow-hidden px-2 py-2 sm:px-3 lg:h-dvh" : "px-4 py-4 sm:px-6 lg:px-8 lg:py-6",
          )}
        >
          {/* A screen this shop cannot open gets one sentence and one way forward. */}
          <AppGate>
            <Outlet />
          </AppGate>
        </main>
      </div>
    </div>
  );
}
