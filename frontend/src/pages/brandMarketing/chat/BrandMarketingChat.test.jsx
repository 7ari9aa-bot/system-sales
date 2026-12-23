// @vitest-environment jsdom
/**
 * Rendered clean-chat tests with a fake client implementing the
 * coordinated threads contract (CONTRACT.md). Mock data lives only here
 * and in screenshot harnesses — production code ships no fake recents.
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import BrandMarketingChat from "./BrandMarketingChat";

const now = new Date();
const iso = (offsetMs) => new Date(now.getTime() - offsetMs).toISOString();
const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;
// Recents group by calendar day, so thread fixtures anchor to local noon of
// the intended day: "an hour ago" is yesterday during the first hour after
// midnight and the grouped-recents test failed on exactly that boundary.
const isoOnDay = (daysAgo) =>
  new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo, 12).toISOString();

function makeClient(overrides = {}) {
  const state = {
    threads: [
      { id: "t-today", title: "حملة تشكيلة الشتا", status: "active", updated_at: isoOnDay(0) },
      { id: "t-yday", title: "منشور الجواكت", status: "active", updated_at: isoOnDay(1) },
      { id: "t-old", title: "أفكار رمضان", status: "active", updated_at: isoOnDay(5) },
      { id: "t-arch", title: "محادثة مؤرشفة", status: "archived", updated_at: isoOnDay(2) },
    ],
    messages: {
      "t-today": [
        { id: "m1", sequence_no: 2, role: "merchant", body: "جهز حملة لتشكيلة الشتا", cards: [], created_at: iso(HOUR) },
        {
          id: "m2", sequence_no: 3,
          role: "assistant",
          body: "جهزت **مسودة** الحملة:\n\n- منشور الجواكت\n- منشور البلوفرات",
          cards: [
            {
              kind: "decision",
              title: "منشور مستني موافقتك",
              headline: "جواكت شتا بخصم",
              spec_id: "spec-1",
              status: "in_review",
              revision: 2,
              spec_hash: "hash-2",
              channel: "facebook",
              caption: "جواكت شتا بخصم\nخامة تقيلة\nاطلبي دلوقتي",
              cta: "اطلبي دلوقتي",
              product_title: "جاكيت شتوي",
              price: "450",
              currency: "EGP",
              availability: "in_stock",
              stock_count: 35,
              scheduled_at: iso(DAY),
              missing: [],
              preview: {
                caption: "جواكت شتا بخصم\nخامة تقيلة\nاطلبي دلوقتي",
                cta: "اطلبي دلوقتي",
                product_title: "جاكيت شتوي",
                price: "450",
                currency: "EGP",
                availability: "in_stock",
                stock_count: 35,
                scheduled_at: iso(DAY),
                missing: [],
                targets: [{
                  channel: "facebook", account_connected: true,
                  account_name: "صفحة المتجر",
                  images: [{ storage_ref: "https://cdn.example/jacket.jpg" }],
                }],
              },
              note: "الأسعار والمخزون اتحسبوا لحظة التجهيز.",
              actions: [
                { id: "approved", label: "اعتماد" },
                { id: "changes_requested", label: "طلب تعديل" },
                { id: "rejected", label: "رفض" },
              ],
            },
          ],
          created_at: iso(HOUR - 60000),
        },
      ],
      "t-yday": [
        { id: "m3", role: "merchant", body: "ايه أخبار منشور الجواكت؟", cards: [], created_at: iso(DAY) },
      ],
    },
    sent: [],
    created: 0,
    decided: [],
    confirmed: [],
  };
  const client = {
    state,
    brainConfigured: true,
    listThreads: vi.fn(async ({ q = "", archived = false } = {}) => ({
      threads: state.threads.filter(
        (t) =>
          (archived ? t.status === "archived" : t.status !== "archived") &&
          (!q || t.title.includes(q)),
      ),
      brainConfigured: client.brainConfigured,
      mode: "shadow",
    })),
    createThread: vi.fn(async () => {
      state.created += 1;
      const thread = {
        id: `t-new-${state.created}`,
        title: null,
        status: "active",
        updated_at: iso(0),
      };
      state.threads.unshift(thread);
      state.messages[thread.id] = [];
      return thread;
    }),
    getThread: vi.fn(async (id) => state.threads.find((t) => t.id === id)),
    listMessages: vi.fn(async (id, { beforeSeq } = {}) => {
      const rows = state.messages[id] || [];
      if (beforeSeq == null) return { messages: rows.slice(-2), hasMore: rows.length > 2 };
      return { messages: rows.filter((m) => (m.sequence_no ?? 0) < beforeSeq), hasMore: false };
    }),
    sendMessage: vi.fn(async (threadId, { message, context, idempotencyKey }) => {
      state.sent.push({ threadId, message, context, idempotencyKey });
      const userMessage = {
        id: `u-${idempotencyKey}`,
        role: "merchant",
        body: message,
        cards: [],
        created_at: iso(0),
        idempotency_key: idempotencyKey,
        status: "sent",
      };
      const assistantMessage = {
        id: `a-${idempotencyKey}`,
        role: "assistant",
        body: "تمام، طلبك اتسجل.",
        cards: [],
        created_at: iso(0),
        status: "sent",
      };
      state.messages[threadId] = [...(state.messages[threadId] || []), userMessage, assistantMessage];
      const thread = state.threads.find((t) => t.id === threadId);
      if (thread && !thread.title) thread.title = message;
      return { userMessage, assistantMessage, thread };
    }),
    archiveThread: vi.fn(async (id, archived) => {
      const thread = state.threads.find((t) => t.id === id);
      if (thread) thread.status = archived ? "archived" : "active";
      return thread;
    }),
    renameThread: vi.fn(async (id, title) => {
      const thread = state.threads.find((t) => t.id === id);
      if (thread) thread.title = title;
      return thread;
    }),
    decidePost: vi.fn(async (specId, decision, reason, expected) => {
      state.decided.push({ specId, decision, reason, expected });
      return { spec_id: specId, status: decision };
    }),
    confirmAction: vi.fn(async (token) => {
      state.confirmed.push(token);
      return { id: `c-${token}`, role: "assistant", body: "", cards: [{ kind: "result", title: "اتنفذ الإجراء" }], status: "sent" };
    }),
    ...overrides,
  };
  return client;
}

function renderChat(client, props = {}) {
  return render(<BrandMarketingChat mode="shadow" client={client} {...props} />);
}

async function composerReady() {
  const input = await screen.findByTestId("bm-composer-input");
  await waitFor(() => expect(input.disabled).toBe(false));
  return input;
}


function clickRecent(title) {
  const row = screen
    .getAllByTestId("bm-recent-thread")
    .find((el) => el.textContent.trim() === title);
  if (!row) throw new Error(`recent not found: ${title}`);
  fireEvent.click(row);
}

afterEach(() => cleanup());

describe("brand marketing clean chat", () => {
  it("shows grouped recents, switches threads, renders markdown + decision card", async () => {
    const client = makeClient();
    renderChat(client);
    await composerReady();

    expect(screen.getByText("اليوم")).toBeTruthy();
    expect(screen.getByText("أمس")).toBeTruthy();
    expect(screen.getByText("قبل ذلك")).toBeTruthy();
    // Clean home: no canned intent chips, no attach/mic.
    expect(screen.queryByText("جهّز منشور")).toBeNull();
    expect(screen.queryByLabelText(/ميكروفون|إرفاق/)).toBeNull();
    expect(screen.getByTestId("bm-chat-empty")).toBeTruthy();

    clickRecent("حملة تشكيلة الشتا");
    expect(await screen.findByText("جهز حملة لتشكيلة الشتا")).toBeTruthy();
    expect(screen.getByText("مسودة").tagName).toBe("STRONG");
    expect(screen.getAllByText("منشور الجواكت").some((el) => el.tagName === "LI")).toBe(true);
    const card = screen.getByTestId("bm-card-decision");
    expect(within(card).getByText("جواكت شتا بخصم")).toBeTruthy();
    // Full preview on the card: caption, price, stock, channel/account.
    expect(card.textContent).toContain("خامة تقيلة");
    expect(card.textContent).toContain("450");
    expect(card.textContent).toContain("35");
    expect(card.textContent).toContain("صفحة المتجر");
    expect(within(card).getByText(/كتابة «موافق» في المحادثة لا تُعد موافقة على شيء/)).toBeTruthy();
    expect(card.textContent).not.toContain("spec-1");
  });

  it("new chat creates the thread on first send and notifies the route", async () => {
    const client = makeClient();
    const onThreadChange = vi.fn();
    renderChat(client, { onThreadChange });
    const input = await composerReady();

    fireEvent.change(input, { target: { value: "اعمل منشور للبلوفرات" } });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(await screen.findByText("تمام، طلبك اتسجل.")).toBeTruthy();
    expect(client.createThread).toHaveBeenCalledTimes(1);
    expect(client.createThread.mock.calls[0][0].clientKey).toBeTruthy();
    expect(client.sendMessage).toHaveBeenCalledTimes(1);
    expect(onThreadChange).toHaveBeenCalledWith("t-new-1");
    // Recents now carry the real new thread with a server title.
    expect(screen.getAllByText("اعمل منشور للبلوفرات").length).toBeGreaterThan(1);
  });

  it("Shift+Enter adds a line, Enter sends once even when mashed", async () => {
    const client = makeClient();
    let release;
    client.sendMessage.mockImplementation(
      () => new Promise((resolve) => { release = resolve; }),
    );
    renderChat(client);
    const input = await composerReady();

    fireEvent.change(input, { target: { value: "سطر أول" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
    expect(client.sendMessage).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.keyDown(input, { key: "Enter" });
    // While the turn runs the send slot is the stop button, so there is
    // no send button left to mash.
    expect(screen.getByTestId("bm-composer-stop")).toBeTruthy();
    expect(screen.queryByTestId("bm-composer-send")).toBeNull();
    await waitFor(() => expect(client.sendMessage).toHaveBeenCalledTimes(1));
    expect(screen.getByText("جارٍ تجهيز الرد…")).toBeTruthy();

    release({
      userMessage: { id: "u1", role: "merchant", body: "سطر أول", cards: [], status: "sent", idempotency_key: client.state.sent[0]?.idempotencyKey },
      assistantMessage: { id: "a1", role: "assistant", body: "وصل", cards: [], status: "sent" },
      thread: null,
    });
    expect(await screen.findByText("وصل")).toBeTruthy();
  });

  it("free-text approval approves nothing; the card decides", async () => {
    const client = makeClient();
    renderChat(client, { initialThreadId: "t-today" });
    const input = await composerReady();
    await screen.findByTestId("bm-card-decision");

    fireEvent.change(input, { target: { value: "موافق" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(client.sendMessage).toHaveBeenCalledTimes(1));
    expect(client.decidePost).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "اعتماد" }));
    await waitFor(() =>
      expect(client.decidePost).toHaveBeenCalledWith("spec-1", "approved", null, {
        revision: 2,
        spec_hash: "hash-2",
      }),
    );
    expect(await screen.findByText("اعتُمد المنشور")).toBeTruthy();
    // The decided card is closed locally and cannot execute again.
    expect(screen.getByTestId("bm-decision-closed")).toBeTruthy();
    expect(screen.getByRole("button", { name: "اعتماد" }).disabled).toBe(true);
    expect(screen.getByText(/الجدولة الفعلية لم تُفعَّل بعد/)).toBeTruthy();
  });

  it("changes need a reason and reject confirms inline", async () => {
    const client = makeClient();
    renderChat(client, { initialThreadId: "t-today" });
    await composerReady();
    await screen.findByTestId("bm-card-decision");

    fireEvent.click(screen.getByRole("button", { name: "طلب تعديل" }));
    const submit = screen.getByRole("button", { name: "إرسال طلب التعديل" });
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByPlaceholderText("اكتب سبب التعديل…"), {
      target: { value: "غيّر الصورة" },
    });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(client.decidePost).toHaveBeenCalledWith(
        "spec-1", "changes_requested", "غيّر الصورة",
        { revision: 2, spec_hash: "hash-2" },
      ),
    );
  });

  it("context chip is human, clearable, and rides structured on send", async () => {
    const client = makeClient();
    const onClearContext = vi.fn();
    renderChat(client, {
      context: { kind: "spec", id: "spec-99", label: "منشور الجواكت", revision: 4, spec_hash: "h9" },
      onClearContext,
    });
    const input = await composerReady();
    const chip = screen.getByTestId("bm-context-chip");
    expect(chip.textContent).toContain("الحديث عن: منشور: منشور الجواكت");
    expect(chip.textContent).not.toContain("spec-99");
    expect(document.body.textContent).not.toContain("بتتكلم عن: spec");

    fireEvent.change(input, { target: { value: "عدّل العنوان" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(client.state.sent).toHaveLength(1));
    expect(client.state.sent[0].context).toMatchObject({ kind: "spec", id: "spec-99" });

    fireEvent.click(screen.getByLabelText("إزالة التحديد والحديث بشكل عام"));
    expect(screen.queryByTestId("bm-context-chip")).toBeNull();
    expect(onClearContext).toHaveBeenCalled();
  });

  it("searches server-side, archives the open thread, restores from archive", async () => {
    const client = makeClient();
    renderChat(client);
    await composerReady();

    fireEvent.change(screen.getByTestId("bm-thread-search"), { target: { value: "جواكت" } });
    await waitFor(() =>
      expect(client.listThreads).toHaveBeenCalledWith({ q: "جواكت" }),
    );
    expect(await screen.findByText("نتائج البحث")).toBeTruthy();
    expect(screen.queryByText("أفكار رمضان")).toBeNull();

    fireEvent.click(screen.getByLabelText("مسح البحث"));
    await waitFor(() => expect(screen.getByText("أفكار رمضان")).toBeTruthy());

    clickRecent("حملة تشكيلة الشتا");
    await screen.findByTestId("bm-card-decision");
    fireEvent.click(screen.getByLabelText("أرشف محادثة حملة تشكيلة الشتا"));
    await waitFor(() => expect(client.archiveThread).toHaveBeenCalledWith("t-today", true));
    expect(await screen.findByTestId("bm-chat-empty")).toBeTruthy();

    fireEvent.click(screen.getByTestId("bm-archived-toggle"));
    expect(await screen.findByText("محادثة مؤرشفة")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("استرجاع محادثة محادثة مؤرشفة"));
    await waitFor(() => expect(client.archiveThread).toHaveBeenCalledWith("t-arch", false));
  });

  it("honest shadow line and brain-off note from provenance", async () => {
    const client = makeClient();
    client.state.messages["t-today"] = [
      {
        id: "m9",
        role: "assistant",
        body: "عقل التسويق غير مفعَّل لسه في البيئة دي.",
        cards: [],
        provenance: { reason: "brain_not_configured" },
        created_at: iso(HOUR),
      },
    ];
    const { rerender } = renderChat(client, { initialThreadId: "t-today" });
    await composerReady();
    expect(screen.getByText(/وضع تجريبي — نجهّز ونراجع فقط/)).toBeTruthy();
    expect(await screen.findByTestId("bm-brain-off-note")).toBeTruthy();

    rerender(<BrandMarketingChat mode="on" client={client} initialThreadId="t-today" />);
    expect(screen.queryByText(/وضع تجريبي/)).toBeNull();
  });

  it("no empty-chat hero or brain-off stack before threads load", async () => {
    const client = makeClient({
      listThreads: vi.fn(() => new Promise(() => {})),
    });
    renderChat(client);
    expect(await screen.findByText("جارٍ تحميل المحادثة…")).toBeTruthy();
    expect(screen.queryByTestId("bm-chat-empty")).toBeNull();
    expect(screen.getByTestId("bm-new-chat-header").disabled).toBe(true);
  });

  it("threads surface absent: honest unavailable, disabled composer, no fake recents", async () => {
    const client = makeClient({
      listThreads: vi.fn(async () => {
        const error = new Error("not found");
        error.status = 404;
        throw error;
      }),
    });
    renderChat(client);
    expect(await screen.findByTestId("bm-chat-unavailable")).toBeTruthy();
    expect(screen.getByText("المحادثات المحفوظة غير متاحة بعد")).toBeTruthy();
    expect(screen.getByTestId("bm-composer-input").disabled).toBe(true);
    expect(screen.queryByTestId("bm-recent-thread")).toBeNull();
    expect(client.sendMessage).not.toHaveBeenCalled();
  });

  it("enabled=false renders nothing and fires no API", async () => {
    const client = makeClient();
    const { container } = renderChat(client, { enabled: false });
    expect(container.firstChild).toBeNull();
    expect(client.listThreads).not.toHaveBeenCalled();
  });

  it("failed send keeps the bubble and retry reuses the idempotency key", async () => {
    const client = makeClient();
    const realSend = client.sendMessage.getMockImplementation();
    client.sendMessage
      .mockImplementationOnce(async () => {
        const error = new Error("network");
        error.status = 0;
        throw error;
      })
      .mockImplementation(realSend);
    renderChat(client);
    const input = await composerReady();

    fireEvent.change(input, { target: { value: "جهز منشور" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText("لم تُرسل الرسالة.")).toBeTruthy();

    fireEvent.click(screen.getByTestId("bm-message-retry"));
    expect(await screen.findByText("تمام، طلبك اتسجل.")).toBeTruthy();
    const keys = client.sendMessage.mock.calls.map((call) => call[1].idempotencyKey);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(client.createThread).toHaveBeenCalledTimes(1);
  });

  it("drafts survive thread switching and older messages paginate", async () => {
    const client = makeClient();
    client.state.messages["t-today"] = [
      { id: "m0", sequence_no: 1, role: "assistant", body: "أقدم رسالة", cards: [], created_at: iso(2 * HOUR) },
      ...client.state.messages["t-today"],
    ];
    renderChat(client, { initialThreadId: "t-today" });
    const input = await composerReady();
    await screen.findByTestId("bm-card-decision");
    expect(screen.queryByText("أقدم رسالة")).toBeNull();

    fireEvent.click(screen.getByTestId("bm-load-older"));
    expect(await screen.findByText("أقدم رسالة")).toBeTruthy();

    fireEvent.change(input, { target: { value: "مسودة ما اتبعتتش" } });
    clickRecent("منشور الجواكت");
    await screen.findByText("ايه أخبار منشور الجواكت؟");
    expect(screen.getByTestId("bm-composer-input").value).toBe("");

    clickRecent("حملة تشكيلة الشتا");
    await waitFor(() =>
      expect(screen.getByTestId("bm-composer-input").value).toBe("مسودة ما اتبعتتش"),
    );
  });

  it("clarification candidate becomes the composer chip", async () => {
    const client = makeClient();
    client.state.messages["t-today"] = [
      {
        id: "m7",
        role: "assistant",
        body: "محتاج تحدد العنصر الأول.",
        cards: [
          {
            kind: "clarification",
            title: "تقصد انهي منشور؟",
            reason: "في أكتر من منشور بنفس الاسم.",
            candidates: [
              { kind: "spec", id: "spec-a", headline: "منشور الجواكت الأحمر", revision: 1 },
              { kind: "spec", id: "spec-b", headline: "منشور الجواكت الأسود", revision: 3 },
            ],
          },
        ],
        created_at: iso(HOUR),
      },
    ];
    renderChat(client, { initialThreadId: "t-today" });
    await composerReady();
    fireEvent.click(await screen.findByRole("button", { name: /منشور الجواكت الأسود/ }));
    const chip = await screen.findByTestId("bm-context-chip");
    expect(chip.textContent).toContain("منشور: منشور الجواكت الأسود");
    expect(chip.textContent).not.toContain("spec-b");
  });

  it("brain-off is warned once before any send, not stacked", async () => {
    const client = makeClient();
    client.brainConfigured = false;
    const { container } = renderChat(client);
    await composerReady();
    expect(await screen.findByTestId("bm-brain-off-empty")).toBeTruthy();
    expect(screen.queryByTestId("bm-brain-off-composer")).toBeNull();
    expect(container.textContent.match(/عقل التسويق غير مفعّل/g)).toHaveLength(1);
  });

  it("server-failed assistant turn stays failed and retries with a fresh key", async () => {
    const client = makeClient();
    client.state.messages["t-today"] = [
      { id: "m1", sequence_no: 1, role: "merchant", body: "جهز منشور الجواكت", cards: [], status: "completed", created_at: iso(HOUR) },
      {
        id: "m2", sequence_no: 2, role: "assistant", body: "حصلت مشكلة ومقدرتش أكمل",
        cards: [], status: "failed", provenance: { reason: "brain_error" },
        created_at: iso(HOUR),
      },
    ];
    renderChat(client, { initialThreadId: "t-today" });
    await composerReady();
    expect(await screen.findByText("لم يكتمل الرد.")).toBeTruthy();
    fireEvent.click(screen.getByTestId("bm-message-retry"));
    await waitFor(() => expect(client.sendMessage).toHaveBeenCalledTimes(1));
    expect(client.sendMessage.mock.calls[0][1].message).toBe("جهز منشور الجواكت");
    expect(client.sendMessage.mock.calls[0][1].idempotencyKey).toBeTruthy();
    expect(await screen.findByText("تمام، طلبك اتسجل.")).toBeTruthy();
  });

  it("thread switch mid-send does not merge the turn into the new thread", async () => {
    const client = makeClient();
    let release;
    client.sendMessage.mockImplementation(
      () => new Promise((resolve) => { release = resolve; }),
    );
    renderChat(client, { initialThreadId: "t-today" });
    const input = await composerReady();
    await screen.findByTestId("bm-card-decision");
    fireEvent.change(input, { target: { value: "رسالة بطيئة" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(client.sendMessage).toHaveBeenCalledTimes(1));

    clickRecent("منشور الجواكت");
    expect(await screen.findByText("ايه أخبار منشور الجواكت؟")).toBeTruthy();
    release({
      userMessage: { id: "u-late", role: "merchant", body: "رسالة بطيئة", cards: [], status: "sent" },
      assistantMessage: { id: "a-late", role: "assistant", body: "رد متأخر", cards: [], status: "sent" },
      thread: null,
    });
    await waitFor(() => expect(screen.queryByText("بيجهّز الرد…")).toBeNull());
    expect(screen.queryByText("رد متأخر")).toBeNull();
    expect(screen.queryByText("رسالة بطيئة")).toBeNull();
  });

  it("retried first send reuses the same client_key for thread creation", async () => {
    const client = makeClient();
    client.createThread
      .mockImplementationOnce(async () => {
        throw Object.assign(new Error("network"), { status: 0 });
      })
      .mockImplementation(async () => {
        const thread = { id: "t-new-1", title: null, status: "active", updated_at: iso(0) };
        client.state.threads.unshift(thread);
        return thread;
      });
    renderChat(client);
    const input = await composerReady();
    fireEvent.change(input, { target: { value: "جهز منشور" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText("لم تُرسل الرسالة.")).toBeTruthy();
    fireEvent.click(screen.getByTestId("bm-message-retry"));
    expect(await screen.findByText("تمام، طلبك اتسجل.")).toBeTruthy();
    const keys = client.createThread.mock.calls.map((call) => call[0].clientKey);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBeTruthy();
    expect(keys[0]).toBe(keys[1]);
  });
});
