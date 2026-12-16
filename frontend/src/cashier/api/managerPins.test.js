// D15: verifyPin must store the grant (the POS calls ride on it) and
// revokeGrant must drop it locally and tell the backend.
import { beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.fn(async () => ({ grant_token: "g-1", expires_in_seconds: 600 }));

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: (...args) => apiMock(...args),
}));

import { managerPins } from "./managerPins";
import { clearManagerPinGrant, getManagerPinGrant } from "./managerPinGrant";

beforeEach(() => {
  apiMock.mockClear();
  clearManagerPinGrant();
});

describe("managerPins", () => {
  it("verify stores the minted grant for the POS calls", async () => {
    await managerPins.verifyPin({ managerUserId: "m-1", pin: "4826" });
    expect(apiMock).toHaveBeenCalledWith("/pos/manager-pins/verify", {
      method: "POST",
      body: { manager_user_id: "m-1", pin: "4826" },
    });
    expect(getManagerPinGrant()).toBe("g-1");
  });

  it("revoke drops the grant locally and tells the backend", async () => {
    await managerPins.verifyPin({ managerUserId: "m-1", pin: "4826" });
    await managerPins.revokeGrant();
    expect(getManagerPinGrant()).toBeNull();
    expect(apiMock).toHaveBeenLastCalledWith("/pos/manager-pins/revoke", {
      method: "POST",
      body: { grant_token: "g-1" },
    });
  });

  it("set sends the PIN once and never the current one on a first set", async () => {
    await managerPins.setPin({ pin: "7391" });
    expect(apiMock).toHaveBeenCalledWith("/pos/manager-pins", {
      method: "POST",
      body: { pin: "7391" },
    });
  });
});
