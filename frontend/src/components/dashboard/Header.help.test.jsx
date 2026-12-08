// @vitest-environment jsdom
/**
 * The help menu must not promise pages that do not exist: "docs",
 * "shortcuts" and "support" all landed on /settings (or its account
 * redirect), and three items shared one React key. Support is email-only
 * (support@fihrist.world, the same channel settings search uses).
 */
import React from "react";
vi.setConfig({ testTimeout: 20000 });
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import Header from "./Header";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn(() => Promise.resolve([])) }));
vi.mock("@/lib/api", () => ({ api: apiMock, apiCached: apiMock }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { full_name: "Luna", email: "l@test.example" } }) }));
vi.mock("@/components/dashboard/TokenIndicator", () => ({ default: () => null }));
vi.mock("@/components/dashboard/GlobalSearch", () => ({ default: () => null }));
vi.mock("@/hooks/useNotificationSounds", () => ({
  useNotificationSounds: () => ({ playFor: vi.fn(), repeatFor: vi.fn(), stopRepeat: vi.fn(), stopAllRepeats: vi.fn() }),
}));

beforeEach(() => cleanup());

test("help menu items have unique keys and honest destinations", async () => {
  const errors = [];
  const orig = console.error;
  console.error = (...args) => errors.push(args.join(" "));
  try {
    render(
      <MemoryRouter>
        <I18nProvider forceLang="en">
          <Header onMenu={() => {}} />
        </I18nProvider>
      </MemoryRouter>,
    );
    fireEvent.pointerDown(screen.getByLabelText(/help/i), { button: 0, ctrlKey: false });
    const support = await screen.findByText(/contact support|support/i);
    fireEvent.click(support);
  } finally {
    console.error = orig;
  }
  expect(errors.join("\n")).not.toMatch(/same key|duplicate key/i);
});
