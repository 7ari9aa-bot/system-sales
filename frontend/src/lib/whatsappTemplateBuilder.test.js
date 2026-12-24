/**
 * The template builder's rules, pinned one by one.
 *
 * Every limit here is Meta's own (and the server's, in gateway/whatsapp_templates.py). The point
 * of these tests is that a mistake is named under the field the owner is typing in, before a
 * review is spent, and that no shape the screen offers can be impossible to save.
 */
import { describe, expect, it } from "vitest";
import {
  LIMITS,
  SHAPES,
  applyShape,
  buildTemplatePayload,
  draftFromTemplate,
  message,
  newButton,
  newCard,
  newDraft,
  shapeById,
  variablesIn,
  visibleFields,
} from "@/lib/whatsappTemplateBuilder";

/** A valid plain draft, so each test only states what it changes. */
const plain = (overrides = {}) => ({
  ...newDraft(),
  name: "order_update",
  body: "طلبك {{1}} وصل",
  bodyExamples: ["1042"],
  ...overrides,
});

const errorsOf = (draft, lang = "en") => {
  const result = buildTemplatePayload(draft, lang);
  return result.ok ? {} : result.errors;
};

describe("variablesIn", () => {
  it("reads Meta's {{n}} placeholders in order, without repeats", () => {
    expect(variablesIn("طلبك {{1}} و{{2}} و{{1}}")).toEqual([1, 2]);
    expect(variablesIn("{{ 2 }}")).toEqual([2]);
    expect(variablesIn("no variables")).toEqual([]);
    expect(variablesIn(null)).toEqual([]);
  });
});

describe("newDraft and shapes", () => {
  it("starts as an empty plain Arabic draft", () => {
    const draft = newDraft();
    expect(draft.shape).toBe("plain");
    expect(draft.language).toBe("ar");
    expect(draft.body).toBe("");
    expect(draft.buttons).toEqual([]);
  });

  it("falls back to plain for an unknown shape instead of crashing", () => {
    expect(shapeById("nope").id).toBe("plain");
    expect(shapeById(undefined).id).toBe("plain");
  });

  it("renders only the fields the chosen shape owns", () => {
    expect(visibleFields({ shape: "plain" })).toEqual(["body", "footer", "buttons"]);
    expect(visibleFields({ shape: "otp" })).toEqual(["otp"]);
    expect(visibleFields({ shape: "carousel" })).toEqual(["body", "carousel"]);
  });

  it("drops the parts a new shape refuses instead of carrying them along", () => {
    const filled = {
      ...plain({ footer: "شكرا", buttons: [newButton("QUICK_REPLY")] }),
      headerText: "مرحبا",
    };
    const otp = applyShape(filled, "otp");
    expect(otp.body).toBe("");
    expect(otp.footer).toBe("");
    expect(otp.buttons).toEqual([]);
    expect(otp.headerText).toBe("");
    expect(otp.category).toBe("AUTHENTICATION");
  });

  it("picks the category each shape requires", () => {
    expect(applyShape(newDraft(), "carousel").category).toBe("MARKETING");
    expect(applyShape(newDraft(), "offer").category).toBe("MARKETING");
    expect(applyShape(newDraft(), "otp").category).toBe("AUTHENTICATION");
    // Leaving an OTP draft for a plain one cannot keep AUTHENTICATION behind.
    expect(applyShape(applyShape(newDraft(), "otp"), "plain").category).toBe("UTILITY");
  });
});

describe("buildTemplatePayload: the plain shape", () => {
  it("builds exactly the payload POST /message-templates takes", () => {
    const result = buildTemplatePayload(plain(), "ar");
    expect(result.ok).toBe(true);
    expect(result.payload).toEqual({
      name: "order_update",
      language: "ar",
      provider: "whatsapp",
      category: "UTILITY",
      body_text: "طلبك {{1}} وصل",
      header_text: null,
      footer: null,
      body_examples: ["1042"],
      header_examples: [],
      header_media: null,
      header_location: false,
      carousel: [],
      limited_time_offer: null,
      authentication: null,
      call_permission_request: false,
      buttons: [],
    });
  });

  it("names a missing or badly formed name under the name field", () => {
    expect(errorsOf(plain({ name: "" })).name).toBe("Template name is required");
    expect(errorsOf(plain({ name: "Order Update" })).name).toMatch(/lowercase/);
    expect(errorsOf(plain({ name: "a".repeat(LIMITS.name + 1) })).name).toMatch(/127/);
  });

  it("refuses a body that starts or ends with a variable", () => {
    expect(errorsOf(plain({ body: "{{1}} وصل" })).body).toMatch(/start or end/);
    expect(errorsOf(plain({ body: "وصل {{1}}" })).body).toMatch(/start or end/);
  });

  it("refuses a gap in the variable numbering", () => {
    const errors = errorsOf(plain({ body: "{{1}} و {{3}}", bodyExamples: ["a", "b"] }));
    expect(errors.body).toMatch(/no gap/);
  });

  it("asks for one example per variable", () => {
    // Not ending on a variable: Meta refuses a body whose last token is a placeholder, so the
    // body here has to be legal before the example rule can be the thing under test.
    const twoVars = "طلب {{1}} و {{2}} تم";
    const errors = errorsOf(plain({ body: twoVars, bodyExamples: ["only one"] }));
    expect(errors["body.examples"]).toMatch(/example/);
    expect(buildTemplatePayload(plain({ body: twoVars, bodyExamples: ["a", "b"] })).ok).toBe(true);
  });

  it("keeps a footer free of variables", () => {
    expect(errorsOf(plain({ footer: "{{1}}" })).footer).toMatch(/variables/);
    expect(buildTemplatePayload(plain({ footer: "فيه خدمة العملاء" })).ok).toBe(true);
  });
});

describe("buildTemplatePayload: headers", () => {
  it("refuses a text header longer than 60 characters or with two variables", () => {
    const long = applyShape(plain({ headerText: "x".repeat(LIMITS.header + 1) }), "text_header");
    expect(errorsOf(long)["header.text"]).toMatch(/60/);

    const twoVars = applyShape(
      plain({ headerText: "{{1}} {{2}}", headerExample: "a" }),
      "text_header",
    );
    expect(errorsOf(twoVars)["header.text"]).toMatch(/one variable/);
  });

  it("asks for the header variable's example value", () => {
    const draft = applyShape(plain({ headerText: "طلب {{1}}" }), "text_header");
    expect(errorsOf(draft)["header.example"]).toMatch(/example/);
    const filled = applyShape(
      plain({ headerText: "طلب {{1}}", headerExample: "1042" }),
      "text_header",
    );
    expect(buildTemplatePayload(filled).payload.header_text).toBe("طلب {{1}}");
    expect(buildTemplatePayload(filled).payload.header_examples).toEqual(["1042"]);
  });

  it("will not save a media header without Meta's uploaded handle", () => {
    const draft = applyShape(plain(), "media_header");
    expect(errorsOf(draft)["header.media"]).toMatch(/handle/);
    const filled = applyShape(plain(), "media_header");
    filled.headerMedia = { format: "video", handle: "h-1" };
    const result = buildTemplatePayload(filled);
    expect(result.ok).toBe(true);
    // Meta wants the format in capitals and the handle, never a link.
    expect(result.payload.header_media).toEqual({ format: "VIDEO", handle: "h-1" });
  });

  it("keeps a location header out of an AUTHENTICATION template", () => {
    const draft = {
      ...applyShape(plain(), "location_header"),
      category: "AUTHENTICATION",
      headerLocation: true,
    };
    expect(errorsOf(draft).header).toMatch(/UTILITY or MARKETING/);
  });
});

describe("buildTemplatePayload: OTP", () => {
  const otp = (overrides = {}) => ({ ...applyShape(newDraft(), "otp"), name: "login_code", ...overrides });

  it("sends Meta's own authentication block and no body of ours", () => {
    const result = buildTemplatePayload(otp());
    expect(result.ok).toBe(true);
    expect(result.payload.body_text).toBe("");
    expect(result.payload.authentication).toEqual({
      otp_type: "COPY_CODE",
      add_security_recommendation: true,
    });
  });

  it("refuses a code expiry outside Meta's 1 to 90 minutes", () => {
    const bad = otp();
    bad.otp = { ...bad.otp, codeExpirationMinutes: "120" };
    expect(errorsOf(bad)["otp.minutes"]).toMatch(/1 to 90/);
    const good = otp();
    good.otp = { ...good.otp, codeExpirationMinutes: "10" };
    expect(buildTemplatePayload(good).payload.authentication.code_expiration_minutes).toBe(10);
  });

  it("refuses an OTP template that is not categorized AUTHENTICATION", () => {
    expect(errorsOf(otp({ category: "UTILITY" })).category).toMatch(/AUTHENTICATION/);
  });
});

describe("buildTemplatePayload: carousel and offer", () => {
  const card = (overrides = {}) => ({ ...newCard(), headerMedia: { format: "IMAGE", handle: "h" }, ...overrides });

  it("refuses fewer than two or more than ten cards", () => {
    const one = { ...applyShape(plain(), "carousel"), carousel: [card()] };
    expect(errorsOf(one).carousel).toMatch(/2 to 10/);
  });

  it("refuses a card with no media handle, named by its own card", () => {
    const draft = {
      ...applyShape(plain(), "carousel"),
      carousel: [card({ headerMedia: { format: "IMAGE", handle: "" } }), card()],
    };
    expect(errorsOf(draft)["carousel.card.0.headerMedia"]).toMatch(/handle/);
  });

  it("refuses a body on some cards but not all", () => {
    const draft = {
      ...applyShape(plain(), "carousel"),
      carousel: [card({ body: "كارت أول" }), card()],
    };
    expect(errorsOf(draft).carousel).toMatch(/every card/);
  });

  it("builds the cards Meta expects when they are whole", () => {
    const draft = { ...applyShape(plain(), "carousel"), carousel: [card(), card()] };
    const result = buildTemplatePayload(draft);
    expect(result.ok).toBe(true);
    expect(result.payload.category).toBe("MARKETING");
    expect(result.payload.carousel).toHaveLength(2);
    expect(result.payload.carousel[0].header_media).toEqual({ format: "IMAGE", handle: "h" });
  });

  it("needs the offer's own text", () => {
    const draft = applyShape(plain(), "offer");
    expect(errorsOf(draft)["offer.text"]).toMatch(/needs its text/);
    const filled = { ...draft, offer: { text: "خصم ٢٠٪", hasExpiration: false } };
    const result = buildTemplatePayload(filled);
    expect(result.ok).toBe(true);
    expect(result.payload.limited_time_offer).toEqual({ text: "خصم ٢٠٪", has_expiration: false });
  });
});

describe("buildTemplatePayload: call permission", () => {
  const call = (overrides = {}) => ({
    ...applyShape(plain(), "call_permission"),
    callPermission: true,
    ...overrides,
  });

  it("sends the flag only when the shape asks for it", () => {
    expect(buildTemplatePayload(call()).payload.call_permission_request).toBe(true);
    const off = call({ callPermission: false });
    expect(buildTemplatePayload(off).payload.call_permission_request).toBe(false);
  });

  it("needs a body and a MARKETING or UTILITY category", () => {
    expect(errorsOf(call({ body: "" })).body).toMatch(/needs a body/);
    expect(errorsOf(call({ category: "AUTHENTICATION" })).category).toMatch(/MARKETING or UTILITY/);
  });
});

describe("buildTemplatePayload: buttons", () => {
  const withButtons = (buttons, overrides = {}) => plain({ buttons, ...overrides });

  it("refuses a URL button that is not https, or a variable anywhere but the end", () => {
    expect(errorsOf(withButtons([{ type: "URL", text: "افتح", url: "http://x.test" }]))["buttons.0.url"]).toMatch(/https/);
    const midVar = { type: "URL", text: "افتح", url: "https://x.test/{{1}}/done" };
    expect(errorsOf(withButtons([midVar]))["buttons.0.url"]).toMatch(/\{\{1\}\}/);
  });

  it("asks for the URL variable's example value", () => {
    const button = { type: "URL", text: "افتح", url: "https://x.test/{{1}}" };
    expect(errorsOf(withButtons([button]))["buttons.0.example"]).toMatch(/example/);
    expect(
      buildTemplatePayload(withButtons([{ ...button, example: "1042" }])).payload.buttons[0].url,
    ).toBe("https://x.test/{{1}}");
  });

  it("checks the phone number and the copy-code string", () => {
    expect(errorsOf(withButtons([{ type: "PHONE_NUMBER", text: "اتصل", phone_number: "12" }]))["buttons.0.phone_number"]).toMatch(/7 to 15/);
    expect(errorsOf(withButtons([{ type: "COPY_CODE", example: "" }]))["buttons.0.example"]).toMatch(/code/);
    expect(
      errorsOf(withButtons([{ type: "COPY_CODE", example: "x".repeat(LIMITS.copyCodeExample + 1) }]))["buttons.0.example"],
    ).toMatch(/20/);
  });

  it("keeps a catalog button inside a MARKETING template", () => {
    expect(errorsOf(withButtons([{ type: "CATALOG", text: "الكتالوج" }]))["buttons.0"]).toMatch(/MARKETING/);
    expect(
      buildTemplatePayload(withButtons([{ type: "CATALOG", text: "الكتالوج" }], { category: "MARKETING" })).ok,
    ).toBe(true);
  });

  it("enforces Meta's per-kind caps", () => {
    const urls = [1, 2, 3].map((n) => ({ type: "URL", text: `ل${n}`, url: `https://x.test/${n}` }));
    expect(errorsOf(withButtons(urls)).buttons).toMatch(/2 URL/);
    const phones = [1, 2].map((n) => ({ type: "PHONE_NUMBER", text: `ه${n}`, phone_number: "+201234567890" }));
    expect(errorsOf(withButtons(phones)).buttons).toMatch(/1 phone/);
    const many = Array.from({ length: LIMITS.buttons + 1 }, () => ({ type: "QUICK_REPLY", text: "موافق" }));
    expect(errorsOf(withButtons(many)).buttons).toMatch(/10/);
  });

  it("names its Flow exactly one way, and only navigates with a screen", () => {
    const twoRefs = { type: "FLOW", text: "افتح", flow_id: "1", flow_name: "booking" };
    expect(errorsOf(withButtons([twoRefs]))["buttons.0.flow"]).toMatch(/exactly one/);

    const badJson = { type: "FLOW", text: "افتح", flow_json: "{not json" };
    expect(errorsOf(withButtons([badJson]))["buttons.0.flow"]).toMatch(/JSON/);

    const screenOnDataExchange = {
      type: "FLOW",
      text: "افتح",
      flow_id: "1",
      flow_action: "data_exchange",
      navigate_screen: "SUMMARY",
    };
    expect(errorsOf(withButtons([screenOnDataExchange]))["buttons.0.screen"]).toMatch(/navigate/);

    const good = { type: "FLOW", text: "افتح", flow_name: "booking", flow_action: "navigate", navigate_screen: "FIRST" };
    const result = buildTemplatePayload(withButtons([good]));
    expect(result.ok).toBe(true);
    expect(result.payload.buttons[0]).toMatchObject({ type: "FLOW", flow_name: "booking", flow_action: "navigate" });
  });
});

describe("the screen never offers a shape that cannot be saved", () => {
  /** One minimal, complete draft per shape. */
  const valid = {
    plain: plain(),
    text_header: applyShape(plain({ headerText: "طلب {{1}}", headerExample: "1042" }), "text_header"),
    media_header: { ...applyShape(plain(), "media_header"), headerMedia: { format: "IMAGE", handle: "h" } },
    location_header: applyShape(plain(), "location_header"),
    carousel: {
      ...applyShape(plain(), "carousel"),
      carousel: [
        { ...newCard(), headerMedia: { format: "IMAGE", handle: "h1" } },
        { ...newCard(), headerMedia: { format: "IMAGE", handle: "h2" } },
      ],
    },
    offer: { ...applyShape(plain(), "offer"), offer: { text: "خصم ٢٠٪", hasExpiration: true } },
    otp: { ...applyShape(newDraft(), "otp"), name: "login_code" },
    call_permission: { ...applyShape(plain(), "call_permission"), callPermission: true },
  };

  it("covers every shape the screen lists", () => {
    expect(Object.keys(valid).sort()).toEqual(SHAPES.map((s) => s.id).sort());
  });

  it.each(SHAPES.map((s) => s.id))("%s builds a payload", (id) => {
    const result = buildTemplatePayload(valid[id], "ar");
    expect(result.ok, JSON.stringify(result.ok ? {} : result.errors)).toBe(true);
    expect(result.payload.name).toMatch(/^[a-z0-9_]+$/);
  });
});

describe("messages", () => {
  it("answers in the reader's language and never returns undefined", () => {
    expect(message("nameRequired", "ar")).toBe("اسم القالب مطلوب");
    expect(message("nameRequired", "en")).toBe("Template name is required");
    expect(message("noSuchKey", "en")).toBe("noSuchKey");
    expect(errorsOf(plain({ name: "" }), "ar").name).toBe("اسم القالب مطلوب");
  });
});

describe("draftFromTemplate: editing reads the stored components back", () => {
  const stored = (overrides = {}) => ({
    name: "order_update",
    language: "ar",
    category: "UTILITY",
    body_text: "طلبك {{1}} وصل",
    components: [
      { type: "HEADER", format: "TEXT", text: "طلب {{1}}", example: { header_text: ["1042"] } },
      { type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } },
      { type: "FOOTER", text: "شكرًا لثقتك" },
      {
        type: "BUTTONS",
        buttons: [
          { type: "QUICK_REPLY", text: "تتبع الطلب" },
          { type: "URL", text: "افتح", url: "https://example.com/o/{{1}}", example: ["1042"] },
          { type: "COPY_CODE", example: "SALE20" },
        ],
      },
    ],
    ...overrides,
  });

  it("round-trips a text-header template without dropping a part on save", () => {
    const draft = draftFromTemplate(stored());
    expect(draft.shape).toBe("text_header");
    expect(draft.headerText).toBe("طلب {{1}}");
    expect(draft.headerExample).toBe("1042");
    expect(draft.bodyExamples).toEqual(["1042"]);
    expect(draft.footer).toBe("شكرًا لثقتك");
    expect(draft.buttons.map((b) => b.type)).toEqual(["QUICK_REPLY", "URL", "COPY_CODE"]);
    expect(draft.buttons[1].example).toBe("1042");
    const result = buildTemplatePayload(draft, "ar");
    expect(result.ok, JSON.stringify(result.ok ? {} : result.errors)).toBe(true);
    expect(result.payload.header_text).toBe("طلب {{1}}");
    expect(result.payload.buttons).toHaveLength(3);
  });

  it("reads media, location, carousel, offer, OTP and call-permission shapes", () => {
    const media = draftFromTemplate(stored({
      components: [
        { type: "HEADER", format: "IMAGE", example: { header_handle: ["handle-1"] } },
        { type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } },
      ],
    }));
    expect(media.shape).toBe("media_header");
    expect(media.headerMedia).toEqual({ format: "IMAGE", handle: "handle-1" });

    const location = draftFromTemplate(stored({
      components: [
        { type: "HEADER", format: "LOCATION" },
        { type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } },
      ],
    }));
    expect(location.shape).toBe("location_header");
    expect(location.headerLocation).toBe(true);

    const carousel = draftFromTemplate(stored({
      category: "MARKETING",
      components: [
        { type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } },
        {
          type: "CAROUSEL",
          cards: [1, 2].map((n) => ({
            components: [
              { type: "HEADER", format: "IMAGE", example: { header_handle: [`h${n}`] } },
              { type: "BODY", text: `منتج ${n}` },
              { type: "BUTTONS", buttons: [{ type: "QUICK_REPLY", text: "اشترِ" }] },
            ],
          })),
        },
      ],
    }));
    expect(carousel.shape).toBe("carousel");
    expect(carousel.carousel).toHaveLength(2);
    expect(carousel.carousel[1].headerMedia.handle).toBe("h2");
    expect(buildTemplatePayload(carousel, "ar").ok).toBe(true);

    const offer = draftFromTemplate(stored({
      category: "MARKETING",
      components: [
        { type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } },
        { type: "LIMITED_TIME_OFFER", limited_time_offer: { text: "خصم", has_expiration: true } },
      ],
    }));
    expect(offer.shape).toBe("offer");
    expect(offer.offer.text).toBe("خصم");

    const otp = draftFromTemplate(stored({
      category: "AUTHENTICATION",
      body_text: "",
      components: [
        { type: "BODY", add_security_recommendation: true },
        { type: "FOOTER", code_expiration_minutes: 10 },
        { type: "BUTTONS", buttons: [{ type: "OTP", otp_type: "ONE_TAP" }] },
      ],
    }));
    expect(otp.shape).toBe("otp");
    expect(otp.otp).toEqual({
      otpType: "ONE_TAP",
      addSecurityRecommendation: true,
      codeExpirationMinutes: "10",
    });
    expect(buildTemplatePayload(otp, "ar").ok).toBe(true);

    const call = draftFromTemplate(stored({
      components: [
        { type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } },
        { type: "call_permission_request" },
      ],
    }));
    expect(call.shape).toBe("call_permission");
    expect(buildTemplatePayload(call, "ar").payload.call_permission_request).toBe(true);
  });

  it("a component-less legacy template reads as plain, body intact", () => {
    const draft = draftFromTemplate(stored({ category: null, components: [] }));
    expect(draft.shape).toBe("plain");
    expect(draft.body).toBe("طلبك {{1}} وصل");
    expect(draft.category).toBe("UTILITY");
  });

  it("AUTHENTICATION on a non-OTP shape is refused before Meta sees it", () => {
    expect(errorsOf(plain({ category: "AUTHENTICATION" })).category).toMatch(/only for a verification/);
  });

  it("choosing the call-permission shape arms the component by itself", () => {
    const draft = applyShape(plain(), "call_permission");
    expect(buildTemplatePayload(draft, "ar").payload.call_permission_request).toBe(true);
  });
});
