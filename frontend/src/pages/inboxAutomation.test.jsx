// @vitest-environment jsdom
/**
 * Assignment rules, merge review and internal notes: the merchant-facing
 * half of the inbox automation axis. Each screen must read from the
 * server, say what it does in فصحى, and only claim success after the
 * server answers.
 */
import React from "react";
import { expect, test, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import AssignmentRules from "./AssignmentRules";
import MergeReview from "./MergeReview";
import ConversationNotesPanel from "@/components/inbox/ConversationNotesPanel";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({
  getWorkspaceScope: () => ({}),
  api: apiMock,
  apiCached: apiMock,
  peekCache: () => null,
}));

const RULE = {
  id: "rule-1",
  name: "واتساب بالتناوب",
  enabled: true,
  priority: 100,
  strategy: "round_robin",
  channels: ["whatsapp"],
  members: [{ user_id: "user-mona", name: "منى سامي" }],
  max_open_per_member: 5,
  escalate_after_minutes: 30,
  last_assigned_user_id: null,
};

const CANDIDATE = {
  id: "cand-1",
  match_type: "deterministic",
  confidence: 0.95,
  status: "pending",
  evidence: { reasons: ["same_email"] },
  created_at: "2026-12-19T08:00:00Z",
  customer_a: {
    id: "cust-a",
    name: "سارة",
    phone: "•••877",
    email: "•••com",
    lifetime_value: "0",
    merged_away: false,
    identities: [{ channel: "whatsapp", external_id: "•••877" }],
    conversations_count: 2,
    orders_count: 1,
  },
  customer_b: {
    id: "cust-b",
    name: "سارة أحمد",
    phone: null,
    email: "•••com",
    lifetime_value: "250.00",
    merged_away: false,
    identities: [{ channel: "instagram", external_id: "•••ra" }],
    conversations_count: 1,
    orders_count: 3,
  },
};

beforeEach(() => {
  cleanup();
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/inbox/assignment-rules" && !opts?.method) return Promise.resolve([RULE]);
    if (p === "/inbox/assignment-rules/run") return Promise.resolve({ assigned: 2, escalated: 1 });
    if (p.startsWith("/inbox/assignees")) {
      return Promise.resolve([
        { id: "user-me", name: "حامد" },
        { id: "user-mona", name: "منى سامي" },
      ]);
    }
    if (p.startsWith("/customers/merge-candidates?")) return Promise.resolve([CANDIDATE]);
    if (p === "/customers/merge-events") {
      return Promise.resolve([
        {
          id: "event-1",
          canonical_customer_id: "cust-a",
          canonical_name: "سارة",
          merged_away_customer_id: "cust-b",
          merged_away_name: "سارة أحمد",
          source: "candidate",
          created_at: "2026-12-19T08:00:00Z",
          undone_at: null,
          reversible: true,
        },
      ]);
    }
    if (p.includes("/resolve")) return Promise.resolve({ id: "cand-1", status: "merged" });
    if (p.includes("/undo")) return Promise.resolve({ id: "event-1", already_undone: false });
    if (p === "/conversations/conv-1/notes" && !opts?.method) {
      return Promise.resolve([
        {
          id: "note-1",
          conversation_id: "conv-1",
          author_user_id: "user-mona",
          author_name: "منى سامي",
          body: "راجع المقاس قبل الرد",
          mentions: [{ user_id: "user-me", name: "حامد" }],
          created_at: "2026-12-19T08:00:00Z",
        },
      ]);
    }
    if (p === "/conversations/conv-1/notes" && opts?.method === "POST") {
      return Promise.resolve({
        id: "note-2",
        conversation_id: "conv-1",
        author_user_id: "user-me",
        author_name: "حامد",
        body: opts.body.body,
        mentions: [],
        created_at: "2026-12-19T08:05:00Z",
      });
    }
    return Promise.resolve({});
  });
});

function renderPage(page) {
  return render(
    <I18nProvider forceLang="ar">
      <MemoryRouter>{page}</MemoryRouter>
    </I18nProvider>
  );
}

test("assignment rules page lists the server rule and runs the sweep", async () => {
  renderPage(<AssignmentRules />);
  await screen.findByText("واتساب بالتناوب");
  expect(screen.getByText(/الحد الأقصى 5 لكل عضو/)).toBeTruthy();
  expect(screen.getByText(/تصعيد بعد 30 دقيقة/)).toBeTruthy();

  fireEvent.click(screen.getByText("تشغيل القواعد الآن"));
  await screen.findByText("أُسندت 2 محادثة وصُعّدت 1 محادثة.");
});

test("merge review shows both records masked, merges the chosen survivor, offers undo", async () => {
  renderPage(<MergeReview />);
  await screen.findByText("البريد الإلكتروني نفسه على السجلين");
  expect(screen.getByText("•••877")).toBeTruthy();
  expect(screen.queryByText(/sara@example/)).toBeNull();

  fireEvent.click(screen.getByLabelText("إبقاء سجل سارة أحمد"));
  fireEvent.click(screen.getByText("دمج السجلين"));
  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([path, opts]) =>
          String(path).includes("/resolve") &&
          opts?.body?.decision === "merged" &&
          opts?.body?.canonical_customer_id === "cust-b"
      )
    ).toBe(true)
  );

  expect(screen.getByText("التراجع عن الدمج")).toBeTruthy();
});

test("internal notes panel lists notes and posts with the chosen mention", async () => {
  render(
    <ConversationNotesPanel
      conversationId="conv-1"
      channel="whatsapp"
      lang="ar"
      currentUserId="user-me"
      onClose={() => {}}
    />
  );
  await screen.findByText("راجع المقاس قبل الرد");
  expect(screen.getByText(/يراها فريقك فقط/)).toBeTruthy();

  fireEvent.click(screen.getByLabelText(/@منى سامي/));
  fireEvent.change(screen.getByPlaceholderText("اكتب ملاحظة للفريق…"), {
    target: { value: "تم التأكد من المقاس" },
  });
  fireEvent.click(screen.getByText("إضافة الملاحظة"));
  await screen.findByText("تم التأكد من المقاس");
  const post = apiMock.mock.calls.find(
    ([path, opts]) => path === "/conversations/conv-1/notes" && opts?.method === "POST"
  );
  expect(post[1].body.mentioned_user_ids).toEqual(["user-mona"]);
  expect(post[1].body.idempotency_key).toBeTruthy();
});

test("a departed rule member is shown removable, and priority 0 saves as 0", async () => {
  const staleRule = {
    ...RULE,
    priority: 0,
    members: [
      { user_id: "user-mona", name: "منى سامي" },
      { user_id: "user-gone", name: null },
    ],
  };
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/inbox/assignment-rules" && !opts?.method) return Promise.resolve([staleRule]);
    if (p.startsWith("/inbox/assignees")) {
      return Promise.resolve([
        { id: "user-me", name: "حامد" },
        { id: "user-mona", name: "منى سامي" },
      ]);
    }
    if (p === "/inbox/assignment-rules/rule-1" && opts?.method === "PUT") {
      return Promise.resolve(staleRule);
    }
    return Promise.resolve({});
  });
  renderPage(<AssignmentRules />);
  await screen.findByText("واتساب بالتناوب");
  expect(screen.getByText(/عضو لم يعد مؤهلًا/)).toBeTruthy();

  fireEvent.click(screen.getByText("تعديل"));
  const staleChip = await screen.findByLabelText(/عضو لم يعد مؤهلًا — أزِله قبل الحفظ/);
  expect(staleChip.checked).toBe(true);
  fireEvent.click(staleChip);
  fireEvent.click(screen.getByText("حفظ التعديل"));

  await waitFor(() =>
    expect(
      apiMock.mock.calls.some(
        ([path, opts]) => path === "/inbox/assignment-rules/rule-1" && opts?.method === "PUT"
      )
    ).toBe(true)
  );
  const put = apiMock.mock.calls.find(
    ([path, opts]) => path === "/inbox/assignment-rules/rule-1" && opts?.method === "PUT"
  );
  expect(put[1].body.member_user_ids).toEqual(["user-mona"]);
  expect(put[1].body.priority).toBe(0);
});

test("note idempotency key is stable across a failed submit and its retry", async () => {
  let posts = 0;
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p === "/conversations/conv-1/notes" && !opts?.method) return Promise.resolve([]);
    if (p.startsWith("/inbox/assignees")) return Promise.resolve([{ id: "user-me", name: "حامد" }]);
    if (p === "/conversations/conv-1/notes" && opts?.method === "POST") {
      posts += 1;
      if (posts === 1) return Promise.reject(new Error("انقطع الاتصال"));
      return Promise.resolve({
        id: "note-9",
        conversation_id: "conv-1",
        author_user_id: "user-me",
        author_name: "حامد",
        body: opts.body.body,
        mentions: [],
        created_at: "2026-12-19T08:05:00Z",
      });
    }
    return Promise.resolve({});
  });
  render(
    <ConversationNotesPanel
      conversationId="conv-1"
      channel="whatsapp"
      lang="ar"
      currentUserId="user-me"
      onClose={() => {}}
    />
  );
  await screen.findByText("لا ملاحظات داخلية على هذه المحادثة بعد.");
  fireEvent.change(screen.getByPlaceholderText("اكتب ملاحظة للفريق…"), {
    target: { value: "ملاحظة للفريق" },
  });
  fireEvent.click(screen.getByText("إضافة الملاحظة"));
  await screen.findByText("انقطع الاتصال");
  fireEvent.click(screen.getByText("إضافة الملاحظة"));
  await screen.findByText("ملاحظة للفريق");

  const keys = apiMock.mock.calls
    .filter(([path, opts]) => path === "/conversations/conv-1/notes" && opts?.method === "POST")
    .map(([, opts]) => opts.body.idempotency_key);
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
});

test("undo after a payment and shipment warns before it runs", async () => {
  apiMock.mockImplementation((path, opts) => {
    const p = String(path);
    if (p.startsWith("/customers/merge-candidates?")) return Promise.resolve([]);
    if (p === "/customers/merge-events") {
      return Promise.resolve([
        {
          id: "event-9",
          canonical_customer_id: "cust-a",
          canonical_name: "سارة",
          merged_away_customer_id: "cust-b",
          merged_away_name: "سارة أحمد",
          source: "candidate",
          created_at: "2026-12-19T08:00:00Z",
          undone_at: null,
          reversible: true,
          post_merge_payments: 1,
          post_merge_shipments: 1,
        },
      ]);
    }
    if (p.includes("/undo")) return Promise.resolve({ id: "event-9", already_undone: false });
    return Promise.resolve({});
  });
  renderPage(<MergeReview />);
  fireEvent.click(await screen.findByText("التراجع عن الدمج"));
  // First click only warns; nothing is sent yet.
  expect(await screen.findByText(/حركة دفع/)).toBeTruthy();
  expect(apiMock.mock.calls.some(([path]) => String(path).includes("/undo"))).toBe(false);
  fireEvent.click(screen.getByText("التراجع رغم ذلك"));
  await waitFor(() =>
    expect(apiMock.mock.calls.some(([path]) => String(path).includes("/undo"))).toBe(true)
  );
});
