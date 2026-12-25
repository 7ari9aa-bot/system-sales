import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// api.js reads document.cookie for the CSRF header and the session marker.
let cookie = "";
beforeEach(() => {
  cookie = "csrf_token=abc123";
  vi.stubGlobal("document", {
    get cookie() { return cookie; },
    set cookie(v) { cookie = v; },
  });
  vi.stubGlobal("window", { location: { origin: "http://localhost" } });
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetModules();
});

const json = (status, body) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
});

async function load() {
  return import("./api.js");
}

/** A fetch that never answers until its signal aborts, like a hung server. */
function hangingFetch() {
  return vi.fn((_url, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener("abort", () => {
      reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
    });
  }));
}

describe("api() timeouts", () => {
  it("rejects a hung request with a retryable timeout ApiError", async () => {
    vi.stubGlobal("fetch", hangingFetch());
    const { api, ApiError, REQUEST_TIMEOUT_MS } = await load();
    const pending = api("/inbox").catch((e) => e);
    // First hang times out, the idempotent GET retries once after backoff,
    // and the second hang is the terminal timeout.
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS * 2 + 1_200 + 1);
    const err = await pending;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("timeout");
    expect(err.retryable).toBe(true);
    expect(err.status).toBe(0);
  });

  it("does not time out a request that answers in time", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, { ok: 1 })));
    const { api } = await load();
    await expect(api("/inbox")).resolves.toEqual({ ok: 1 });
  });

  it("gives raw-body uploads the longer budget", async () => {
    vi.stubGlobal("fetch", hangingFetch());
    const { api, REQUEST_TIMEOUT_MS, UPLOAD_TIMEOUT_MS } = await load();
    let settled = false;
    const pending = api("/products/1/images/upload", {
      method: "POST", body: new Uint8Array([1]), rawBody: true,
    }).catch((e) => { settled = true; return e; });
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS + 1);
    expect(settled).toBe(false); // still waiting after the normal limit
    await vi.advanceTimersByTimeAsync(UPLOAD_TIMEOUT_MS - REQUEST_TIMEOUT_MS + 1);
    expect((await pending).code).toBe("timeout");
  });

  it("honours a per-call timeoutMs override", async () => {
    vi.stubGlobal("fetch", hangingFetch());
    const { api } = await load();
    const pending = api("/x", { timeoutMs: 500 }).catch((e) => e);
    await vi.advanceTimersByTimeAsync(500 * 2 + 1_200 + 1);
    expect((await pending).code).toBe("timeout");
  });
});

describe("api() caller abort", () => {
  it("re-throws AbortError untouched (not a network or timeout error)", async () => {
    vi.stubGlobal("fetch", hangingFetch());
    const { api } = await load();
    const ctrl = new AbortController();
    const pending = api("/search?q=a", { signal: ctrl.signal }).catch((e) => e);
    ctrl.abort();
    const err = await pending;
    expect(err.name).toBe("AbortError");
    expect(err.code).toBeUndefined();
  });

  it("rejects immediately when the signal is already aborted", async () => {
    vi.stubGlobal("fetch", hangingFetch());
    const { api } = await load();
    const ctrl = new AbortController();
    ctrl.abort();
    const fetchMock = globalThis.fetch;
    const err = await api("/x", { signal: ctrl.signal }).catch((e) => e);
    expect(err.name).toBe("AbortError");
    expect(fetchMock).not.toHaveBeenCalled(); // never even sent
  });
});

describe("api() existing behaviour is preserved", () => {
  it("sends the CSRF header on mutations only", async () => {
    const fetchMock = vi.fn(async () => json(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    await api("/a");
    await api("/a", { method: "POST", body: { x: 1 } });
    expect(fetchMock.mock.calls[0][1].headers["X-CSRF-Token"]).toBeUndefined();
    expect(fetchMock.mock.calls[1][1].headers["X-CSRF-Token"]).toBe("abc123");
    expect(fetchMock.mock.calls[1][1].credentials).toBe("include");
  });

  it("refreshes once on 401 and retries the original request", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockResolvedValueOnce(json(200, { access_token: "t" })) // /auth/refresh
      .mockResolvedValueOnce(json(200, { data: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    await expect(api("/inbox")).resolves.toEqual({ data: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toContain("/auth/refresh");
  });

  it("refreshes when the refusal carries an auth code, whatever the message says", async () => {
    // The message the merchant reads is Arabic now, so the old prose match
    // ("missing bearer token") never fires. The code is the contract.
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(403, {
        error: { code: "unauthenticated", message: "يلزم تسجيل الدخول للمتابعة." },
      }))
      .mockResolvedValueOnce(json(200, { access_token: "t" })) // /auth/refresh
      .mockResolvedValueOnce(json(200, { data: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    await expect(api("/auth/me")).resolves.toEqual({ data: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toContain("/auth/refresh");
  });

  it("treats a revoked session as renewable, not as a permission denial", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(403, {
        error: { code: "session_revoked", message: "أُنهيت الجلسة بعد إعادة تعيين كلمة المرور." },
      }))
      .mockResolvedValueOnce(json(200, { access_token: "t" }))
      .mockResolvedValueOnce(json(200, { data: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    await expect(api("/auth/me")).resolves.toEqual({ data: 1 });
  });

  it("never refreshes for a closed account: a new token would not help", async () => {
    const fetchMock = vi.fn(async () =>
      json(403, { error: { code: "account_inactive", message: "هذا الحساب غير نشط حاليًا." } }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const err = await api("/auth/me").catch((e) => e);
    expect(err.code).toBe("unauthorized");
    expect(err.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does NOT refresh on a real 403 permission denial", async () => {
    const fetchMock = vi.fn(async () =>
      json(403, { error: { code: "permission_denied", message: "settings:write required" } }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const err = await api("/invitations").catch((e) => e);
    expect(err.status).toBe(403);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("refreshes on the legacy 403 'invalid token' serialization", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(403, { error: { code: "permission_denied", message: "Invalid token" } }))
      .mockResolvedValueOnce(json(200, { access_token: "t" }))
      .mockResolvedValueOnce(json(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    await expect(api("/inbox")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("does not loop: a second 401 after refresh is terminal", async () => {
    const unauth = () => json(401, { error: { code: "unauthorized", message: "no" } });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(unauth())
      .mockResolvedValueOnce(json(200, { access_token: "t" }))
      .mockResolvedValueOnce(unauth());
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const err = await api("/inbox").catch((e) => e);
    expect(err.status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("maps a 5xx to a retryable ApiError and a 4xx to a non-retryable one", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(json(500, { detail: "down" }))
      .mockResolvedValueOnce(json(422, { detail: "bad" })));
    const { api } = await load();
    const a = await api("/x").catch((e) => e);
    const b = await api("/x").catch((e) => e);
    expect(a.retryable).toBe(true);
    expect(b.retryable).toBe(false);
    expect(b.message).toBe("bad");
  });

  it("returns null for 204", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 204, json: async () => { throw new Error("no body"); } })));
    const { api } = await load();
    await expect(api("/x", { method: "DELETE" })).resolves.toBeNull();
  });
});

describe("refresh races across tabs", () => {
  it("skips refresh when another tab already refreshed (csrf rotated)", async () => {
    vi.stubGlobal("navigator", { locks: { request: async (_name, run) => {
      cookie = "csrf_token=rotated-by-other-tab";
      return run();
    } } });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockResolvedValueOnce(json(200, { data: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    await expect(api("/inbox")).resolves.toEqual({ data: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls.some((c) => String(c[0]).includes("/auth/refresh"))).toBe(false);
  });

  it("a 403/429 refresh refusal is retryable, never a logout", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockResolvedValueOnce(json(403, { error: { code: "permission_denied", message: "csrf" } }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const err = await api("/inbox").catch((e) => e);
    expect(err.code).toBe("refresh_unavailable");
    expect(err.retryable).toBe(true);
    expect(cookie).toContain("abc123");
  });
});

describe("refresh timeout", () => {
  it("a hung /auth/refresh surfaces as a retryable timeout, not a hang", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "expired" } }))
      .mockImplementationOnce((_u, init) => new Promise((_r, reject) => {
        init.signal.addEventListener("abort", () => reject(Object.assign(new Error("a"), { name: "AbortError" })));
      }));
    vi.stubGlobal("fetch", fetchMock);
    const { api, REQUEST_TIMEOUT_MS } = await load();
    const pending = api("/inbox").catch((e) => e);
    // First hang times out, the idempotent GET retries once after backoff,
    // and the second hang is the terminal timeout.
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS * 2 + 1_200 + 1);
    const err = await pending;
    expect(err.code).toBe("timeout");
    expect(err.retryable).toBe(true);
  });
});

describe("publicApi() timeout", () => {
  it("times out a hung login request", async () => {
    vi.stubGlobal("fetch", hangingFetch());
    const { publicApi, REQUEST_TIMEOUT_MS } = await load();
    const pending = publicApi("/auth/login", { body: { email: "a", password: "b" } }).catch((e) => e);
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS + 1);
    expect((await pending).code).toBe("timeout");
  });

  it("still maps a network failure to code 'network'", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    const { publicApi } = await load();
    expect((await publicApi("/auth/login", { body: {} }).catch((e) => e)).code).toBe("network");
  });
});

describe("apiCached()", () => {
  it("serves a fresh hit without a second request, and refetches after a mutation", async () => {
    const fetchMock = vi.fn(async () => json(200, { n: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api, apiCached } = await load();
    await apiCached("/analytics/summary");
    await apiCached("/analytics/summary");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await api("/conversations/1/read", { method: "POST" });
    await apiCached("/analytics/summary");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("serves a stale hit instantly and revalidates in the background (SWR)", async () => {
    let n = 0;
    const fetchMock = vi.fn(async () => json(200, { n: ++n }));
    vi.stubGlobal("fetch", fetchMock);
    const { apiCached } = await load();
    await expect(apiCached("/analytics/dashboard")).resolves.toEqual({ n: 1 });
    // Past the TTL: the caller still gets the cached value immediately...
    vi.advanceTimersByTime(31_000);
    await expect(apiCached("/analytics/dashboard")).resolves.toEqual({ n: 1 });
    // ...while one background request refreshes the cache for the next read.
    for (let i = 0; i < 10; i++) await Promise.resolve();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await expect(apiCached("/analytics/dashboard")).resolves.toEqual({ n: 2 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("ttlMs:0 still awaits the network answer (exact reads stay exact)", async () => {
    let n = 0;
    const fetchMock = vi.fn(async () => json(200, { n: ++n }));
    vi.stubGlobal("fetch", fetchMock);
    const { apiCached } = await load();
    await expect(apiCached("/customers?limit=100", { ttlMs: 0 })).resolves.toEqual({ n: 1 });
    await expect(apiCached("/customers?limit=100", { ttlMs: 0 })).resolves.toEqual({ n: 2 });
  });

  it("dedupes concurrent calls for the same path into one request", async () => {
    const fetchMock = vi.fn(async () => json(200, { n: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { apiCached } = await load();
    await Promise.all([apiCached("/ai/agents"), apiCached("/ai/agents"), apiCached("/ai/agents")]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("prefetchDashboard()", () => {
  // The prefetch must warm the EXACT key the dashboard hook requests, or it
  // is a wasted duplicate. The overview carries no timezone: the server
  // resolves the tenant's own zone when none is named (overview.py), so one
  // stable path serves every shop — the old country/tenant timezone guessing
  // made the hook request a second overview whenever the dashboard's zone
  // arrived different from the stored country's (UX pass Part 2, finding 11).
  async function flushPrefetch() {
    // prefetchDashboard fires apiCached without awaiting it; flush the
    // microtask chain so every fetch has started (fake timers stay on).
    for (let i = 0; i < 10; i++) await Promise.resolve();
  }

  it("prefetches the overview on the one timezone-free path", async () => {
    const fetchMock = vi.fn(async () => json(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {
      location: { origin: "http://localhost" },
      localStorage: { getItem: (key) => (key === "salesos.country" ? "SA" : null) },
    });
    const { prefetchDashboard } = await load();
    prefetchDashboard();
    await flushPrefetch();
    const urls = fetchMock.mock.calls.map(([url]) => String(url));
    expect(urls).toContain("/api/v1/analytics/overview?days=30");
    expect(urls.some((u) => u.includes("timezone="))).toBe(false);
    expect(urls).toHaveLength(5);
    expect(urls.some((u) => u.includes("/analytics/summary"))).toBe(false);
  });

  it("warms the same overview path even when a dashboard is already cached", async () => {
    const fetchMock = vi.fn(async () => json(200, { orders: { timezone: "Asia/Dubai" } }));
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {
      location: { origin: "http://localhost" },
      localStorage: { getItem: (key) => (key === "salesos.country" ? "SA" : null) },
    });
    const { prefetchDashboard, apiCached } = await load();
    await apiCached("/analytics/dashboard");
    fetchMock.mockClear();
    prefetchDashboard();
    await flushPrefetch();
    const urls = fetchMock.mock.calls.map(([url]) => String(url));
    expect(urls).toContain("/api/v1/analytics/overview?days=30");
    expect(urls.some((u) => u.includes("timezone="))).toBe(false);
  });

  it("needs no stored country to warm the overview", async () => {
    const fetchMock = vi.fn(async () => json(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    const { prefetchDashboard } = await load();
    prefetchDashboard();
    await flushPrefetch();
    const urls = fetchMock.mock.calls.map(([url]) => String(url));
    expect(urls).toContain("/api/v1/analytics/overview?days=30");
  });
});

describe("api() deploy-restart ride-out (ops alerts 2026-12-11)", () => {
  it("retries a GET through gateway 503s until the instance is back", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json(503, { detail: "no instance" }))
      .mockResolvedValueOnce(json(502, { detail: "bad gateway" }))
      .mockResolvedValueOnce(json(200, { ok: 1 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const pending = api("/dashboard");
    await vi.advanceTimersByTimeAsync(1_200 + 3_000 + 1);
    await expect(pending).resolves.toEqual({ ok: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("gives up after the backoff budget and surfaces the 503", async () => {
    const fetchMock = vi.fn(async () => json(503, { detail: "down" }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const pending = api("/dashboard").catch((e) => e);
    await vi.advanceTimersByTimeAsync(1_200 + 3_000 + 6_000 + 1);
    const err = await pending;
    expect(err.status).toBe(503);
    expect(err.retryable).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it("never retries an application 502 (Meta refused; the instance is up)", async () => {
    const fetchMock = vi.fn(async () => json(502, {
      error: { code: "external_provider_error", message: "Instagram said no", retryable: true },
    }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const err = await api("/social/posts/p1/insights").catch((e) => e);
    expect(err.status).toBe(502);
    expect(err.code).toBe("external_provider_error");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("never retries a mutation on 503 (it may have landed)", async () => {
    const fetchMock = vi.fn(async () => json(503, { detail: "down" }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const err = await api("/orders", { method: "POST", body: {} }).catch((e) => e);
    expect(err.status).toBe(503);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("retries a GET after a network failure, not just once", async () => {
    const fetchMock = vi.fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(json(200, { ok: 2 }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const pending = api("/facebook/posts?limit=25");
    await vi.advanceTimersByTimeAsync(1_200 + 3_000 + 1);
    await expect(pending).resolves.toEqual({ ok: 2 });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("retries a timed-out GET once (warming single worker)", async () => {
    let calls = 0;
    const fetchMock = vi.fn((_url, init) => {
      calls += 1;
      if (calls > 1) return Promise.resolve(json(200, { items: [] }));
      return new Promise((_resolve, reject) => {
        init.signal.addEventListener("abort", () => {
          reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
        });
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const { api, REQUEST_TIMEOUT_MS } = await load();
    const pending = api("/facebook/posts?limit=25");
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS + 1_200 + 1);
    await expect(pending).resolves.toEqual({ items: [] });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("caller abort during backoff stops the retry", async () => {
    const fetchMock = vi.fn(async () => json(503, { detail: "down" }));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();
    const ctrl = new AbortController();
    const pending = api("/dashboard", { signal: ctrl.signal }).catch((e) => e);
    await vi.advanceTimersByTimeAsync(100);
    ctrl.abort();
    const err = await pending;
    expect(err.name).toBe("AbortError");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
