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
        published={null}
        publishedChanges={[]}
        publishError=""
        versionsLoaded
        onPublish={vi.fn()}
        {...props}
      />
    </I18nProvider>,
  );

const publishedV4 = { id: "v4", version: 4, status: "published", published_at: "2026-12-06T10:00:00Z" };

describe("publish bar", () => {
  it("says the first publish freezes the saved settings as version 1", () => {
    const out = html();
    expect(out).toContain('data-testid="agent-publish-bar"');
    expect(out).toContain("لم تُنشر بعد");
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

  it("shows the live version and its publish time when saved matches published", () => {
    const out = html({ published: publishedV4 });
    expect(out).toContain("حية");
    expect(out).toContain('data-testid="agent-publish-live-version"');
    expect(out).toContain("النسخة 4");
    expect(out).toContain("الوكيل يجيب بهذه الإعدادات");
  });

  it("names the changed sections and counts them on the button when the draft moved ahead", () => {
    const out = html({ published: publishedV4, publishedChanges: ["personality", "voice"] });
    expect(out).toContain("مسودة");
    expect(out).toContain("ما زال يجيب بالنسخة 4");
    expect(out).toContain("نشر 2 تغييرات");
    expect(out).toContain('data-testid="agent-publish-change-personality"');
    expect(out).toContain("الشخصية");
    expect(out).toContain('data-testid="agent-publish-change-voice"');
    expect(out).toContain("الصوت");
  });

  it("never presents 'not loaded' as 'never published'", () => {
    const out = html({ published: null, versionsLoaded: false });
    expect(out).not.toContain("لم تُنشر بعد");
    expect(out).toContain("جارٍ معرفة النسخة الحية");
  });

  it("shows a publish error", () => {
    const out = html({ publishError: "تعذّر النشر." });
    expect(out).toContain("تعذّر النشر.");
  });

  it("shows a versions load failure instead of a wrong state", () => {
    const out = html({ versionsError: "تعذّرت قراءة النسخ المنشورة." });
    expect(out).toContain("تعذّرت قراءة النسخ المنشورة.");
  });
});
