/**
 * The in-React twin of index.html's inline boot shell: same geometry
 * (248px rail on desktop, title, four cards, panel), so the handoff
 * boot shell -> session check -> real shell never flashes or shifts.
 * ProtectedRoute shows this while /auth/me is in flight instead of the
 * old white-screen spinner; the root Suspense shows it while a dashboard
 * chunk downloads on a hard refresh.
 */
export default function AppShellSkeleton({ variant = "dashboard" }) {
  if (variant === "auth") {
    return (
      <div role="status" aria-label="جارٍ التحميل" data-testid="app-shell-skeleton" className="grid min-h-screen place-items-center bg-background px-4">
        <div className="h-[380px] w-full max-w-[420px] animate-pulse rounded-2xl bg-muted" aria-hidden="true" />
      </div>
    );
  }
  const collapsed = typeof window !== "undefined" && window.localStorage?.getItem("fihrist:collapsed") === "1";
  return (
    <div role="status" aria-label="جارٍ التحميل" data-testid="app-shell-skeleton" className="flex min-h-screen bg-background">
      <div
        aria-hidden="true"
        className={`hidden flex-none bg-sidebar px-4 py-5 lg:block ${collapsed ? "w-[68px]" : "w-[248px]"}`}
      >
        <div className={`mb-7 h-[22px] animate-pulse rounded-lg bg-muted ${collapsed ? "w-8" : "w-24"}`} />
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="mb-[18px] h-3.5 animate-pulse rounded-lg bg-muted" />
        ))}
      </div>
      <div aria-hidden="true" className="min-w-0 flex-1 p-6">
        <div className="mb-5 h-7 w-56 max-w-[60%] animate-pulse rounded-lg bg-muted" />
        <div className="mb-4 grid grid-cols-2 gap-4 xl:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-28 animate-pulse rounded-xl bg-card" />
          ))}
        </div>
        <div className="h-64 animate-pulse rounded-xl bg-card" />
      </div>
    </div>
  );
}
