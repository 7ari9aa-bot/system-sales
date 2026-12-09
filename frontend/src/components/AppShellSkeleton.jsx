/**
 * The in-React twin of index.html's inline boot shell: same geometry
 * (248px rail on desktop, title, four cards, panel), so the handoff
 * boot shell -> session check -> real shell never flashes or shifts.
 * ProtectedRoute shows this while /auth/me is in flight instead of the
 * old white-screen spinner; the root Suspense shows it while a dashboard
 * chunk downloads on a hard refresh.
 *
 * Colours are the boot shell's explicit palette, NOT theme tokens
 * (the background/muted/card/sidebar utilities): this skeleton renders
 * OUTSIDE [data-dashboard-theme-scope], where --background is white,
 * --card is white and --muted is overridden by a hex value that makes
 * hsl(var(--muted)) invalid — so the token version painted a pure
 * white screen with transparent bars (measured live 2026-12-09:
 * skeleton background rgb(255,255,255), bar rgba(0,0,0,0)). Explicit
 * values (the .bsk-* classes in index.css) keep the twin
 * identical to the inline shell in both themes.
 */
export default function AppShellSkeleton({ variant = "dashboard" }) {
  if (variant === "auth") {
    return (
      <div role="status" aria-label="جارٍ التحميل" data-testid="app-shell-skeleton" className="grid min-h-screen place-items-center px-4 bsk-bg">
        <div className="h-[380px] w-full max-w-[420px] animate-pulse rounded-2xl bsk-card" aria-hidden="true" />
      </div>
    );
  }
  const collapsed = typeof window !== "undefined" && window.localStorage?.getItem("fihrist:collapsed") === "1";
  return (
    <div role="status" aria-label="جارٍ التحميل" data-testid="app-shell-skeleton" className="flex min-h-screen bsk-bg">
      <div
        aria-hidden="true"
        className={`hidden flex-none px-4 py-5 lg:block bsk-rail ${collapsed ? "w-[68px]" : "w-[248px]"}`}
      >
        <div className={`mb-7 h-[22px] animate-pulse rounded-lg bsk-bar ${collapsed ? "w-8" : "w-24"}`} />
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="mb-[18px] h-3.5 animate-pulse rounded-lg bsk-bar" />
        ))}
      </div>
      <div aria-hidden="true" className="min-w-0 flex-1 p-6">
        <div className="mb-5 h-7 w-56 max-w-[60%] animate-pulse rounded-lg bsk-bar" />
        <div className="mb-4 grid grid-cols-2 gap-4 xl:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-28 animate-pulse rounded-xl bsk-card" />
          ))}
        </div>
        <div className="h-64 animate-pulse rounded-xl bsk-card" />
      </div>
    </div>
  );
}
