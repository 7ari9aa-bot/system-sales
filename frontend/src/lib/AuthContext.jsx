import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api, clearStoredScope, consumePrimedSessionCheck, getTokens, setTokens, setWorkspaceScope, prefetchDashboard, ApiError } from "@/lib/api";
import { activeApp, rememberLastApp, forgetLastApp, userApps } from "@/lib/apps";
import { consumeGoogleSignInMarker } from "@/lib/googleAuth";
import { queryClientInstance } from "@/lib/query-client";
import { currentVisitorId } from "@/lib/visitorId";
import { setShopCurrency } from "@/cashier/lib/format";

/** مصادقة حقيقية على /auth/* — login و register و logout و me.
 *  بيتحمل مرة واحدة: لو فيه توكنات بيجيب /auth/me، ولو فشلت بيمسح
 *  الجلسة. مفيش Base44 ولا Google — المصادقة من الـbackend فقط. */

export const AuthContext = createContext(null);

/** Remember which app this browser is in, so the next sign-in goes straight
 *  to it. The stored id only counts when it still matches one of the
 *  account's own apps (lib/apps.js), so a stale id from another account
 *  on a shared machine can never pick a shop. Module-level on purpose:
 *  the session callbacks below keep their empty dep arrays. */
function noteActiveApp(me) {
  const app = activeApp(me);
  if (app) rememberLastApp(app.id);
}

export function useOptionalAuth() {
  return useContext(AuthContext);
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [isLoadingAuth, setLoadingAuth] = useState(() => Boolean(getTokens()));
  const [authError, setAuthError] = useState(null);
  const navigate = useNavigate();

  // A Google sign-in lands with ?google_signed_in=1 (the backend's callback
  // redirect carries it on success only). The marker is consumed once, on
  // mount, before the session check below: if the session it proves is
  // confirmed, the stored scope — which belonged to whoever signed in last —
  // is forgotten. A returning session lands with no marker and keeps its
  // remembered workspace; clearing in checkUserAuth generally would wipe
  // it on every returning session.
  const googleSignInRef = useRef(false);

  // Every amount on every screen is written in the shop's own currency. Whenever the signed-in
  // user changes (login, switch of shop, logout) the sign follows; the active app's tenant
  // decides it — a multi-app account is no longer currency-less because it has two shops.
  useEffect(() => {
    const app = activeApp(user);
    const tenant = app ? user?.tenants?.find((t) => t.id === app.tenant_id) : null;
    setShopCurrency(tenant?.currency ?? (user?.tenants?.length === 1 ? user.tenants[0].currency : undefined));
  }, [user]);

  /** Switch apps in one click — never a logout (design §3). The scope moves
   *  to the new app's workspace, the caches are cleared by setWorkspaceScope,
   *  and the dashboard reloads under the new app. */
  const switchApp = useCallback(async (app, destination = "/dashboard") => {
    if (!app?.id) return null;
    rememberLastApp(app.id);
    setWorkspaceScope({ workspaceId: app.workspace_id || app.tenant_id || null, locationId: null });
    try {
      if (app.vertical) window.localStorage.setItem("fihrist_active_sector", app.vertical);
    } catch {
      /* private mode: the session context resolves the sector instead */
    }
    const tenant = user?.tenants?.find((t) => t.id === app.tenant_id);
    if (tenant?.currency) setShopCurrency(tenant.currency);
    navigate(destination);
    return app;
  }, [navigate, user]);

  const checkUserAuth = useCallback(async () => {
    // Round 5, UX-M5: capture the Google flag synchronously at check
    // start and reset the ref at once. Reading it only when /auth/me
    // resolves meant a failed check never reset it, and a remount
    // between start and resolve (StrictMode double effects) could
    // overwrite it before the success branch ever read it.
    const wasGoogle = googleSignInRef.current;
    googleSignInRef.current = false;
    if (!getTokens()) {
      setUser(null);
      setAuthError(null);
      setLoadingAuth(false);
      return false;
    }
    setLoadingAuth(true);
    try {
      const me = await (consumePrimedSessionCheck() ?? api("/auth/me"));
      setUser(me);
      setAuthError(null);
      noteActiveApp(me);
      if (wasGoogle) {
        // The Google sign-in is proven by the session just confirmed.
        clearStoredScope();
      }
      // Dashboard data only warms where the dashboard is actually next —
      // a signed-in visitor reading marketing pages should not pull it.
      if (/^\/(dashboard|login|register|choose-app|apps|setup)(\/|$)/.test(window.location.pathname)) {
        prefetchDashboard();
      }
      return true;
    } catch (error) {
      setUser(null);
      if (error?.status === 401 || error?.code === "unauthorized") {
        setTokens(null);
        clearStoredScope();
        setAuthError({ type: "auth_required" });
      } else if (error?.code === "user_not_registered") {
        setTokens(null);
        clearStoredScope();
        setAuthError({ type: "user_not_registered" });
      } else {
        // A network/server failure is not proof that a saved session expired.
        setAuthError({ type: "auth_unavailable", message: error?.message });
      }
      return false;
    } finally {
      setLoadingAuth(false);
    }
  }, []);

  useEffect(() => {
    googleSignInRef.current = consumeGoogleSignInMarker();
    void checkUserAuth();
  }, [checkUserAuth]);

  const login = useCallback(async (email, password, captchaToken) => {
    // A scope stored in this browser belonged to whoever signed in last: a
    // new account that inherits it is refused on every dashboard card with
    // "workspace not available for this tenant". Forget it — but only once
    // the sign-in is proven: clearing before the request wiped a legitimate
    // remembered workspace on a mere typo'd password.
    let data;
    try {
      data = await api("/auth/login", {
        method: "POST",
        body: captchaToken ? { email, password, captcha_token: captchaToken } : { email, password },
      });
    } catch (error) {
      if (error?.code === "mfa_required") {
        // The password was right (the server only issues a challenge for
        // it), so the previous account's scope is stale from here on.
        clearStoredScope();
        const challengeId = error?.details?.challenge_id ?? error?.details?.challengeId;
        if (challengeId) return { requiresMfa: true, challengeId };
        throw new ApiError("The server requires MFA but did not return a challenge ID.", {
          status: error.status,
          code: error.code,
        });
      }
      throw error;
    }
    if (!data?.access_token || !data?.refresh_token) {
      throw new ApiError("The server returned an incomplete login response.", { code: "invalid_token_pair" });
    }
    clearStoredScope();
    setTokens({ access_token: data.access_token, refresh_token: data.refresh_token });
    const me = await api("/auth/me");
    setUser(me);
    setAuthError(null);
    noteActiveApp(me);
    prefetchDashboard(); // بعد الدخول: البيانات بتتحمل قبل ما الداشبورد يفتح
    return me;
  }, []);

  const verifyMfa = useCallback(async (challengeId, code) => {
    // Same rule as login: only a proven sign-in forgets the stored scope —
    // a wrong authenticator code must not wipe the remembered workspace.
    const data = await api("/auth/mfa/verify", {
      method: "POST",
      body: { challenge_id: challengeId, code },
    });
    if (!data?.access_token || !data?.refresh_token) {
      throw new ApiError("The server returned an incomplete login response.", { code: "invalid_token_pair" });
    }
    clearStoredScope();
    setTokens({ access_token: data.access_token, refresh_token: data.refresh_token });
    const me = await api("/auth/me");
    setUser(me);
    setAuthError(null);
    noteActiveApp(me);
    prefetchDashboard();
    return me;
  }, []);

  const register = useCallback(async (payload) => {
    // Attribution: tell the server which tracked visitor is signing up. Omitted when this
    // browser was never tracked; the server also drops a malformed value, so this can
    // never make a signup fail.
    const visitor_id = currentVisitorId();
    const body = visitor_id ? { ...payload, visitor_id } : payload;
    const data = await api("/auth/register", { method: "POST", body });
    if (data?.access_token) {
      // Same stale-scope rule as login: a fresh account starts unscoped —
      // but only once the sign-in is proven. Clearing before the request
      // wiped the previous account's scope on a 422 / duplicate email /
      // network failure (round 5, UX-M1 — the exact M10 pattern fixed
      // for login and verifyMfa).
      clearStoredScope();
      setTokens({ access_token: data.access_token, refresh_token: data.refresh_token });
      const me = await api("/auth/me");
      setUser(me);
      setAuthError(null);
      noteActiveApp(me);
      return me;
    }
    return null;
  }, []);

  /** Re-read the signed-in account after a write to it (a profile picture, for
   * instance) so the UI shows the server's value rather than a local guess. */
  const refreshUser = useCallback(async () => {
    const me = await api("/auth/me");
    setUser(me);
    return me;
  }, []);

  const logout = useCallback(async () => {
    // كوكي الـrefresh هي اللي بتعرف السيرفر بالجلسة — الجسم فاضي، والسيرفر
    // بيلغي عائلة التوكن ويمسح الكوكي بنفسه. الشبكة الواقعة ما تمنعش الخروج.
    try {
      await api("/auth/logout", { method: "POST", body: {} });
    } catch {
      /* الشبكة غير متاحة — نكمل الخروج */
    }
    setTokens(null);
    // The next person to sign in on this machine must not inherit this
    // account's workspace/branch choice (see login above).
    clearStoredScope();
    forgetLastApp();
    // The registration sector must not leak into the next account (A38).
    try { window.localStorage.removeItem("fihrist_active_sector"); } catch { /* noop */ }
    setUser(null);
    // Tenant-data cache teardown happens inside setTokens(null) (api.js) —
    // kept explicit here so the logout path reads self-contained.
    queryClientInstance.clear();
  }, []);

  const navigateToLogin = useCallback(() => navigate("/login"), [navigate]);

  const value = {
    user,
    isAuthenticated: Boolean(user),
    isLoadingAuth,
    isLoadingPublicSettings: false,
    authChecked: !isLoadingAuth,
    authError,
    // The account's apps (one per workspace) and the one it is in now.
    apps: userApps(user),
    activeApp: activeApp(user),
    switchApp,
    checkUserAuth,
    login,
    verifyMfa,
    register,
    refreshUser,
    logout,
    navigateToLogin,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
