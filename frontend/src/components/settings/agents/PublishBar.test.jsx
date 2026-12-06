import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import PublishBar from "./PublishBar";

const html = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <PublishBar
        dirty={false}
        publishing={false}
        publishedVersion={null}
        publishError=""
        onPublish={vi.fn()}
        {...props}
      />
    </I18nProvider>,
  );

describe("publish bar", () => {
  it("says saved settings do not take effect until published", () => {
    const out = html();
    expect(out).toContain('data-testid="agent-publish-bar"');
    expect(out).toContain("المحفوظ لا يعمل حتى يُنشر");
    expect(out).toContain('data-testid="agent-publish"');
    expect(out).toContain("نشر الإعدادات");
  });

  it("disables publish while the agent has unsaved edits, and says why", () => {
    const out = html({ dirty: true });
    // The attribute, not the `disabled:` Tailwind variant in the class list.
    expect(out).toContain('disabled=""');
    expect(out).toContain("احفظ التغييرات أولاً");
  });

  it("disables publish while a publish is in flight", () => {
    const out = html({ publishing: true });
    expect(out).toContain('disabled=""');
    expect(out).toContain("جارٍ النشر…");
  });

  it("leaves publish enabled when nothing is dirty and nothing is publishing", () => {
    expect(html()).not.toContain('disabled=""');
  });

  it("shows the live version after a publish", () => {
    const out = html({ publishedVersion: 4 });
    expect(out).toContain("تم النشر — النسخة الحية الآن 4.");
  });

  it("shows a publish error", () => {
    const out = html({ publishError: "تعذّر النشر." });
    expect(out).toContain("تعذّر النشر.");
  });
});
