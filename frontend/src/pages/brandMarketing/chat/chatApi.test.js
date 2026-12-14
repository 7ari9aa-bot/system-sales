import { beforeEach, describe, expect, it, vi } from "vitest";

const mockApi = vi.fn();
vi.mock("@/lib/api", () => ({ api: (...args) => mockApi(...args) }));

const { chatApi } = await import("./chatApi");

describe("brand marketing chat adapter", () => {
  beforeEach(() => mockApi.mockReset());

  it("lists recents and searches server-side", async () => {
    mockApi.mockResolvedValue({ items: [{ id: "t1", title: "حملة الشتا", updated_at: "2026-12-14T10:00:00" }] });
    const rows = await chatApi.listThreads({ q: "شتا" });
    expect(mockApi).toHaveBeenCalledWith(
      "/marketing/workspace/chat/threads?q=%D8%B4%D8%AA%D8%A7&limit=50",
      { signal: undefined },
    );
    expect(rows[0]).toMatchObject({ id: "t1", title: "حملة الشتا", status: "active" });

    mockApi.mockResolvedValue({ items: [] });
    await chatApi.listThreads({ archived: true });
    expect(mockApi.mock.calls.at(-1)[0]).toContain("archived=true");
  });

  it("creates, gets and archives threads", async () => {
    mockApi.mockResolvedValue({ id: "t9", title: null, status: "active" });
    await expect(chatApi.createThread({})).resolves.toMatchObject({ id: "t9" });
    expect(mockApi).toHaveBeenCalledWith("/marketing/workspace/chat/threads", {
      method: "POST",
      body: {},
    });

    mockApi.mockResolvedValue({ thread: { id: "t9", status: "archived" } });
    await expect(chatApi.archiveThread("t9", true)).resolves.toMatchObject({ status: "archived" });
    expect(mockApi.mock.calls.at(-1)).toEqual([
      "/marketing/workspace/chat/threads/t9/archive",
      { method: "POST", body: { archived: true } },
    ]);
  });

  it("sends free text only — no intent, structured context, idempotency key", async () => {
    mockApi.mockResolvedValue({
      user_message: { id: "m1", role: "merchant", body: "موافق", idempotency_key: "k1" },
      assistant_message: { id: "m2", role: "assistant", body: "الموافقة من الكارت بس.", cards: [] },
      thread: { id: "t1", title: "موافق", updated_at: "2026-12-14T10:01:00" },
    });
    const result = await chatApi.sendMessage("t1", {
      message: "موافق",
      context: { kind: "spec", id: "s1", label: "بوست الشتا", revision: 2, spec_hash: "h" },
      idempotencyKey: "k1",
    });
    const [path, options] = mockApi.mock.calls.at(-1);
    expect(path).toBe("/marketing/workspace/chat/threads/t1/messages");
    expect(options.body).toEqual({
      message: "موافق",
      context: { screen: "chat", selected: { kind: "spec", id: "s1", revision: 2, spec_hash: "h" } },
      idempotency_key: "k1",
    });
    expect(options.body).not.toHaveProperty("intent");
    expect(options.headers).toEqual({ "Idempotency-Key": "k1" });
    expect(result.assistantMessage.body).toContain("الكارت");
    expect(result.thread.title).toBe("موافق");
  });

  it("normalizes a flat assistant reply and paginates messages", async () => {
    mockApi.mockResolvedValue({
      body: "عقل التسويق مش مفعّل لسه",
      cards: [],
      provenance: { reason: "brain_not_configured" },
    });
    const result = await chatApi.sendMessage("t1", {
      message: "جهز بوست",
      context: null,
      idempotencyKey: "k2",
    });
    expect(result.assistantMessage.provenance.reason).toBe("brain_not_configured");
    expect(result.userMessage.id).toBe("srv-user-k2");

    mockApi.mockResolvedValue({
      items: [{ id: "m5", role: "assistant", body: "أقدم" }],
      has_more: true,
    });
    const page = await chatApi.listMessages("t1", { before: "m9", limit: 50 });
    expect(mockApi.mock.calls.at(-1)[0]).toBe(
      "/marketing/workspace/chat/threads/t1/messages?before=m9&limit=50",
    );
    expect(page.hasMore).toBe(true);
    expect(page.messages[0].id).toBe("m5");
  });

  it("decisions and confirmations reuse the existing gated endpoints", async () => {
    mockApi.mockResolvedValue({ spec_id: "s1", status: "approved" });
    await chatApi.decidePost("s1", "approved");
    expect(mockApi.mock.calls.at(-1)).toEqual([
      "/marketing/workspace/posts/s1/decision",
      { method: "POST", body: { decision: "approved", reason: null } },
    ]);

    mockApi.mockResolvedValue({ kind: "result", title: "اتنفذ الإجراء" });
    const message = await chatApi.confirmAction("tok-1");
    expect(mockApi.mock.calls.at(-1)).toEqual([
      "/marketing/control/confirm",
      { method: "POST", body: { confirmation_token: "tok-1" } },
    ]);
    expect(message.cards[0].kind).toBe("result");
  });
});
