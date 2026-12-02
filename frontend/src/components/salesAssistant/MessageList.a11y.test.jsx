import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import MessageList from "./MessageList";

const answered = [
  { id: "a1", role: "user", status: "completed", sequence_no: 1, content: "كام مبيعات الشهر؟" },
  { id: "a2", role: "assistant", status: "completed", sequence_no: 2, content: "المبيعات 12,000" },
];

const html = (props, provider = {}) =>
  renderToStaticMarkup(
    <I18nProvider {...provider}>
      <MessageList messages={answered} {...props} />
    </I18nProvider>,
  );

describe("the conversation is announced, not only drawn", () => {
  it("marks the answer column as a polite live log with a name", () => {
    const out = html({});
    const column = /<div[^>]*data-testid="assistant-column"[^>]*>/.exec(out)?.[0] || "";
    expect(column).toContain('role="log"');
    expect(column).toContain('aria-live="polite"');
    expect(column).toMatch(/aria-label="[^"]+"/);
  });

  it("marks the waiting state as a status so the owner hears that work started", () => {
    const out = html({ pending: true });
    const pending = /<div[^>]*data-testid="assistant-pending"[^>]*>/.exec(out)?.[0] || "";
    expect(pending).toContain('role="status"');
    expect(pending).toContain('aria-live="polite"');
  });

  it("names the log in Arabic on the assistant surface", () => {
    const out = html({}, { forceLang: "ar" });
    const label = /aria-label="([^"]*)"/.exec(out)?.[1] || "";
    expect(label).toMatch(/[\u0600-\u06FF]/);
  });
});
