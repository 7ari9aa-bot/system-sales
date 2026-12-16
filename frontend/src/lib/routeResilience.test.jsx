import React from "react";
import { renderToString } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { importWithRetry, isChunkError, RouteErrorBoundary } from "./routeResilience.jsx";
import { shouldRetryQuery } from "./query-client.js";

const chunkError = () =>
  new Error("Failed to fetch dynamically imported module: /assets/Customers-abc.js");

describe("importWithRetry", () => {
  it("heals a transient chunk failure instead of crashing the app", async () => {
    let calls = 0;
    const loader = vi.fn(async () => {
      calls += 1;
      if (calls < 3) throw chunkError();
      return { default: () => null };
    });
    const mod = await importWithRetry(loader, [0, 0]);
    expect(mod.default).toBeTypeOf("function");
    expect(loader).toHaveBeenCalledTimes(3);
  });

  it("rejects only after every retry is exhausted", async () => {
    const loader = vi.fn(async () => {
      throw chunkError();
    });
    await expect(importWithRetry(loader, [0, 0])).rejects.toThrow(/dynamically imported/);
    expect(loader).toHaveBeenCalledTimes(3);
  });

  it("does not retry a module that throws while evaluating", async () => {
    const loader = vi.fn(async () => {
      throw new Error("boom at module scope");
    });
    await expect(importWithRetry(loader, [0, 0])).rejects.toThrow("boom at module scope");
    expect(loader).toHaveBeenCalledTimes(1);
  });
});

describe("isChunkError", () => {
  it("recognises the browsers' chunk failure wordings", () => {
    expect(isChunkError(chunkError())).toBe(true);
    expect(isChunkError(new Error("Importing a module script failed"))).toBe(true);
    expect(isChunkError(new Error("Loading chunk 42 failed"))).toBe(true);
    // Purged chunk URL answered with the SPA shell (deploy mid-session):
    // must count as a chunk error so retry reloads into a fresh shell
    // instead of re-rendering the cached lazy rejection forever.
    expect(
      isChunkError(
        new Error(
          "Failed to load module script: Expected a JavaScript module script but the server responded with a MIME type of text/html",
        ),
      ),
    ).toBe(true);
    expect(isChunkError(new Error("cannot read properties of undefined"))).toBe(false);
  });
});

describe("RouteErrorBoundary", () => {
  it("renders children when nothing threw", () => {
    const html = renderToString(
      <RouteErrorBoundary>
        <p>page</p>
      </RouteErrorBoundary>,
    );
    expect(html).toContain("page");
  });

  it("shows an in-shell recovery card instead of unmounting the app", () => {
    const boundary = new RouteErrorBoundary({ children: <p>page</p> });
    boundary.state = { error: new Error("render boom") };
    const html = renderToString(boundary.render());
    expect(html).toContain("إعادة المحاولة");
    expect(html).not.toContain("page");
  });

  it("navigation clears the error via resetKey without remounting", () => {
    const error = new Error("render boom");
    // Same route: error stays. New route: cleared, children render —
    // and because this is a prop change, not a key change, React does
    // not unmount/remount the page subtree on every navigation.
    expect(
      RouteErrorBoundary.getDerivedStateFromProps(
        { resetKey: "/customers" },
        { error, resetKey: "/customers" },
      ),
    ).toBeNull();
    expect(
      RouteErrorBoundary.getDerivedStateFromProps(
        { resetKey: "/orders" },
        { error, resetKey: "/customers" },
      ),
    ).toEqual({ error: null, resetKey: "/orders" });
  });

  it("retry clears a render error in place", () => {
    const boundary = new RouteErrorBoundary({ children: <p>page</p> });
    boundary.state = { error: new Error("render boom") };
    boundary.setState = (next) => {
      boundary.state = { ...boundary.state, ...next };
    };
    boundary.retry();
    expect(boundary.state.error).toBeNull();
  });
});

describe("shouldRetryQuery", () => {
  it("never re-retries failures the api layer already rode out", () => {
    // status 0 = network/timeout after api-layer backoff; gateway
    // statuses likewise. Repeating them doubled the spinner time.
    expect(shouldRetryQuery(0, { status: 0 })).toBe(false);
    expect(shouldRetryQuery(0, { status: 502 })).toBe(false);
    expect(shouldRetryQuery(0, { status: 503 })).toBe(false);
    expect(shouldRetryQuery(0, { status: 504 })).toBe(false);
  });

  it("never retries a definitive 4xx answer", () => {
    expect(shouldRetryQuery(0, { status: 403 })).toBe(false);
    expect(shouldRetryQuery(0, { status: 422 })).toBe(false);
  });

  it("keeps one retry for a plain 500 or a non-api throw", () => {
    expect(shouldRetryQuery(0, { status: 500 })).toBe(true);
    expect(shouldRetryQuery(0, new Error("boom"))).toBe(true);
    expect(shouldRetryQuery(1, { status: 500 })).toBe(false);
  });
});
