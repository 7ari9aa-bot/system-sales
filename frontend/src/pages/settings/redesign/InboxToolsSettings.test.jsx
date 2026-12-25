// @vitest-environment jsdom
/**
 * Settings → Channels → Inbox tools: saved replies CRUD surface,
 * greeting/away + business hours, and the reply-team report with its
 * period switch. Empty states teach, errors say so.
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import InboxToolsSettings, { formatDuration } from "./InboxToolsSettings";
import { webchatSnippet } from "./ChannelsSettings";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  api: apiMock,
  apiUrl: (path) => `/api/v1${path}`,
  getWorkspaceScope: () => ({ workspaceId: null, locationId: null }),
}));

beforeEach(() => {
  localStorage.setItem("salesos.lang", "ar");
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    if (path === "/inbox/saved-replies" && opts?.method === "POST") {
      return Promise.resolve({ id: "sr-9", ...opts.body, usage_count: 0 });
    }
    if (path === "/inbox/saved-replies") {
      return Promise.resolve({
        items: [
          { id: "sr-1", title: "الشحن", shortcut: "shipping", body: "الشحن ٦٠ جنيه", channels: [], usage_count: 7 },
        ],
      });
    }
    if (path === "/inbox/automation" && opts?.method === "PUT") {
      return Promise.resolve({ ...opts.body, open_now: true, timezone: "Africa/Cairo" });
    }
    if (path === "/inbox/automation") {
      return Promise.resolve({
        greeting_enabled: false,
        greeting_text: "",
        away_enabled: false,
        away_text: "",
        business_hours: { sat: [["10:00", "22:00"]] },
        channels: [],
        send_when_agent_enabled: false,
        open_now: true,
        timezone: "Africa/Cairo",
      });
    }
    if (path.startsWith("/inbox/report?")) {
      return Promise.resolve({
        days: 30,
        summary: {
          new_conversations: 12,
          resolved: 9,
          inbound_messages: 40,
          replies: 35,
          unassigned_open: 2,
          waiting_unread: 3,
        },
        first_response: { answered: 10, median_seconds: 300, average_seconds: 900 },
        by_channel: [{ channel: "whatsapp", inbound: 40, replies: 35 }],
        by_agent: [{ user_id: "u-1", name: "سارة", replies: 35, conversations: 11 }],
      });
    }
    return Promise.resolve({});
  });
});

afterEach(() => cleanup());

test("formatDuration speaks minutes and hours", () => {
  expect(formatDuration(null)).toBe("—");
  expect(formatDuration(45)).toContain("ثانية");
  expect(formatDuration(300)).toContain("5 دقيقة");
  expect(formatDuration(5400)).toContain("1 ساعة");
  expect(formatDuration(300, "en")).toBe("5m");
});

test("webchat snippet is the loader script (bubble-sized while closed)", () => {
  const snippet = webchatSnippet("pk123", "ar");
  expect(snippet).toContain("/webchat-loader.js");
  expect(snippet).toContain('data-key="pk123"');
  expect(snippet).toContain('data-lang="ar"');
  expect(snippet).not.toContain("392px");
});

test("the three cards render with real data and warm non-white surfaces", async () => {
  render(
    <I18nProvider>
      <InboxToolsSettings lang="ar" />
    </I18nProvider>
  );
  expect(await screen.findByText("الشحن")).toBeTruthy();
  expect(screen.getByText(/استُخدم 7 مرة/)).toBeTruthy();
  expect(await screen.findByText("المتجر مفتوح الآن · Africa/Cairo")).toBeTruthy();
  expect(await screen.findByText("سارة")).toBeTruthy();
  expect(screen.getByText("5 دقيقة")).toBeTruthy();
  for (const testId of ["inbox-tools-saved-replies", "inbox-tools-automation", "inbox-tools-report"]) {
    expect(screen.getByTestId(testId).className).toContain("bg-[var(--warm-bg-soft)]");
  }
});

test("creating a saved reply posts it and reloads the list", async () => {
  render(
    <I18nProvider>
      <InboxToolsSettings lang="ar" />
    </I18nProvider>
  );
  fireEvent.click(await screen.findByRole("button", { name: /رد جديد/ }));
  fireEvent.change(screen.getByLabelText("العنوان"), { target: { value: "العنوان" } });
  fireEvent.change(screen.getByLabelText("نص الرد"), { target: { value: "احنا في مدينة نصر" } });
  fireEvent.click(screen.getAllByRole("button", { name: "حفظ" })[0]);
  await waitFor(() => {
    const post = apiMock.mock.calls.find(
      ([path, opts]) => path === "/inbox/saved-replies" && opts?.method === "POST"
    );
    expect(post[1].body).toMatchObject({ title: "العنوان", body: "احنا في مدينة نصر" });
  });
});

test("enabling the greeting and saving PUTs the automation", async () => {
  render(
    <I18nProvider>
      <InboxToolsSettings lang="ar" />
    </I18nProvider>
  );
  const toggle = await screen.findByRole("switch", { name: "رسالة الترحيب" });
  fireEvent.click(toggle);
  fireEvent.change(screen.getByLabelText("رسالة الترحيب", { selector: "textarea" }), {
    target: { value: "أهلًا بيك في محلنا" },
  });
  const saveButtons = screen.getAllByRole("button", { name: "حفظ" });
  fireEvent.click(saveButtons[saveButtons.length - 1]);
  await waitFor(() => {
    const put = apiMock.mock.calls.find(
      ([path, opts]) => path === "/inbox/automation" && opts?.method === "PUT"
    );
    expect(put[1].body.greeting_enabled).toBe(true);
    expect(put[1].body.greeting_text).toBe("أهلًا بيك في محلنا");
    expect(put[1].body.send_when_agent_enabled).toBe(false);
  });
  expect(await screen.findByText(/حُفظ/)).toBeTruthy();
});
