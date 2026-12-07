// @vitest-environment jsdom
/**
 * D15: the prompt lists the managers, verifies the PIN, and hands the
 * caller the grant — a wrong PIN shows the refusal and grants nothing.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

vi.mock("@/cashier/components/ui/dialog", () => ({
  Dialog: ({ children }) => <div>{children}</div>,
  DialogContent: ({ children }) => <div>{children}</div>,
  DialogHeader: ({ children }) => <div>{children}</div>,
  DialogTitle: ({ children }) => <h2>{children}</h2>,
  DialogDescription: ({ children }) => <div>{children}</div>,
  DialogFooter: ({ children }) => <div>{children}</div>,
}));

const verifyMock = vi.hoisted(() => vi.fn(async () => ({ grant_token: "g-9", expires_in_seconds: 600 })));

vi.mock("@/cashier/api/managerPins", () => ({
  managerPins: {
    listManagers: async () => [
      { user_id: "m-1", name: "أمينة" },
      { user_id: "m-2", name: "كريم" },
    ],
    verifyPin: (...args) => verifyMock(...args),
  },
}));

import ManagerPinPrompt from "./ManagerPinPrompt";

afterEach(() => {
  cleanup();
  verifyMock.mockClear();
});

describe("ManagerPinPrompt", () => {
  it("verifies the chosen manager's PIN and calls back on success", async () => {
    const onGranted = vi.fn();
    render(<ManagerPinPrompt open onOpenChange={() => {}} onGranted={onGranted} actionLabel="إلغاء الفاتورة" />);
    await waitFor(() => expect(screen.getByText("أمينة")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("المدير"), { target: { value: "m-2" } });
    fireEvent.change(screen.getByLabelText("الرقم السري"), { target: { value: "4826" } });
    fireEvent.click(screen.getByText("تأكيد بموافقة المدير"));
    await waitFor(() =>
      expect(verifyMock).toHaveBeenCalledWith({ managerUserId: "m-2", pin: "4826" })
    );
    expect(onGranted).toHaveBeenCalled();
  });

  it("a refused PIN shows the error and grants nothing", async () => {
    verifyMock.mockRejectedValueOnce(new Error("الرقم السري غير صحيح."));
    const onGranted = vi.fn();
    render(<ManagerPinPrompt open onOpenChange={() => {}} onGranted={onGranted} />);
    await waitFor(() => expect(screen.getByText("أمينة")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("المدير"), { target: { value: "m-1" } });
    fireEvent.change(screen.getByLabelText("الرقم السري"), { target: { value: "0000" } });
    fireEvent.click(screen.getByText("تأكيد بموافقة المدير"));
    await waitFor(() => expect(screen.getByText("الرقم السري غير صحيح.")).toBeTruthy());
    expect(onGranted).not.toHaveBeenCalled();
  });
});
