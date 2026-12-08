import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import MessageList, { turnErrorText, unsavedLiveLines } from "./MessageList";

const base = [
  { id: "m1", role: "user", status: "completed", sequence_no: 1, content: "كم المبيعات؟", created_at: "2026-12-05T10:00:00Z" },
  { id: "m2", role: "assistant", status: "completed", sequence_no: 2, content: "المبيعات 12,000", created_at: "2026-12-05T10:00:05Z" },
];

const html = (props, provider = { forceLang: "ar" }) =>
  renderToStaticMarkup(
    <I18nProvider {...provider}>
      <MessageList messages={base} {...props} />
    </I18nProvider>,
  );

describe("voice turns in the thread", () => {
  it("marks a spoken turn with the voice badge and the not-verbatim note", () => {
    const spoken = base.map((m) => (m.id === "m2" ? { ...m, modality: "live_voice" } : m));
    const out = html({ messages: spoken });
    expect(out).toContain('data-testid="assistant-voice-marker"');
    expect(out).toContain('data-testid="assistant-voice-note"');
    expect(out).toContain("النص قد لا يكون حرفياً");
  });

  it("leaves typed turns unmarked", () => {
    const out = html({});
    expect(out).not.toContain('data-testid="assistant-voice-marker"');
    expect(out).not.toContain('data-testid="assistant-voice-note"');
  });

  it("shows the Memory updated notice under an answer that saved memory", () => {
    const out = html({
      memoryNotices: { m2: [{ id: "n1", content: "العميل يفضل الدفع كاش" }] },
    });
    expect(out).toContain('data-testid="assistant-memory-updated"');
    expect(out).toContain("تم تحديث الذاكرة");
    expect(out).toContain("العميل يفضل الدفع كاش");
  });

  it("also reads memory_updated off the message itself", () => {
    const withNotice = base.map((m) =>
      m.id === "m2" ? { ...m, memory_updated: [{ id: "n1", content: "يفضل التوصيل السريع" }] } : m,
    );
    const out = html({ messages: withNotice });
    expect(out).toContain('data-testid="assistant-memory-updated"');
    expect(out).toContain("يفضل التوصيل السريع");
  });

  it("renders the live transcript in the thread, interim captions visibly distinct", () => {
    const out = html({
      liveTranscript: {
        lines: [{ role: "user", text: "كم مبيعات اليوم؟" }],
        interim: { role: "assistant", text: "المبيعات اليوم…" },
      },
    });
    expect(out).toContain('data-testid="assistant-live-transcript"');
    expect(out).toContain('data-testid="assistant-live-line"');
    expect(out).toContain("كم مبيعات اليوم؟");
    expect(out).toContain('data-testid="assistant-live-interim"');
    expect(out).toContain("المبيعات اليوم…");
  });

  it("renders nothing live when there is no call", () => {
    expect(html({})).not.toContain('data-testid="assistant-live-transcript"');
    expect(html({ liveTranscript: { lines: [], interim: null } })).not.toContain(
      'data-testid="assistant-live-transcript"',
    );
  });

  it("shows a failed turn in Arabic, never the raw error code (H4)", () => {
    const failed = [
      { id: "m1", role: "user", status: "completed", sequence_no: 1, content: "كم المبيعات؟", created_at: "2026-12-05T10:00:00Z" },
      { id: "m2", role: "assistant", status: "failed", sequence_no: 2, error_code: "run_failed", content: "", created_at: "2026-12-05T10:00:05Z" },
    ];
    const out = html({ messages: failed });
    expect(out).toContain('data-testid="assistant-turn-error"');
    expect(out).toContain("تعذّر إكمال هذا الرد");
    expect(out).not.toContain("run_failed");
    // The retry button is still there.
    expect(out).toContain("إعادة المحاولة");
  });

  it("labels the interim caption visibly, with the mic badge — not opacity alone (M4)", () => {
    const out = html({
      liveTranscript: {
        lines: [],
        interim: { role: "assistant", text: "المبيعات اليوم…" },
      },
    });
    expect(out).toContain('data-testid="assistant-live-interim"');
    expect(out).toContain("نص مؤقت أثناء الكلام — لم يُحفظ بعد");
    expect(out).toContain("المبيعات اليوم…");
  });

  it("marks unsaved lines of a finished call as not saved (M10)", () => {
    const out = html({
      liveTranscript: {
        lines: [{ role: "assistant", text: "سطر لم يحفظه الخادم" }],
        interim: null,
        unsaved: true,
      },
    });
    expect(out).toContain('data-testid="assistant-live-unsaved"');
    expect(out).toContain("لم تُحفظ في المحادثة بعد");
    expect(out).toContain("سطر لم يحفظه الخادم");
  });
});

describe("unsavedLiveLines (M10) — a line is saved only when the thread has it", () => {
  const saved = [
    { id: "m1", role: "user", status: "completed", content: "كم المبيعات؟" },
    { id: "m2", role: "assistant", status: "completed", content: "المبيعات 12,000" },
  ];
  it("keeps only the lines no message carries, matching role and text", () => {
    const lines = [
      { role: "user", text: "كم المبيعات؟" },
      { role: "assistant", text: "المبيعات 12,000" },
      { role: "assistant", text: "سطر لم يحفظه الخادم" },
      { role: "user", text: "المبيعات 12,000" },
    ];
    expect(unsavedLiveLines(lines, saved)).toEqual([
      { role: "assistant", text: "سطر لم يحفظه الخادم" },
      { role: "user", text: "المبيعات 12,000" },
    ]);
  });

  it("keeps everything when the thread is empty, and nothing when all lines landed", () => {
    const lines = [{ role: "assistant", text: "أهلاً" }];
    expect(unsavedLiveLines(lines, [])).toEqual(lines);
    expect(unsavedLiveLines(lines, [{ role: "assistant", content: "أهلاً" }])).toEqual([]);
  });
});

describe("turnErrorText (H4)", () => {
  it("falls back to the plain line for an unknown code or a missing one", () => {
    const t = (key, fallback) => fallback ?? key;
    expect(turnErrorText("weird_code", t)).toBe("salesAssistant.turnError.unknown");
    expect(turnErrorText(undefined, t)).toBe("salesAssistant.turnError.run_failed");
  });
});

describe("failed turn retry (live 2026-12-08: the button looked like a no-op)", () => {
  const failed = [
    { id: "m1", role: "user", status: "completed", sequence_no: 1, content: "بعت بكام النهارده؟", created_at: "2026-12-08T20:24:00Z" },
    { id: "m2", role: "assistant", status: "failed", sequence_no: 2, error_code: "run_failed", content: "", created_at: "2026-12-08T20:24:05Z" },
  ];

  it("retry is enabled and labelled when idle", () => {
    const out = html({ messages: failed, onRetry: () => {} });
    expect(out).toContain('data-testid="assistant-retry"');
    expect(out).toContain("إعادة المحاولة");
    expect(out).not.toContain("جارٍ إعادة المحاولة");
  });

  it("retry shows its pending state and disables while running", () => {
    const out = html({ messages: failed, onRetry: () => {}, retrying: true });
    expect(out).toContain("جارٍ إعادة المحاولة…");
    expect(out).toContain("disabled");
  });
});
