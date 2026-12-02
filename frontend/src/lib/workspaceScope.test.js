import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * The client's hierarchy scope: what it sends, and what it forgets.
 *
 * The server resolves `X-Workspace-Id` / `X-Location-Id` and answers 403 when the
 * caller holds no grant, so a header is a request and never a permission. What the
 * client owes is (a) sending the business it is working in on every operational
 * call, and (b) never serving the previous business's rows after a switch — the
 * second is the one a cached dashboard gets wrong.
 */

const WORKSPACE_A = "11111111-1111-4111-8111-111111111111";
const WORKSPACE_B = "22222222-2222-4222-8222-222222222222";
const LOCATION_A = "33333333-3333-4333-8333-333333333333";

function memoryStorage() {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

const json = (status, body) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
});

let local;
beforeEach(() => {
  local = memoryStorage();
  vi.stubGlobal("document", { cookie: "csrf_token=abc123" });
  vi.stubGlobal("window", { location: { origin: "http://localhost" }, localStorage: local });
  vi.resetModules();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

const load = () => import("./api.js");

describe("workspace scope headers", () => {
  it("sends nothing while no business has been chosen", async () => {
    const fetchMock = vi.fn(async () => json(200, []));
    vi.stubGlobal("fetch", fetchMock);
    const { api } = await load();

    await api("/products");

    const headers = fetchMock.mock.calls[0][1].headers;
    expect(headers["X-Workspace-Id"]).toBeUndefined();
    expect(headers["X-Location-Id"]).toBeUndefined();
  });

  it("sends the chosen business and branch on an operational call", async () => {
    const fetchMock = vi.fn(async () => json(200, []));
    vi.stubGlobal("fetch", fetchMock);
    const { api, setWorkspaceScope } = await load();

    setWorkspaceScope({ workspaceId: WORKSPACE_A, locationId: LOCATION_A });
    await api("/products");

    const headers = fetchMock.mock.calls[0][1].headers;
    expect(headers["X-Workspace-Id"]).toBe(WORKSPACE_A);
    expect(headers["X-Location-Id"]).toBe(LOCATION_A);
  });

  it("keeps the choice across a reload, and drops the branch when it is cleared", async () => {
    const fetchMock = vi.fn(async () => json(200, []));
    vi.stubGlobal("fetch", fetchMock);

    const first = await load();
    first.setWorkspaceScope({ workspaceId: WORKSPACE_A, locationId: LOCATION_A });
    vi.resetModules();

    // A reload: new module instance, same storage — the scope survives.
    const second = await load();
    await second.api("/products");
    expect(fetchMock.mock.calls[0][1].headers["X-Workspace-Id"]).toBe(WORKSPACE_A);
    expect(fetchMock.mock.calls[0][1].headers["X-Location-Id"]).toBe(LOCATION_A);

    // Choosing no branch is "the whole business", not the last branch visited.
    second.setWorkspaceScope({ workspaceId: WORKSPACE_A, locationId: null });
    await second.api("/products");
    expect(fetchMock.mock.calls[1][1].headers["X-Workspace-Id"]).toBe(WORKSPACE_A);
    expect(fetchMock.mock.calls[1][1].headers["X-Location-Id"]).toBeUndefined();
  });

  it("returns to an unscoped, tenant-wide read when the business is cleared", async () => {
    const fetchMock = vi.fn(async () => json(200, []));
    vi.stubGlobal("fetch", fetchMock);
    const { api, setWorkspaceScope } = await load();

    setWorkspaceScope({ workspaceId: WORKSPACE_A });
    setWorkspaceScope({});
    await api("/products");

    const headers = fetchMock.mock.calls[0][1].headers;
    expect(headers["X-Workspace-Id"]).toBeUndefined();
    expect(headers["X-Location-Id"]).toBeUndefined();
  });
});

describe("switching business", () => {
  it("cannot serve the previous business's cached rows", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(200, [{ id: "cairo-shirt" }]))
      .mockResolvedValueOnce(json(200, [{ id: "giza-scarf" }]));
    vi.stubGlobal("fetch", fetchMock);
    const { apiCached, setWorkspaceScope } = await load();

    setWorkspaceScope({ workspaceId: WORKSPACE_A });
    expect(await apiCached("/products")).toEqual([{ id: "cairo-shirt" }]);
    // A second read inside the TTL is the cache, not the network.
    expect(await apiCached("/products")).toEqual([{ id: "cairo-shirt" }]);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    setWorkspaceScope({ workspaceId: WORKSPACE_B });
    expect(await apiCached("/products")).toEqual([{ id: "giza-scarf" }]);

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][1].headers["X-Workspace-Id"]).toBe(WORKSPACE_B);
  });
});
