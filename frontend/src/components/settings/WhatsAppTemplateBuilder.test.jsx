/**
 * The template builder's screen, as opposed to its rules (lib/whatsappTemplateBuilder.test.js).
 *
 * What is pinned here is the part the audit called a fixed header/body/footer form: the screen
 * renders the fields of the shape the owner picked and nothing else, and the preview shows the
 * exact payload (or the exact field errors) that would travel to POST /message-templates. A shape
 * that owns no body must not show a body box, because a leftover box is how a component nobody
 * chose ends up in a template that Meta then rejects.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { applyShape, newCard, newDraft } from "@/lib/whatsappTemplateBuilder";
import WhatsAppTemplateBuilder from "./WhatsAppTemplateBuilder";

const render = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider>
      <WhatsAppTemplateBuilder lang="en" onCreate={() => {}} onSubmit={() => {}} {...props} />
    </I18nProvider>,
  );

const draftFor = (shapeId, overrides = {}) => ({ ...applyShape(newDraft(), shapeId), ...overrides });

/** The preview carries either the payload or the errors; read it back as data. */
const preview = (html) => {
  const start = html.indexOf('data-testid="template-payload-preview"');
  const open = html.indexOf(">", start);
  const end = html.indexOf("</pre>", open);
  return JSON.parse(html.slice(open + 1, end).replace(/&quot;/g, '"').replace(/&amp;/g, "&"));
};

describe("WhatsAppTemplateBuilder", () => {
  test("offers every shape Meta defines, and starts on the plain one", () => {
    const html = render();
    for (const label of ["Plain message", "Text header", "Media header", "Location header", "Card carousel", "Limited-time offer", "Verification code (OTP)", "Call permission request"]) {
      expect(html).toContain(label);
    }
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain('data-testid="whatsapp-template-builder"');
  });

  test("a plain message shows body, footer and buttons but no header or OTP controls", () => {
    const html = render();
    expect(html).toContain('aria-label="Message body"');
    expect(html).toContain('aria-label="Footer"');
    expect(html).not.toContain('aria-label="Text header"');
    expect(html).not.toContain('aria-label="OTP type"');
    expect(html).not.toContain('aria-label="Uploaded asset handle"');
  });

  test("an OTP draft shows the OTP controls and no body box at all", () => {
    const html = render({ initialDraft: draftFor("otp") });
    expect(html).toContain('aria-label="OTP type"');
    expect(html).toContain('aria-label="Code expiry (minutes, optional)"');
    expect(html).toContain('aria-label="Add a security recommendation"');
    expect(html).not.toContain('aria-label="Message body"');
    expect(html).not.toContain('aria-label="Footer"');
  });

  test("a carousel draft shows its cards and refuses a footer", () => {
    const html = render({
      initialDraft: draftFor("carousel", { body: "اختار عرضك", carousel: [newCard(), newCard()] }),
    });
    expect(html).toContain("Add card");
    expect(html).toContain('aria-label="Media type #1"');
    expect(html).toContain('aria-label="Uploaded asset handle #2"');
    expect(html).not.toContain('aria-label="Footer"');
  });

  test("a media header asks for the uploaded handle, which is what Meta takes", () => {
    const html = render({ initialDraft: draftFor("media_header", { body: "صورة" }) });
    expect(html).toContain('aria-label="Uploaded asset handle"');
    expect(html).toContain("Meta takes the uploaded asset&#x27;s handle, not a link");
  });

  test("the preview is the payload the server will receive, not a summary", () => {
    const html = render({
      initialDraft: draftFor("text_header", {
        name: "order_update",
        headerText: "طلبك",
        body: "طلبك {{1}} وصل",
        bodyExamples: ["1042"],
      }),
    });
    const payload = preview(html);
    expect(payload.name).toBe("order_update");
    expect(payload.provider).toBe("whatsapp");
    expect(payload.category).toBe("UTILITY");
    expect(payload.header_text).toBe("طلبك");
    expect(payload.body_examples).toEqual(["1042"]);
  });

  test("an invalid draft previews the field errors instead of a payload", () => {
    const html = render();
    const shown = preview(html);
    expect(shown.name).toBe("Template name is required");
    expect(shown.body).toBe("The message body is required");
  });
});
