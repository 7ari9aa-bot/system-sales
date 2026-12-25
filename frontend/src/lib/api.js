/** عميل الـAPI الحقيقي — بيتكلم مع الـFastAPI backend (نفس عقود /api/v1).
 *  الجلسة بتعيش في HttpOnly cookies (XSS مش شايفها) وبتتجدد تلقائياً عند
 *  401 — الجافاسكريبت مش بتمسك التوكنات أصلاً، بس بتردد قيمة الـcsrf.
 *  الفلوس بتوصل نصوص Decimal فلازم تتطبع زي ما هي — مفيش floats. */

/** نظام الحارس — ضد الأخطاء الصامتة (مراجع نصي: lib/guardian.js). */
import { guardianReport } from "./guardian";

const API = import.meta.env.VITE_API_URL ?? "/api/v1";

export const API_PREFIX = "/api/v1";

/** سياق النشاط والفرع اللي الطلب بيشتغل جواه.
 *
 *  الـbackend بيتحقق من X-Workspace-Id وX-Location-Id ويقدر يعزل بيانات
 *  نشاطين في نفس الحساب — لكنه ما يقدرش يعزل حاجة العميل ما بيبعتهاش. قبل
 *  كده كل طلب كان بيوصل بلا سياق، فالعزل كان موجود في القاعدة ومش مستخدم.
 *
 *  الاختيار بيتحفظ عشان يفضل بعد الريفريش، والخادم هو اللي بيحسمه في كل طلب:
 *  القيمة هنا اختيار مش صلاحية، ومستخدم بلا عضوية في النشاط بيترفض بـ403. */
const SCOPE_KEYS = { workspace: "fihrist:workspace-id", location: "fihrist:location-id" };

function readStoredScope(kind) {
  try {
    return window.localStorage.getItem(SCOPE_KEYS[kind]) || null;
  } catch {
    return null;
  }
}

export function getWorkspaceScope() {
  return { workspaceId: readStoredScope("workspace"), locationId: readStoredScope("location") };
}

export function setWorkspaceScope({ workspaceId, locationId } = {}) {
  try {
    if (workspaceId) window.localStorage.setItem(SCOPE_KEYS.workspace, workspaceId);
    else window.localStorage.removeItem(SCOPE_KEYS.workspace);
    if (locationId) window.localStorage.setItem(SCOPE_KEYS.location, locationId);
    else window.localStorage.removeItem(SCOPE_KEYS.location);
  } catch {
    /* private mode: the request simply goes out unscoped */
  }
  // بيانات النشاط القديم ما تعيش بعد التبديل: كاش الذاكرة وTanStack Query
  // الاتنين بيتنضفوا قبل أي طلب جديد، وإلا أول شاشة بعد التبديل تعرض نشاط تاني.
  invalidateCache();
  import("./query-client")
    .then(({ queryClientInstance }) => queryClientInstance.clear())
    .catch(() => {});
  // Mounted shell pieces (sidebar badges) must re-read under the NEW
  // scope: they mounted once and the cache they painted from was just
  // cleared, so without this signal they kept the previous app's
  // numbers until a full reload (loading-review2).
  try {
    window.dispatchEvent(new CustomEvent("fihrist:scope-changed"));
  } catch {
    /* non-browser caller */
  }
}

/** Forget the stored business/branch choice entirely (both keys).
 *
 *  Called on login, logout and session teardown, and automatically when the
 *  server refuses the stored scope: a workspace id saved for a previous
 *  account must never be sent with the next account's requests, or every
 *  dashboard card answers 403 "workspace not available for this tenant"
 *  (the stale-scope bug that stranded a brand-new account in Dec 2026).
 *  Deliberately NOT called from setTokens(null): the refresh path funnels
 *  through setTokens(null) on success, and a renewed session must keep its
 *  scope — only the explicit session-change paths clear it. */
export function clearStoredScope() {
  try {
    window.localStorage.removeItem(SCOPE_KEYS.workspace);
    window.localStorage.removeItem(SCOPE_KEYS.location);
  } catch {
    /* private mode: nothing was stored */
  }
}

function scopeHeaders() {
  const { workspaceId, locationId } = getWorkspaceScope();
  return {
    ...(workspaceId ? { "X-Workspace-Id": workspaceId } : {}),
    ...(locationId ? { "X-Location-Id": locationId } : {}),
  };
}

export function apiUrl(path) {
  const rel = path.startsWith(API_PREFIX) ? path.slice(API_PREFIX.length) : path;
  if (API.startsWith("/")) {
    const base = API.replace(/\/+$/, "");
    const apiPath = base.endsWith(API_PREFIX) ? base : `${base}${API_PREFIX}`;
    return `${apiPath}${rel}`;
  }
  const parsed = new URL(API, window.location.origin);
  const basePath = parsed.pathname.replace(/\/+$/, "");
  const apiPath = basePath.endsWith(API_PREFIX) ? basePath : `${basePath}${API_PREFIX}`;
  return `${parsed.origin}${apiPath}${rel}`;
}

/** الجلسة تعيش في HttpOnly cookies يمسحها logout على السيرفر — الجافاسكريبت
 *  مش شايفة غير csrf_token (مش HttpOnly) عشان تردده كعنوان X-CSRF-Token.
 *  وجوده = فيه جلسة؛ وgetTokens/setTokens بفضلوا بنفس الأسماء عشان
 *  AuthContext ما يتغيرش مفهومياً: بيلقوا الجلسة وبيمسحوها. */
function hasSessionCookie() {
  return /(?:^|;\s*)csrf_token=[^;]+/.test(document.cookie);
}

function clearSessionCookie() {
  document.cookie = "csrf_token=; Max-Age=0; path=/api/v1";
}

export function getTokens() {
  return hasSessionCookie() ? { session: true } : null;
}

export function setTokens(tokens) {
  if (!tokens) clearSessionCookie();
  // Never let a response cached under one session survive a session change.
  invalidateCache();
  if (!tokens) {
    // TanStack Query's cache is tenant data (catalog, customers, sales,
    // held carts). invalidateCache() only clears the custom memory cache
    // above — a live query cache means the NEXT login on a shared machine
    // renders the PREVIOUS tenant's data without any request. Every teardown
    // path (logout, 401, refresh-unavailable) funnels through setTokens(null).
    // Imported lazily to keep module-load order independent. The clear is
    // async by nature: a re-login that repopulates the cache before the
    // clear lands simply triggers a refetch (never a leak — the wiped cache
    // is repopulated from the NEW session's own requests). Failures here are
    // bookkeeping only; the AuthContext logout path clears synchronously too.
    import("./query-client")
      .then(({ queryClientInstance }) => queryClientInstance.clear())
      .catch(() => {});
  }
}

export class ApiError extends Error {
  constructor(
    message,
    { status = 0, code = null, retryable = false, details = null, workspaceUnavailable = false } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryable = retryable;
    this.details = details;
    /** True when the server refused the stored workspace/location scope
     *  (code `workspace_unavailable`): the scope was already cleared by
     *  api() — the caller only has to show the picker, never retry. */
    this.workspaceUnavailable = workspaceUnavailable;
  }
}

/** Is this failure the server refusing the stored workspace/location scope?
 *  Keyed on the stable `workspace_unavailable` code the backend sends since
 *  the scope fix; the prose match is only for servers that predate the code,
 *  because the message a merchant reads is Arabic now. */
const WORKSPACE_UNAVAILABLE_MESSAGES = new Set([
  "workspace not available for this tenant",
  "location not available for this tenant",
  "location is not in the requested workspace",
  "no access grant for this workspace",
  "no access grant for this location",
  "مساحة العمل غير متاحة لهذا المتجر.",
  "الفرع غير متاح لهذا المتجر.",
  "الفرع لا ينتمي إلى مساحة العمل المطلوبة.",
  "لا تملك صلاحية الوصول إلى مساحة العمل هذه.",
  "لا تملك صلاحية الوصول إلى هذا الفرع.",
]);

export function isWorkspaceUnavailableError(error) {
  if (!error) return false;
  if (error.code === "workspace_unavailable" || error.workspaceUnavailable) return true;
  return (
    error.status === 403 &&
    typeof error.message === "string" &&
    WORKSPACE_UNAVAILABLE_MESSAGES.has(error.message.trim())
  );
}

/** Per-request time limits. A hung server or a dead mobile connection must
 *  surface as a retryable error instead of an endless spinner. Uploads get a
 *  longer budget because the body itself takes time to send. */
export const REQUEST_TIMEOUT_MS = 20_000;
export const UPLOAD_TIMEOUT_MS = 60_000;

/** Deploy-restart ride-out for idempotent reads. Production runs ONE API
 *  instance whose start command runs `alembic upgrade head` before uvicorn
 *  opens the port, so every merge opens a window where the gateway answers
 *  502/503/504 (or the connection dies) for several seconds — ops alerts
 *  2026-12-11 13:27Z: HTTP 503 on /dashboard six seconds after the deploy
 *  completed, then a 20s timeout on /facebook/posts while the single
 *  worker was still warming. A GET is safe to repeat, so it retries with
 *  backoff across that window instead of surfacing a fault; mutations and
 *  real 500s never retry. Only the final failure is reported to ops. */
export const TRANSIENT_RETRY_DELAYS_MS = [1_200, 3_000, 6_000];
const GATEWAY_STATUSES = new Set([502, 503, 504]);

function sleepAbortable(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(Object.assign(new Error("The request was aborted"), { name: "AbortError" }));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(Object.assign(new Error("The request was aborted"), { name: "AbortError" }));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/** fetch with a deadline. Aborts when `timeoutMs` elapses or when the caller's
 *  own `signal` aborts (route change, unmount). A timeout becomes
 *  ApiError(code "timeout", retryable); a caller abort is re-thrown untouched
 *  so `AbortError` handling in components keeps working. */
export async function fetchWithTimeout(url, init = {}, timeoutMs = REQUEST_TIMEOUT_MS) {
  const { signal: callerSignal, ...rest } = init;
  // Already cancelled by the caller: do not send a request nobody will read.
  if (callerSignal?.aborted) {
    throw Object.assign(new Error("The request was aborted"), { name: "AbortError" });
  }
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onCallerAbort = () => controller.abort();
  if (callerSignal) callerSignal.addEventListener("abort", onCallerAbort, { once: true });
  try {
    return await fetch(url, { ...rest, signal: controller.signal });
  } catch (error) {
    if (timedOut) {
      throw new ApiError("انتهت مهلة الطلب. حاول مرة أخرى", {
        status: 0,
        code: "timeout",
        retryable: true,
      });
    }
    throw error;
  } finally {
    clearTimeout(timer);
    callerSignal?.removeEventListener("abort", onCallerAbort);
  }
}

/** A caller-initiated abort is not a failure to report or to translate. */
function isCallerAbort(error) {
  return error?.name === "AbortError";
}

/** Public auth requests intentionally omit a saved bearer token and refresh. */
export async function publicApi(path, { method = "POST", body } = {}) {
  let res;
  try {
    res = await fetchWithTimeout(apiUrl(path), {
      method,
      cache: "no-store",
      credentials: "include", // الـSet-Cookie بتاع الدخول مالوش لازمة من غيره
      headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError("تعذّر الوصول إلى الخادم (شبكة)", {
      status: 0,
      code: "network",
      retryable: true,
    });
  }

  if (res.status === 204) return null;
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* Empty/non-JSON responses are handled by the status below. */
  }
  if (!res.ok) {
    const raw = data?.error?.message ?? data?.detail;
    throw new ApiError(typeof raw === "string" ? raw : `HTTP ${res.status}`, {
      status: res.status,
      code: data?.error?.code ?? null,
      retryable: data?.error?.retryable ?? res.status >= 500,
      details: data?.error?.details ?? data?.details ?? null,
    });
  }
  return data;
}

/** قيمة الـcsrf من document.cookie — نفس اللي السيرفر حطه في الكوكي،
 *  وبتتردد كعنوان X-CSRF-Token على كل طلب تعديل (double-submit):
 *  مصادقة الكوكي بتعيد فتح باب CSRF، والعنوان ده هو الباب المقفول.
 *  مصدّرة عشان الطلبات اللي بتستخدم fetch الخام (زي معاينة الصوت، اللي
 *  بترجع audio مش JSON) تبعت نفس العنوان — طلب تعديل من غيره بيرجع 403
 *  حتى لو الجلسة سليمة. */
export function csrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

let refreshInFlight = null;

// A credential problem is not a permission problem: the first is answered by
// renewing the session and retrying, the second must never refresh. The server
// says which with a stable code (errors.py: UnauthenticatedError,
// SessionRevokedError, AccountInactiveError). The old English message set is
// kept only for a server that predates the codes — never match on prose alone:
// the message a merchant reads is Arabic now, so prose matching stops matching.
const AUTHENTICATION_DENIAL_CODES = new Set([
  "unauthenticated",
  "session_revoked",
  "account_inactive",
]);

const AUTHENTICATION_DENIAL_MESSAGES = new Set([
  "missing bearer token",
  "wrong token type",
  "invalid token",
  "account is inactive",
  "session revoked by password reset",
]);

function isAuthenticationFailure(status, code, message) {
  if (status === 401 || code === "unauthorized") return true;
  if (AUTHENTICATION_DENIAL_CODES.has(String(code ?? ""))) return true;
  return status === 403
    && code === "permission_denied"
    && AUTHENTICATION_DENIAL_MESSAGES.has(String(message ?? "").trim().toLowerCase());
}

async function refreshTokens() {
  if (refreshInFlight) return refreshInFlight;
  const csrfBefore = csrfToken();
  const task = (async () => {
    // Cross-tab lock: every tab shares one cookie jar, so two tabs
    // refreshing at once present the SAME refresh token; the server reads
    // the second as reuse and revokes every session (151 production
    // token_reuse_detected events). Serialize across tabs, and if the
    // csrf cookie changed while we waited, another tab already refreshed
    // — the access cookie is new, so retry without refreshing again.
    const run = async () => {
    if (!hasSessionCookie()) return false;
    if (csrfBefore && csrfToken() !== csrfBefore) return true;
    let res;
    try {
      const csrf = csrfToken();
      res = await fetchWithTimeout(apiUrl("/auth/refresh"), {
        method: "POST",
        credentials: "include",
        // Cookie-sourced refresh owes the double-submit CSRF header,
        // like every other cookie mutation.
        headers: {
          "Content-Type": "application/json",
          ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        },
        body: JSON.stringify({}), // الكوكي هو اللي بيمرر التوكن
      });
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError("تعذّر تجديد الجلسة بسبب مشكلة في الشبكة", {
        status: 0,
        code: "network",
        retryable: true,
      });
    }
    if (res.status >= 500 || res.status === 403 || res.status === 429) {
      // 403 = csrf rotated by another tab's refresh; 429 = session bucket
      // busy. Neither means the session is dead — returning false here
      // cleared the session cookie and logged the user out.
      throw new ApiError(`تعذّر تجديد الجلسة (HTTP ${res.status})`, {
        status: res.status,
        code: "refresh_unavailable",
        retryable: true,
      });
    }
    if (!res.ok) return false;
    try {
      const data = await res.json();
      if (!data?.access_token) return false;
      // الكوكي الجديدة نزلت مع الرد (Set-Cookie) — invalidateCache بس
      setTokens(null);
      return true;
    } catch {
      throw new ApiError("استجابة تجديد الجلسة غير صالحة", {
        status: res.status,
        code: "refresh_response_invalid",
        retryable: true,
      });
    }
    };
    if (typeof navigator !== "undefined" && navigator.locks?.request) {
      return navigator.locks.request("fihrist-auth-refresh", run);
    }
    return run();
  })();
  refreshInFlight = task;
  try {
    return await task;
  } finally {
    if (refreshInFlight === task) refreshInFlight = null;
  }
}

/** نداء API عام — يرمي ApiError، ويجدد التوكن مرة واحدة عند انتهائه. */
export async function api(path, {
  method = "GET",
  body,
  rawBody = false,
  // "text" for the CSV export: the success body is not JSON, and parsing
  // it as JSON threw away a perfectly good file.
  responseType = "json",
  contentType,
  retry = true,
  headers = {},
  signal,
  timeoutMs,
  netRetry = true,
  attempt = 0,
} = {}) {
  const isMutation = method !== "GET";
  const deadline = timeoutMs ?? (rawBody ? UPLOAD_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
  const csrf = isMutation ? csrfToken() : null;
  let res;
  try {
    res = await fetchWithTimeout(apiUrl(path), {
      method,
      signal,
      credentials: "include", // كوكي الجلسة (HttpOnly) بتمشي مع كل طلب
      headers: {
        ...(body !== undefined && !rawBody ? { "Content-Type": "application/json" } : {}),
        ...(contentType ? { "Content-Type": contentType } : {}),
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
        ...scopeHeaders(),
        ...headers,
      },
      ...(body !== undefined ? { body: rawBody ? body : JSON.stringify(body) } : {}),
    }, deadline);
  } catch (networkErr) {
    // The caller cancelled on purpose (unmount, newer search): not a failure.
    if (isCallerAbort(networkErr)) throw networkErr;
    // فشل الشبكة (الخادم وايقف، انقطاع نت، اعتراض) — أخطر أنواع الفشل
    // الصامت لأن مفيش status أصلاً: لازم يتسجل زي أي قراءة فاشلة.
    // A read that lands in the deploy-restart window fails at the network
    // layer or times out behind the warming single worker. Retry the
    // idempotent GET with backoff (a timeout only once: it already burned
    // the full deadline) and report only if every attempt fails.
    const timedOut = networkErr instanceof ApiError && networkErr.code === "timeout";
    if (
      method === "GET" && netRetry
      && attempt < TRANSIENT_RETRY_DELAYS_MS.length
      && (!timedOut || attempt === 0)
      && (!(networkErr instanceof ApiError) || timedOut)
    ) {
      await sleepAbortable(TRANSIENT_RETRY_DELAYS_MS[attempt], signal);
      return api(path, {
        method, body, rawBody, contentType, retry, headers, signal, timeoutMs,
        netRetry, attempt: attempt + 1, responseType,
      });
    }
    if (networkErr instanceof ApiError) {
      if (shouldReportFailure(method, path, networkErr)) reportFailure(path, networkErr);
      throw networkErr;
    }
    const err = new ApiError("تعذّر الوصول إلى الخادم (شبكة)", {
      status: 0,
      code: "network",
      retryable: true,
    });
    if (shouldReportFailure(method, path, err)) reportFailure(path, err);
    throw err;
  }

  let errorMessage = `HTTP ${res.status}`;
  let errorCode = null;
  let errorDetails = null;
  if (!res.ok) {
    try {
      const data = await res.json();
      const raw = data?.error?.message ?? data?.detail;
      if (typeof raw === "string") errorMessage = raw;
      errorCode = data?.error?.code ?? null;
      errorDetails = data?.error?.details ?? data?.details ?? null;
    } catch {
      /* بدون جسم JSON */
    }
  }

  // The gateway itself answered 502/503/504: no API instance was up (the
  // deploy-restart window above), so this is not an application error.
  // Ride it out with the same backoff, honouring Retry-After when sent.
  // An application error carries our envelope code (e.g. Meta refusing a
  // request is a 502 external_provider_error from a live instance): that
  // answer is final, so it surfaces at once instead of after the backoff.
  if (
    method === "GET" && netRetry
    && GATEWAY_STATUSES.has(res.status)
    && !errorCode
    && attempt < TRANSIENT_RETRY_DELAYS_MS.length
  ) {
    const retryAfter = Number(res.headers?.get?.("Retry-After"));
    const delay = Number.isFinite(retryAfter) && retryAfter > 0
      ? Math.min(retryAfter * 1000, 10_000)
      : TRANSIENT_RETRY_DELAYS_MS[attempt];
    await sleepAbortable(delay, signal);
    return api(path, {
      method, body, rawBody, contentType, retry, headers, signal, timeoutMs,
      netRetry, attempt: attempt + 1, responseType,
    });
  }

  const authenticationFailure = isAuthenticationFailure(res.status, errorCode, errorMessage);
  const inactiveAccount =
    errorCode === "account_inactive"
    || errorMessage.trim().toLowerCase() === "account is inactive";

  if (authenticationFailure && retry && !inactiveAccount) {
    let ok;
    try {
      ok = await refreshTokens();
    } catch (refreshError) {
      if (shouldReportFailure(method, path, refreshError)) reportFailure(path, refreshError);
      throw refreshError;
    }
    if (ok) return api(path, { method, body, rawBody, contentType, retry: false, headers, signal, timeoutMs, netRetry, attempt, responseType });
    setTokens(null);
  }

  // Missing credentials, a rejected refresh token, or an inactive account
  // must become a terminal auth state. AuthContext handles 401/unauthorized
  // by clearing the session and returning the user to the login route.
  if (authenticationFailure && (!retry || inactiveAccount)) {
    setTokens(null);
  }

  if (!res.ok) {
    // قاعدة الحارس: أي قراءة (GET) فاشلة برا مسار المصادقة مش بتنطّي —
    // بتتسجل في الحارس حتى لو المُستهلك قبض الخطأ وعرض صفير فاضي.
    // فشل المصادقة المتوقع (بيانات دخول غلط) بيتعرض في الفورم نفسه.
    // A refused scope is stale by definition: the stored workspace/location
    // belonged to another account (or a grant that no longer exists), so the
    // scope is forgotten HERE, once, for every caller — no dashboard card
    // has to remember to do it, and the next request goes out unscoped
    // (tenant-wide) instead of repeating the same 403.
    const workspaceUnavailable = isWorkspaceUnavailableError({
      status: res.status,
      code: errorCode,
      message: errorMessage,
    });
    if (workspaceUnavailable) clearStoredScope();
    const err = new ApiError(errorMessage, {
      status: authenticationFailure ? 401 : res.status,
      code: authenticationFailure ? "unauthorized" : errorCode,
      retryable: res.status >= 500,
      details: errorDetails,
      workspaceUnavailable,
    });
    if (shouldReportFailure(method, path, err)) {
      reportFailure(path, err);
    }
    throw err;
  }
  const data = res.status === 204 ? null : responseType === "text" ? await res.text() : await res.json();
  // Mutations can change any derived dashboard view. Clear cached reads so the
  // next screen load cannot present the pre-mutation value as current.
  if (method !== "GET") invalidateCache();
  return data;
}

/* ---------------------------------------------------------- الكاش اللحظي */

/** كاش بمدة صلاحية في الذاكرة: الاستجابة الحديثة تُستخدم مباشرة، وبعد
 *  انتهاء المدة يبدأ طلب جديد. النداءات المتزامنة لنفس المسار تتجمع
 *  في طلب واحد (in-flight dedupe). */
const cache = new Map(); // path -> { data, at }
const inflight = new Map(); // path -> Promise
const cacheSubscribers = new Map(); // path -> Set<callback>
let cacheGeneration = 0;

/**
 * Observe a cached path: the callback receives fresh data whenever a
 * (re)validation lands. SWR used to refresh the cache behind mounted
 * consumers' backs — they painted the stale value and never re-read,
 * so e.g. sidebar badges froze at their first paint (loading-review2).
 */
export function subscribeCache(path, callback) {
  if (!cacheSubscribers.has(path)) cacheSubscribers.set(path, new Set());
  cacheSubscribers.get(path).add(callback);
  return () => cacheSubscribers.get(path)?.delete(callback);
}

function storeCache(path, data) {
  cache.set(path, { data, at: Date.now() });
  for (const callback of cacheSubscribers.get(path) ?? []) {
    try {
      callback(data);
    } catch {
      /* a broken subscriber must not break the cache */
    }
  }
}

export const DEFAULT_TTL_MS = 30_000;

/** Which failures does the owner need to see?
 *  - Any method: the network is down, the request timed out, or the SERVER failed (5xx).
 *    A failed payment or save is exactly as serious as a failed read.
 *  - GET only: any other non-OK status (kept as before). For writes, a 4xx is the user's own
 *    input being refused (wrong password, duplicate email, validation) and would drown the
 *    Errors page in noise.
 *  Auth endpoints stay out: a wrong password is an expected outcome, not a fault. */
export function shouldReportFailure(method, path, err) {
  const status = err?.status ?? 0;
  // An expired/absent session (401 "login required") is an expected auth
  // state handled by the login redirect — on ANY page, not just /auth/*.
  // Reporting it pages the operator for every logged-out dashboard visit.
  if (isAuthenticationFailure(status, err?.code, err?.message)) return false;
  // Network/timeout/server failures are faults even on auth endpoints: hiding
  // them made real /auth/register outages invisible to ops (2026-12-13).
  // Expected auth outcomes (wrong password 401, validation 422) stay silent.
  if (status === 0 || status >= 500) return true;
  if (path.startsWith("/auth/")) return false;
  return method === "GET";
}

/** الفشل في أي قراءة بيتسجل في الحارس قبل ما يرجع للمُستهلك —
 *  الـhooks اللي بتقبض الخطأ في catch بتاعها مش بتقدر تخفيه. */
function reportFailure(path, err) {
  guardianReport({
    kind: "api",
    source: path,
    message: err?.message || String(err),
    status: err?.status || null,
  });
}

/** تبليغ عن فشل خلفي — طلبات الـprefetch وإعادة التحقق اللي بتشتغل
 *  ورا ظهر الكاش. المُستهلك مش شايف الطلب ده أصلًا، فلو فشل لازم
 *  يوصل للحارس بدل ما ينطّي من غير أي أثر. فيها تهدئة لكل مسار:
 *  مسار بيفشل مرار في حلقة ضيقة بيتبلّغ مرة واحدة في النافذة، عشان
 *  الكونسول وشارة الحارس ما يغرقوش في تكرار لنفس الخبر. التبليغ هنا
 *  طبقة ضمان مش اعتماد على شروط التسجيل جوة الدالة api نفسها،
 *  فأي فشل بيعدي من هنا حتى لو اتغيرت شروط التسجيل دي، والحارس
 *  بيدمج الأحداث المكررة لوحده فمفيش ضغط على الشارة. */
const BACKGROUND_REPORT_COOLDOWN_MS = 30_000;
const backgroundReportAt = new Map(); // path -> last report timestamp

function reportBackgroundFailure(path, err) {
  const now = Date.now();
  if (now - (backgroundReportAt.get(path) ?? 0) < BACKGROUND_REPORT_COOLDOWN_MS) return;
  backgroundReportAt.set(path, now);
  reportFailure(path, err);
}

export function invalidateCache(prefix) {
  // A pre-mutation GET may still be pending. Invalidate its generation and
  // detach it so the next consumer starts a fresh request instead of reusing
  // the old promise. The older promise may finish, but cannot repopulate cache.
  // `prefix` may be one path prefix or a list of them (scoped invalidation:
  // a sale moves analytics/orders/customers/stock, not the AI threads or
  // the channel settings another screen is holding).
  const prefixes = prefix == null ? null : Array.isArray(prefix) ? prefix : [prefix];
  const matches = (key) => !prefixes || prefixes.some((p) => key.startsWith(p));
  cacheGeneration += 1;
  for (const key of cache.keys()) {
    if (matches(key)) cache.delete(key);
  }
  for (const key of inflight.keys()) {
    if (matches(key)) inflight.delete(key);
  }
}

/** قراءة لحظية من الكاش — بترجع data أو null. */
export function peekCache(path) {
  return cache.get(path)?.data ?? null;
}

/**
 * The dashboard overview read, on ONE stable path. No timezone parameter:
 * the server resolves the tenant's own zone when none is named
 * (analytics/routers/overview.py: caller -> tenants.timezone -> deployment),
 * and the response carries that zone back for the previous-window read.
 * The client used to guess a zone (stored country first, then the
 * dashboard's tenant zone once it arrived), so whenever the two differed
 * the hook requested the overview TWICE and threw the first answer away —
 * a wasted request in the dashboard's critical path (UX pass Part 2,
 * finding 11). Prefetch and hook share this constant so the warmed cache
 * key is always the requested one.
 */
export const OVERVIEW_PATH = "/analytics/overview?days=30";

/**
 * Start the session check before React mounts. main.jsx calls this while
 * the dictionary chunk is still parsing; AuthContext consumes the same
 * promise instead of issuing /auth/me only after first render — on a hard
 * refresh that serialised entry -> dictionary -> me -> page chunk -> data.
 * One-shot: consumed once, never reused for a later re-check.
 */
let primedSessionCheck = null;
export function primeSessionCheck() {
  if (!getTokens()) return null;
  if (!primedSessionCheck) {
    primedSessionCheck = api("/auth/me");
    // AuthContext attaches its own handlers when it consumes this; the
    // catch here only keeps an unconsumed failure from going unhandled.
    primedSessionCheck.catch(() => {});
  }
  return primedSessionCheck;
}
export function consumePrimedSessionCheck() {
  const primed = primedSessionCheck;
  primedSessionCheck = null;
  return primed;
}

export function prefetchDashboard() {
  // Above-the-fold reads start now; the AI reads (usage/approvals/agents)
  // feed below-the-fold cards and the needs-attention strip, so they wait
  // for idle instead of competing with the KPI reads through the proxy.
  // Their hooks fetch on mount regardless (same apiCached keys), so this
  // only stops the prefetch itself from adding pressure at boot.
  // The apparel homepage reads ONE payload (/analytics/homepage); the
  // generic dashboard+overview pair only feeds the non-apparel fallback,
  // whose hook fetches on mount when that sector actually renders.
  // Prefetching all three here taxed every apparel boot with two heavy
  // analytics reads nobody painted (perf majors 2026-12-25).
  const critical = ["/analytics/homepage"];
  const deferred = ["/ai/usage/summary"];
  // NOTE: `/analytics/summary` was prefetched here but nothing reads it —
  // no page, hook or component fetches that path — so it was a request
  // whose response nobody ever used. Dropped, not moved.
  const warm = (paths) => {
    for (const p of paths) {
      // الـprefetch خلفي بحت: فشله مينفعش يكسر التحميل الأولي للبيانات،
      // بس لازم يتشاف — التبليغ بيمر على الحارس بتهدئة لكل مسار.
      apiCached(p).catch((err) => reportBackgroundFailure(p, err));
    }
  };
  warm(critical);
  if (typeof window !== "undefined" && typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(() => warm(deferred), { timeout: 3000 });
  } else if (typeof window !== "undefined" && typeof window.setTimeout === "function") {
    window.setTimeout(() => warm(deferred), 1200);
  } else {
    warm(deferred);
  }
}

/**
 * Warm the analytics cards payload (same apiCached key fetchAnalytics
 * reads) so the data request overlaps the chunk download / navigation
 * instead of starting only after entry -> dictionary -> auth -> chunk
 * -> mount. Period mirrors usePeriodState's default/URL value.
 */
export function prefetchAnalytics(period = "7d") {
  const safe = ["today", "7d", "30d", "90d", "month"].includes(period) ? period : "7d";
  const path = `/analytics/cards?period=${safe}`;
  apiCached(path).catch((err) => reportBackgroundFailure(path, err));
}

export function apiCached(path, { ttlMs = DEFAULT_TTL_MS } = {}) {
  const hit = cache.get(path);
  const fresh = hit && Date.now() - hit.at < ttlMs;

  if (fresh) return Promise.resolve(hit.data);
  // Stale-while-revalidate (site-speed round): a stale hit paints instantly
  // and refreshes behind the caller's back, instead of every navigation
  // past the TTL waiting a full API round trip (through the Vercel proxy)
  // for data that is seconds old. The refreshed value lands in the cache
  // for the next read. Mutations clear the whole cache (see api()), so a
  // post-mutation read never serves the pre-mutation value. Callers that
  // explicitly pass ttlMs:0 are asking for the network answer and keep
  // awaiting it — reload buttons and money-adjacent reads stay exact.
  if (hit && ttlMs > 0) {
    if (!inflight.has(path)) {
      const generation = cacheGeneration;
      const promise = (async () => {
        const data = await api(path);
        if (generation === cacheGeneration) storeCache(path, data);
        return data;
      })();
      inflight.set(path, promise);
      promise.finally(() => {
        if (inflight.get(path) === promise) inflight.delete(path);
      }).catch((err) => reportBackgroundFailure(path, err));
    }
    return Promise.resolve(hit.data);
  }
  if (inflight.has(path)) return inflight.get(path);

  const generation = cacheGeneration;
  const promise = (async () => {
    const data = await api(path);
    if (generation === cacheGeneration) storeCache(path, data);
    return data;
  })();

  inflight.set(path, promise);
  promise.finally(() => {
    if (inflight.get(path) === promise) inflight.delete(path);
  }).catch((err) => reportBackgroundFailure(path, err));

  // The caller receives fresh server data whenever the cached response expires.
  return promise;
}

export const apiClient = {
  get: (path, { params } = {}) => {
    let url = path;
    if (params) {
      const query = new URLSearchParams();
      Object.entries(params).forEach(([k, v]) => {
        if (v !== undefined && v !== null && v !== "") query.append(k, v);
      });
      const qs = query.toString();
      if (qs) url += (url.includes("?") ? "&" : "?") + qs;
    }
    return api(url).then((data) => ({ data }));
  },
  post: (path, body) => api(path, { method: "POST", body }).then((data) => ({ data })),
  put: (path, body) => api(path, { method: "PUT", body }).then((data) => ({ data })),
  delete: (path) => api(path, { method: "DELETE" }).then((data) => ({ data })),
};
