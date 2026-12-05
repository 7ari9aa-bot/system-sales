import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import MessageList from "./MessageList";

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
});
