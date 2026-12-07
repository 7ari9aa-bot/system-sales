// The grant is the override's bearer: it must live in memory only, expire
// on its own, and never be sent once expired.
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  clearManagerPinGrant,
  getManagerPinGrant,
  managerPinGrantHeaders,
  setManagerPinGrant,
} from "./managerPinGrant";

afterEach(() => {
  clearManagerPinGrant();
  vi.useRealTimers();
});

describe("managerPinGrant", () => {
  it("hands the token out until its ten minutes are up, then forgets it", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-06T22:00:00Z"));
    setManagerPinGrant("tok-1", 600);
    expect(getManagerPinGrant()).toBe("tok-1");
    expect(managerPinGrantHeaders({ "Idempotency-Key": "k" })).toEqual({
      "Idempotency-Key": "k",
      "X-Manager-PIN-Grant": "tok-1",
    });
    vi.setSystemTime(new Date("2026-12-06T22:10:01Z"));
    expect(getManagerPinGrant()).toBeNull();
    expect(managerPinGrantHeaders({})).toEqual({});
  });

  it("revoking drops the token immediately", () => {
    setManagerPinGrant("tok-2", 600);
    clearManagerPinGrant();
    expect(getManagerPinGrant()).toBeNull();
  });
});
