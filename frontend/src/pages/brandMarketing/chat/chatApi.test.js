import { beforeEach, describe, expect, it, vi } from "vitest";

const mockApi = vi.fn();
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: (...args) => mockApi(...args) }));

const { chatApi } = await import("./chatApi");

describe("brand marketing chat adapter (aligned to backend threads)", () => {
  beforeEach(() => mockApi.mockReset());

  it("lists recents with search= and status=archived, keeps brain_configured", async () => {
    mockApi.mockResolvedValue({
      threads: [{ id: "t1", title: "حملة الشتا", status: "active", updated_at: "2026-12-14T10:00:00" }],
      mode: "shadow",
      brain_configured: false,
    });
    const payload = await chatApi.listThreads({ q: "شتا" });
    expect(mockApi).toHaveBeenCalledWith(
      "/marketing/workspace/chat/threads?search=%D8%B4%D8%AA%D8%A7&limit=50",
      { signal: undefined },
    );
    expect(payload.threads[0]).toMatchObject({ id: "t1", title: "حملة الشتا", status: "active" });
    // Brain-off must reach the UI, not be dropped by the adapter.
    expect(payload.brainConfigured).toBe(false);
    expect(payload.mode).toBe("shadow");

    mockApi.mockResolvedValue({
      threads: [{ id: "t2", title: "مؤرشفة", status: "archived" }],
      brain_configured: true,
    });
    const archived = await chatApi.listThreads({ archived: true });
    // Server-side status filter: archived rows cannot be crowded out
    // of a newest-first page by active threads.
    expect(mockApi.mock.calls.at(-1)[0]).toContain("status=archived");
    expect(mockApi.mock.calls.at(-1)[0]).not.toContain("include_archived");
    expect(archived.threads.map((t) => t.id)).toEqual(["t2"]);
  });

  it("creates with client_key and archives/restores/renames via PATCH", async () => {
    mockApi.mockResolvedValue({ id: "t9", title: null, status: "active" });
    await expect(chatApi.createThread({ clientKey: "k-new" })).resolves.toMatchObject({ id: "t9" });
    expect(mockApi).toHaveBeenCalledWith("/marketing/workspace/chat/threads", {
      method: "POST",
      body: { client_key: "k-new" },
    });

    mockApi.mockResolvedValue({ id: "t9", status: "archived" });
    await expect(chatApi.archiveThread("t9", true)).resolves.toMatchObject({ status: "archived" });
    expect(mockApi.mock.calls.at(-1)).toEqual([
      "/marketing/workspace/chat/threads/t9",
      { method: "PATCH", body: { status: "archived" } },
    ]);

    mockApi.mockResolvedValue({ id: "t9", status: "active" });
    await chatApi.archiveThread("t9", false);
    expect(mockApi.mock.calls.at(-1)[1]).toEqual({ method: "PATCH", body: { status: "active" } });

    mockApi.mockResolvedValue({ id: "t9", title: "اسم جديد", status: "active" });
    await expect(chatApi.renameThread("t9", "اسم جديد")).resolves.toMatchObject({ title: "اسم جديد" });
    expect(mockApi.mock.calls.at(-1)).toEqual([
      "/marketing/workspace/chat/threads/t9",
      { method: "PATCH", body: { title: "اسم جديد" } },
    ]);
  });

  it("sends free text only — no intent, structured context, idempotency key", async () => {
    mockApi.mockResolvedValue({
      merchant_message: { id: "m1", sequence_no: 1, role: "merchant", body: "موافق" },
      assistant_message: { id: "m2", sequence_no: 2, role: "assistant", body: "الموافقة من الكارت بس.", cards: [] },
      thread: { id: "t1", title: "موافق", updated_at: "2026-12-14T10:01:00" },
    });
    const result = await chatApi.sendMessage("t1", {
      message: "موافق",
      context: { kind: "spec", id: "s1", label: "منشور الشتا", revision: 2, spec_hash: "h" },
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
    expect(result.userMessage.id).toBe("m1");
    expect(result.userMessage.sequence_no).toBe(1);
    expect(result.assistantMessage.body).toContain("الكارت");
    expect(result.assistantMessage.status).toBe("sent");

    // A server-failed turn stays failed, never repainted as sent.
    mockApi.mockResolvedValue({
      merchant_message: { id: "m3", role: "merchant", body: "حاول", status: "completed" },
      assistant_message: {
        id: "m4", role: "assistant", body: "حصلت مشكلة", status: "failed",
        provenance: { reason: "brain_error" }, cards: [],
      },
      thread: { id: "t1" },
    });
    const failed = await chatApi.sendMessage("t1", {
      message: "حاول", context: null, idempotencyKey: "k-fail",
    });
    expect(failed.assistantMessage.status).toBe("failed");
    expect(result.thread.title).toBe("موافق");
  });

  it("paginates messages with before_seq and infers hasMore from a full page", async () => {
    mockApi.mockResolvedValue({
      thread: { id: "t1", status: "active" },
      messages: [{ id: "m5", sequence_no: 5, role: "assistant", body: "أقدم" }],
    });
    const page = await chatApi.listMessages("t1", { beforeSeq: 9, limit: 1 });
    expect(mockApi.mock.calls.at(-1)[0]).toBe(
      "/marketing/workspace/chat/threads/t1/messages?before_seq=9&limit=1",
    );
    expect(page.hasMore).toBe(true);
    expect(page.messages[0].sequence_no).toBe(5);

    mockApi.mockResolvedValue({ thread: { id: "t1" }, messages: [] });
    const empty = await chatApi.listMessages("t1", {});
    expect(empty.hasMore).toBe(false);
  });

  it("decisions and confirmations reuse the existing gated endpoints", async () => {
    mockApi.mockResolvedValue({ spec_id: "s1", status: "approved" });
    await chatApi.decidePost("s1", "approved", null, { revision: 2, spec_hash: "h2" });
    expect(mockApi.mock.calls.at(-1)).toEqual([
      "/marketing/workspace/posts/s1/decision",
      {
        method: "POST",
        body: {
          decision: "approved",
          reason: null,
          expected_revision: 2,
          expected_spec_hash: "h2",
        },
      },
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
