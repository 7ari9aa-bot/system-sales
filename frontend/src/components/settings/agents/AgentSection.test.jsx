// @vitest-environment jsdom
/** M1/M9 helpers: "not stored" names the fields, save errors are translated.
 *
 *  The helpers take the translator as an argument, so they are tested through
 *  the real Arabic dictionary: what the owner reads is what is asserted.
 *  `Probe` runs the assertions during render and renders nothing — the helpers
 *  are pure, so this is the lightest way to hand them the real translator
 *  without a DOM.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { I18nProvider, useT } from "@/lib/i18n";
import { fieldLabel, notStoredText, saveErrorText } from "./AgentSection";
import AgentSection from "./AgentSection";

function Probe({ run }) {
  run(useT());
  return null;
}

const check = (run) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <Probe run={run} />
    </I18nProvider>,
  );

describe("notStoredText (M1) — the message names the unstored fields", () => {
  it("lists known fields in the owner's words", () => {
    check((t) => {
      const text = notStoredText(["voice_id", "channels"], t);
      expect(text).toContain("لم يحفظ هذا الإعداد بعد");
      expect(text).toContain("الصوت");
      expect(text).toContain("القنوات");
    });
  });

  it("falls back to the raw key for a field with no label", () => {
    check((t) => {
      expect(notStoredText(["future_field"], t)).toContain("future_field");
      expect(fieldLabel("future_field", t)).toBe("future_field");
    });
  });

  it("stays generic when nothing is named", () => {
    check((t) => {
      expect(notStoredText([], t)).toBe(
        "الخادم لم يحفظ هذا الإعداد بعد — اختيارك محفوظ في هذه الصفحة.",
      );
    });
  });
});

describe("saveErrorText (M9) — common failures in the owner's words", () => {
  it("translates a version conflict instead of showing the raw 412", () => {
    check((t) => {
      const err = Object.assign(new Error("HTTP 412"), { status: 412 });
      expect(saveErrorText(err, t)).toContain("تغيّرت الإعدادات في مكان آخر");
      expect(saveErrorText(err, t)).not.toContain("412");
    });
  });

  it("translates a permission denial and a network failure", () => {
    check((t) => {
      expect(saveErrorText(Object.assign(new Error("Forbidden"), { status: 403 }), t)).toContain(
        "ليست لديك صلاحية",
      );
      expect(
        saveErrorText(Object.assign(new Error("Failed to fetch"), { status: 0 }), t),
      ).toContain("تحقق من الاتصال");
    });
  });

  it("translates a 422 validation failure instead of the raw English message (N2)", () => {
    check((t) => {
      const err = Object.assign(new Error("handoff_rules is too long (5123 > 5000 chars)"), {
        status: 422,
      });
      expect(saveErrorText(err, t)).toContain("تحقق من القيم");
      expect(saveErrorText(err, t)).not.toContain("handoff_rules is too long");
    });
  });

  it("keeps an unknown server message instead of hiding it", () => {
    check((t) => {
      const err = Object.assign(new Error("قاعدة البيانات غير متاحة"), { status: 500 });
      expect(saveErrorText(err, t)).toContain("قاعدة البيانات غير متاحة");
    });
  });
});

describe("dirty badge (N1) — unsaved work is visible on the section", () => {
  it("shows 'غير محفوظ' on a dirty section and nothing on a clean one", () => {
    const dirty = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <AgentSection testId="agent-identity" title="الهوية" onSave={async () => ({})} dirty>
          <p>field</p>
        </AgentSection>
      </I18nProvider>,
    );
    expect(dirty).toContain('data-testid="agent-identity-dirty"');
    expect(dirty).toContain("غير محفوظ");
    const clean = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <AgentSection testId="agent-identity" title="الهوية" onSave={async () => ({})}>
          <p>field</p>
        </AgentSection>
      </I18nProvider>,
    );
    expect(clean).not.toContain("agent-identity-dirty");
  });
});
