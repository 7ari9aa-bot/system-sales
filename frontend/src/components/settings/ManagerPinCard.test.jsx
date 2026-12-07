// @vitest-environment jsdom
/**
 * D15: the settings card shows whether the signed-in manager has a PIN
 * and sets one — a first set sends no current PIN.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const pinsMock = vi.hoisted(() => ({
  hasPin: false,
  setPin: vi.fn(async () => ({})),
  deletePin: vi.fn(async () => ({})),
}));

vi.mock("@/cashier/api/managerPins", () => ({
  managerPins: {
    getMe: async () => ({ has_pin: pinsMock.hasPin }),
    setPin: (...args) => pinsMock.setPin(...args),
    deletePin: (...args) => pinsMock.deletePin(...args),
  },
}));

const tFn = vi.hoisted(() => (key) => key);

vi.mock("@/lib/i18n", () => ({
  useT: () => tFn,
  useI18n: () => ({ lang: "ar" }),
}));

import ManagerPinCard from "./ManagerPinCard";

afterEach(() => {
  cleanup();
  pinsMock.setPin.mockClear();
  pinsMock.deletePin.mockClear();
});

describe("ManagerPinCard", () => {
  it("a manager without a PIN is offered a first set", async () => {
    pinsMock.hasPin = false;
    render(<ManagerPinCard />);
    await waitFor(() => expect(screen.getByText("settings.pos.managerPin.noPin")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("settings.pos.managerPin.pin"), { target: { value: "7391" } });
    fireEvent.click(screen.getByText("settings.pos.managerPin.set"));
    await waitFor(() =>
      expect(pinsMock.setPin).toHaveBeenCalledWith({ pin: "7391", currentPin: undefined })
    );
    expect(screen.getByText("settings.pos.managerPin.saved")).toBeTruthy();
  });

  it("a manager with a PIN must give the current one to change it", async () => {
    pinsMock.hasPin = true;
    render(<ManagerPinCard />);
    await waitFor(() => expect(screen.getByText("settings.pos.managerPin.hasPin")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("settings.pos.managerPin.currentPin"), {
      target: { value: "7391" },
    });
    fireEvent.change(screen.getByLabelText("settings.pos.managerPin.pin"), { target: { value: "4826" } });
    fireEvent.click(screen.getByText("settings.pos.managerPin.change"));
    await waitFor(() =>
      expect(pinsMock.setPin).toHaveBeenCalledWith({ pin: "4826", currentPin: "7391" })
    );
  });
});
