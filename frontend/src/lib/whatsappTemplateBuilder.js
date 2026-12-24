// Building a WhatsApp template, the way Meta's own reference pages define one.
//
// The send side (templateForm.js) starts from a template that already exists. This file is the
// other half: what the owner fills in to CREATE one, and the exact payload POST /message-templates
// takes. Every limit below is the one the server enforces in
// `backend/app/modules/conversations/gateway/whatsapp_templates.py`; it is repeated here so the
// person sees the problem while typing instead of after a round trip to Meta, where a rejected
// template has already cost a review.
//
// The form is schema-driven: `shapes()` says which shapes exist and which fields each one owns,
// so the screen renders controls from the schema instead of a fixed header/body/footer form.

const MESSAGES = {
  nameRequired: ["اسم القالب مطلوب", "Template name is required"],
  nameTooLong: ["اسم القالب أطول من ١٢٧ حرف", "A template name is at most 127 characters"],
  nameFormat: [
    "اسم القالب بحروف إنجليزية صغيرة وأرقام وشرطة سفلية فقط",
    "A template name uses lowercase letters, digits and underscores only",
  ],
  bodyRequired: ["نص الرسالة مطلوب", "The message body is required"],
  bodyTooLong: ["نص الرسالة أطول من ١٠٢٤ حرف", "The body is at most 1024 characters"],
  bodyEdge: [
    "لا تبدأ الرسالة بمتغيّر ولا تنتهي به",
    "The body may not start or end with a variable",
  ],
  headerTooLong: ["العنوان أطول من ٦٠ حرف", "The header is at most 60 characters"],
  headerOneVar: ["العنوان يحمل متغيّر واحد على الأكثر", "A header carries at most one variable"],
  headerExample: ["اكتب مثال لقيمة المتغيّر في العنوان", "Give an example value for the header variable"],
  footerTooLong: ["التذييل أطول من ٦٠ حرف", "The footer is at most 60 characters"],
  footerNoVars: ["لا يقبل التذييل متغيّرات", "A footer cannot carry variables"],
  gaps: ["المتغيّرات لازم تكون {{1}} {{2}} بالترتيب من غير فجوات", "Variables must be {{1}}, {{2}}... with no gap"],
  examples: ["اكتب مثال لكل متغيّر", "Give an example value for every variable"],
  oneHeader: ["القالب له عنوان واحد: نص أو وسائط أو موقع", "A template carries one header: text, media or location"],
  locationCategory: [
    "عنوان الموقع في قالب UTILITY أو MARKETING بس",
    "A location header is only in a UTILITY or MARKETING template",
  ],
  mediaHandle: [
    "ارفع الملف الأول، وبعدها بيتحفظ مقبضه هنا",
    "Upload the file first; its handle is saved here",
  ],
  carouselCategory: ["الألبوم في قالب MARKETING بس", "A carousel is only available in a MARKETING template"],
  carouselCount: ["الألبوم من ٢ لـ ١٠ كروت", "A carousel carries 2 to 10 cards"],
  carouselBodyAll: [
    "لو كارت فيه نص، كل الكروت لازم يكون فيها نص",
    "If one card has a body text, every card must have one",
  ],
  carouselNoFooter: ["قالب الألبوم لا تذييل له", "A carousel template carries no footer"],
  carouselCardButtons: ["الكارت فيه زرّين على الأكثر", "A card carries at most 2 buttons"],
  offerCategory: [
    "العرض محدود الوقت في قالب MARKETING بس",
    "A limited-time offer is only available in a MARKETING template",
  ],
  offerNoFooter: ["قالب العرض لا تذييل له", "A limited-time offer template cannot carry a footer"],
  offerText: ["اكتب نص العرض", "A limited-time offer needs its text"],
  otpCategory: ["قالب رمز التحقق لازم يكون AUTHENTICATION", "An OTP template must be categorized AUTHENTICATION"],
  authShape: ["تصنيف AUTHENTICATION لقالب رمز التحقق بس", "The AUTHENTICATION category is only for a verification-code template"],
  otpNoBody: [
    "نص رمز التحقق مكتوب من ميتا: اختار الخيارات بدل ما تكتب نص",
    "An OTP template's body is written by Meta: choose the options, not a body",
  ],
  otpNoFooter: ["تذييل رمز التحقق هو سطر ميتا، وليس نصًا من عندك", "An OTP template's footer is Meta's expiry line"],
  otpNoButtons: ["زر رمز التحقق من ميتا نفسها", "An OTP template's button is Meta's own OTP button"],
  otpMinutes: ["صلاحية الرمز من ١ لـ ٩٠ دقيقة", "Code expiry is a whole number of minutes from 1 to 90"],
  callCategory: [
    "طلب إذن المكالمة في قالب MARKETING أو UTILITY بس",
    "A call permission request template must be MARKETING or UTILITY",
  ],
  callBody: ["طلب إذن المكالمة محتاج نص", "A call permission request template needs a body"],
  callNoOthers: [
    "لا يقبل طلب إذن المكالمة رمز تحقق ولا ألبومًا ولا عرضًا ولا أزرارًا",
    "A call permission request cannot be combined with an OTP body, a carousel, an offer or buttons",
  ],
  buttonsMax: ["١٠ أزرار على الأكثر", "At most 10 buttons"],
  buttonText: ["نص الزر من ١ لـ ٢٥ حرف", "A button label is 1 to 25 characters"],
  quickRepliesMax: ["١٠ ردود سريعة على الأكثر", "At most 10 quick replies"],
  urlMax: ["زرّين رابط على الأكثر", "At most 2 URL buttons"],
  phoneMax: ["زر رقم واحد على الأكثر", "At most 1 phone button"],
  copyMax: ["زر نسخ واحد على الأكثر", "At most 1 copy-code button"],
  voiceMax: ["زر مكالمة صوتية واحد على الأكثر", "At most 1 voice call button"],
  catalogMax: ["زر كتالوج واحد على الأكثر", "At most 1 catalog button"],
  catalogCategory: ["زر الكتالوج في قالب MARKETING بس", "A catalog button is only in a MARKETING template"],
  copyExample: ["زر النسخ يحتاج الكود الذي ينسخه (٢٠ حرفًا على الأكثر)", "A copy-code button needs the code it copies (at most 20 characters)"],
  urlHttps: ["زر الرابط محتاج لينك https://", "A URL button needs an https:// link"],
  urlVar: ["الرابط يقدر ينتهي بـ {{1}} بس", "A URL may only end with {{1}}"],
  urlExample: ["اكتب مثال لقيمة الرابط", "Give an example value for the URL variable"],
  phoneDigits: ["رقم الزر أرقام من ٧ لـ ١٥، وممكن يبدأ بـ +", "A phone button needs 7 to 15 digits, optionally starting with +"],
  flowRef: [
    "زر الـ Flow يسمّي الفلو بطريقة واحدة: flow_id أو flow_name أو flow_json",
    "A flow button names its Flow by exactly one of flow_id, flow_name or flow_json",
  ],
  flowJson: ["flow_json لازم يكون JSON صحيح", "flow_json must be valid JSON"],
  flowScreen: ["شاشة الـ navigate خاصة بزر navigate فقط", "navigate_screen belongs to a navigate flow button"],
  saveFailed: ["تعذّر حفظ القالب. حاول مرة أخرى", "The template could not be saved. Try again"],
};

/** A message in the owner's language. */
export function message(key, lang = "ar") {
  const pair = MESSAGES[key];
  if (!pair) return key;
  return lang === "ar" ? pair[0] : pair[1];
}

export const LIMITS = Object.freeze({
  name: 127,
  body: 1024,
  header: 60,
  footer: 60,
  buttonText: 25,
  buttons: 10,
  quickReplies: 10,
  urlButtons: 2,
  phoneButtons: 1,
  copyCodeButtons: 1,
  voiceCallButtons: 1,
  catalogButtons: 1,
  copyCodeExample: 20,
  carouselMin: 2,
  carouselMax: 10,
  carouselButtons: 2,
  otpMinutesMin: 1,
  otpMinutesMax: 90,
});

export const CATEGORIES = Object.freeze(["UTILITY", "MARKETING", "AUTHENTICATION"]);
export const HEADER_MEDIA_FORMATS = Object.freeze(["IMAGE", "VIDEO", "GIF", "DOCUMENT"]);
export const OTP_TYPES = Object.freeze(["COPY_CODE", "ONE_TAP", "ZERO_TAP"]);
export const FLOW_ACTIONS = Object.freeze(["navigate", "data_exchange"]);
export const FLOW_REFERENCES = Object.freeze(["flow_id", "flow_name", "flow_json"]);
export const BUTTON_TYPES = Object.freeze([
  "QUICK_REPLY",
  "URL",
  "PHONE_NUMBER",
  "COPY_CODE",
  "VOICE_CALL",
  "CATALOG",
  "FLOW",
]);

/**
 * The shapes a WhatsApp template can take, each with the fields it owns.
 * `owns` drives which controls the screen renders; `hidden` names the parts a shape refuses.
 */
export const SHAPES = Object.freeze([
  {
    id: "plain",
    ar: "رسالة عادية",
    en: "Plain message",
    owns: ["body", "footer", "buttons"],
    hidden: ["header", "carousel", "offer", "otp", "callPermission"],
  },
  {
    id: "text_header",
    ar: "بعنوان نصّي",
    en: "Text header",
    owns: ["headerText", "body", "footer", "buttons"],
    hidden: ["headerMedia", "headerLocation", "carousel", "offer", "otp", "callPermission"],
  },
  {
    id: "media_header",
    ar: "بعنوان صورة أو فيديو",
    en: "Media header",
    owns: ["headerMedia", "body", "footer", "buttons"],
    hidden: ["headerText", "headerLocation", "carousel", "offer", "otp", "callPermission"],
  },
  {
    id: "location_header",
    ar: "بعنوان موقع",
    en: "Location header",
    owns: ["headerLocation", "body", "footer", "buttons"],
    hidden: ["headerText", "headerMedia", "carousel", "offer", "otp", "callPermission"],
  },
  {
    id: "carousel",
    ar: "ألبوم كروت",
    en: "Card carousel",
    owns: ["body", "carousel"],
    hidden: ["header", "footer", "buttons", "offer", "otp", "callPermission"],
  },
  {
    id: "offer",
    ar: "عرض محدود الوقت",
    en: "Limited-time offer",
    owns: ["body", "offer"],
    hidden: ["header", "footer", "buttons", "carousel", "otp", "callPermission"],
  },
  {
    id: "otp",
    ar: "رمز تحقق (OTP)",
    en: "Verification code (OTP)",
    owns: ["otp"],
    hidden: ["header", "body", "footer", "buttons", "carousel", "offer", "callPermission"],
  },
  {
    id: "call_permission",
    ar: "طلب إذن مكالمة",
    en: "Call permission request",
    owns: ["body", "footer", "callPermission"],
    hidden: ["header", "buttons", "carousel", "offer", "otp"],
  },
]);

export const shapeById = (id) => SHAPES.find((s) => s.id === id) || SHAPES[0];

const VAR = /\{\{\s*(\d+)\s*\}\}/g;

/** The variable numbers in a text, in order, without repeats. */
export function variablesIn(text) {
  const seen = [];
  for (const m of String(text ?? "").matchAll(VAR)) {
    const n = Number(m[1]);
    if (!seen.includes(n)) seen.push(n);
  }
  return seen;
}

const positionalProblem = (text, lang) => {
  const found = variablesIn(text);
  if (!found.length) return null;
  const expected = Array.from({ length: Math.max(...found) }, (_, i) => i + 1);
  const unique = [...new Set(found)].sort((a, b) => a - b);
  if (unique.length !== expected.length || unique.some((n, i) => n !== expected[i])) {
    return message("gaps", lang);
  }
  return null;
};

/** An empty draft: the plain shape, Arabic, no fields filled. */
export function newDraft() {
  return {
    name: "",
    language: "ar",
    category: "UTILITY",
    shape: "plain",
    headerText: "",
    headerExample: "",
    headerMedia: { format: "IMAGE", handle: "" },
    body: "",
    bodyExamples: [],
    footer: "",
    offer: { text: "", hasExpiration: true },
    otp: { otpType: "COPY_CODE", addSecurityRecommendation: true, codeExpirationMinutes: "" },
    carousel: [],
    buttons: [],
    callPermission: false,
  };
}

export function newCard() {
  return { headerMedia: { format: "IMAGE", handle: "" }, body: "", bodyExamples: [], buttons: [] };
}

export function newButton(type = "QUICK_REPLY") {
  const base = { type, text: "" };
  if (type === "URL") return { ...base, url: "", example: "" };
  if (type === "PHONE_NUMBER") return { ...base, phone_number: "" };
  if (type === "COPY_CODE") return { type, text: "", example: "" };
  if (type === "FLOW") {
    return {
      ...base,
      flow_id: "",
      flow_name: "",
      flow_json: "",
      flow_action: "navigate",
      navigate_screen: "",
    };
  }
  return base;
}

/**
 * Switch shape without carrying a part the new shape refuses.
 * A half-cleared draft is how a template gets rejected for a component nobody chose.
 */
export function applyShape(draft, shapeId) {
  const shape = shapeById(shapeId);
  const next = { ...draft, shape: shape.id };
  const hidden = new Set(shape.hidden);
  if (hidden.has("header")) {
    next.headerText = "";
    next.headerExample = "";
  }
  if (hidden.has("headerText")) next.headerText = "";
  if (hidden.has("headerMedia")) next.headerMedia = { format: "IMAGE", handle: "" };
  if (hidden.has("headerLocation")) next.headerLocation = false;
  if (hidden.has("body")) {
    next.body = "";
    next.bodyExamples = [];
  }
  if (hidden.has("footer")) next.footer = "";
  if (hidden.has("buttons")) next.buttons = [];
  if (hidden.has("carousel")) next.carousel = [];
  if (hidden.has("offer")) next.offer = { text: "", hasExpiration: true };
  if (hidden.has("otp")) {
    next.otp = { otpType: "COPY_CODE", addSecurityRecommendation: true, codeExpirationMinutes: "" };
  }
  // Each shape has its own category, and picking the shape picks the one Meta requires: a
  // carousel or an offer only exists in MARKETING, an OTP body only in AUTHENTICATION. Leaving
  // the old category behind is how a draft is refused after the owner already chose the shape.
  next.callPermission = shape.id === "call_permission";
  if (shape.id === "otp") next.category = "AUTHENTICATION";
  else if (shape.id === "carousel" || shape.id === "offer") next.category = "MARKETING";
  else if (next.category === "AUTHENTICATION") next.category = "UTILITY";
  return next;
}

/** Which fields the screen must render for this draft's shape. */
export function visibleFields(draft) {
  return shapeById(draft?.shape).owns;
}

function checkButtons(buttons, category, lang, errors, prefix = "buttons") {
  if (buttons.length > LIMITS.buttons) errors[prefix] = message("buttonsMax", lang);
  const counts = { QUICK_REPLY: 0, URL: 0, PHONE_NUMBER: 0, COPY_CODE: 0, VOICE_CALL: 0, CATALOG: 0, FLOW: 0 };
  buttons.forEach((button, index) => {
    const key = `${prefix}.${index}`;
    const type = String(button?.type || "").toUpperCase();
    if (!BUTTON_TYPES.includes(type)) {
      errors[key] = message("buttonText", lang);
      return;
    }
    counts[type] += 1;
    const text = String(button.text ?? "").trim();
    if (type !== "COPY_CODE") {
      if (!text || text.length > LIMITS.buttonText) errors[`${key}.text`] = message("buttonText", lang);
    }
    if (type === "URL") {
      const url = String(button.url ?? "").trim();
      if (!url.startsWith("https://")) errors[`${key}.url`] = message("urlHttps", lang);
      else if (variablesIn(url).length) {
        const ok = url.endsWith("{{1}}") && variablesIn(url).length === 1;
        if (!ok) errors[`${key}.url`] = message("urlVar", lang);
        else if (!String(button.example ?? "").trim()) errors[`${key}.example`] = message("urlExample", lang);
      }
    }
    if (type === "PHONE_NUMBER") {
      const phone = String(button.phone_number ?? "").trim();
      if (!/^\+?[0-9]{7,15}$/.test(phone)) errors[`${key}.phone_number`] = message("phoneDigits", lang);
    }
    if (type === "COPY_CODE") {
      const example = String(button.example ?? "").trim();
      if (!example || example.length > LIMITS.copyCodeExample) {
        errors[`${key}.example`] = message("copyExample", lang);
      }
    }
    if (type === "CATALOG" && category && category !== "MARKETING") {
      errors[key] = message("catalogCategory", lang);
    }
    if (type === "FLOW") {
      const given = FLOW_REFERENCES.filter((k) => {
        const v = button[k];
        return v !== undefined && v !== null && String(v).trim() !== "";
      });
      if (given.length !== 1) errors[`${key}.flow`] = message("flowRef", lang);
      else if (given[0] === "flow_json") {
        try {
          const parsed = JSON.parse(String(button.flow_json));
          if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error("shape");
        } catch {
          errors[`${key}.flow`] = message("flowJson", lang);
        }
      }
      const action = String(button.flow_action || "navigate").toLowerCase();
      if (!FLOW_ACTIONS.includes(action)) errors[`${key}.flow`] = message("flowRef", lang);
      if (action === "data_exchange" && String(button.navigate_screen || "").trim()) {
        errors[`${key}.screen`] = message("flowScreen", lang);
      }
    }
  });
  if (counts.QUICK_REPLY > LIMITS.quickReplies) errors[prefix] = message("quickRepliesMax", lang);
  if (counts.URL > LIMITS.urlButtons) errors[prefix] = message("urlMax", lang);
  if (counts.PHONE_NUMBER > LIMITS.phoneButtons) errors[prefix] = message("phoneMax", lang);
  if (counts.COPY_CODE > LIMITS.copyCodeButtons) errors[prefix] = message("copyMax", lang);
  if (counts.VOICE_CALL > LIMITS.voiceCallButtons) errors[prefix] = message("voiceMax", lang);
  if (counts.CATALOG > LIMITS.catalogButtons) errors[prefix] = message("catalogMax", lang);
}

/**
 * Check the draft and turn it into the payload `POST /message-templates` takes.
 * @returns {{ ok: true, payload: object } | { ok: false, errors: Record<string,string> }}
 * `errors` is keyed by the field the screen shows: "name", "body", "header.text",
 * "carousel.card.1.headerMedia", "buttons.0.url" ...
 */
export function buildTemplatePayload(draft, lang = "ar") {
  const errors = {};
  const shape = shapeById(draft?.shape);
  const owns = new Set(shape.owns);
  const category = String(draft?.category || "").toUpperCase();

  const name = String(draft?.name ?? "").trim();
  if (!name) errors.name = message("nameRequired", lang);
  else if (name.length > LIMITS.name) errors.name = message("nameTooLong", lang);
  else if (!/^[a-z0-9_]+$/.test(name)) errors.name = message("nameFormat", lang);

  const body = owns.has("body") ? String(draft?.body ?? "") : "";
  const headerText = owns.has("headerText") ? String(draft?.headerText ?? "") : "";
  const headerMedia = owns.has("headerMedia") ? draft.headerMedia : null;
  const headerLocation = owns.has("headerLocation") ? Boolean(draft.headerLocation) : false;
  const footer = owns.has("footer") ? String(draft?.footer ?? "").trim() : "";
  const buttons = owns.has("buttons") ? draft.buttons || [] : [];
  const carousel = owns.has("carousel") ? draft.carousel || [] : [];
  const isOffer = owns.has("offer");
  const isOtp = owns.has("otp");
  const callPermission = owns.has("callPermission") && Boolean(draft.callPermission);

  // The body
  if (!isOtp) {
    if (!body.trim()) errors.body = message("bodyRequired", lang);
    else if (body.length > LIMITS.body) errors.body = message("bodyTooLong", lang);
    else {
      const gap = positionalProblem(body, lang);
      if (gap) errors.body = gap;
      else {
        const stripped = body.trim();
        if (/^\{\{\s*\d+\s*\}\}/.test(stripped) || /\{\{\s*\d+\s*\}\}$/.test(stripped)) {
          errors.body = message("bodyEdge", lang);
        } else {
          const needed = variablesIn(body).length;
          const given = (draft.bodyExamples || []).filter((v) => String(v ?? "").trim()).length;
          if (given < needed) errors["body.examples"] = message("examples", lang);
        }
      }
    }
  }

  // The header: at most one of text, media, location
  const headers = [Boolean(headerText.trim()), Boolean(headerMedia?.handle), Boolean(headerLocation)].filter(Boolean).length;
  if (headers > 1) errors.header = message("oneHeader", lang);
  if (headerText.trim()) {
    if (headerText.length > LIMITS.header) errors["header.text"] = message("headerTooLong", lang);
    else {
      const gap = positionalProblem(headerText, lang);
      if (gap) errors["header.text"] = gap;
      else if (variablesIn(headerText).length > 1) errors["header.text"] = message("headerOneVar", lang);
      else if (variablesIn(headerText).length === 1 && !String(draft.headerExample ?? "").trim()) {
        errors["header.example"] = message("headerExample", lang);
      }
    }
  }
  if (owns.has("headerMedia") && !String(headerMedia?.handle ?? "").trim()) {
    // The shape was chosen, so Meta needs the uploaded asset: a media header with no handle
    // would silently travel as no header at all.
    errors["header.media"] = message("mediaHandle", lang);
  }
  if (headerLocation && category === "AUTHENTICATION") {
    errors.header = message("locationCategory", lang);
  }

  // The footer
  if (footer) {
    if (footer.length > LIMITS.footer) errors.footer = message("footerTooLong", lang);
    else if (variablesIn(footer).length) errors.footer = message("footerNoVars", lang);
  }

  const payload = {
    name,
    language: String(draft?.language || "ar"),
    provider: "whatsapp",
    category: category || null,
    body_text: isOtp ? "" : body,
    header_text: headerText.trim() || null,
    footer: footer || null,
    body_examples: (draft?.bodyExamples || []).map((v) => String(v ?? "")).filter((v) => v.trim()),
    header_examples: String(draft?.headerExample ?? "").trim() ? [String(draft.headerExample).trim()] : [],
    header_media: null,
    header_location: headerLocation,
    carousel: [],
    limited_time_offer: null,
    authentication: null,
    call_permission_request: false,
    buttons: [],
  };

  if (headerMedia?.handle) {
    payload.header_media = { format: String(headerMedia.format || "IMAGE").toUpperCase(), handle: String(headerMedia.handle).trim() };
  }

  if (category === "AUTHENTICATION" && !isOtp) errors.category = message("authShape", lang);

  if (isOtp) {
    if (category !== "AUTHENTICATION") errors.category = message("otpCategory", lang);
    if (footer) errors.footer = message("otpNoFooter", lang);
    if (buttons.length) errors.buttons = message("otpNoButtons", lang);
    const minutes = String(draft?.otp?.codeExpirationMinutes ?? "").trim();
    const auth = {
      otp_type: String(draft?.otp?.otpType || "COPY_CODE").toUpperCase(),
      add_security_recommendation: draft?.otp?.addSecurityRecommendation !== false,
    };
    if (minutes) {
      const n = Number(minutes);
      if (!Number.isInteger(n) || n < LIMITS.otpMinutesMin || n > LIMITS.otpMinutesMax) {
        errors["otp.minutes"] = message("otpMinutes", lang);
      } else {
        auth.code_expiration_minutes = n;
      }
    }
    payload.authentication = auth;
  }

  if (isOffer) {
    if (category !== "MARKETING") errors.category = message("offerCategory", lang);
    if (footer) errors.footer = message("offerNoFooter", lang);
    if (!String(draft?.offer?.text ?? "").trim()) errors["offer.text"] = message("offerText", lang);
    payload.limited_time_offer = {
      text: String(draft?.offer?.text ?? "").trim(),
      has_expiration: draft?.offer?.hasExpiration !== false,
    };
  }

  if (carousel.length || owns.has("carousel")) {
    if (category !== "MARKETING") errors.category = message("carouselCategory", lang);
    if (footer) errors.footer = message("carouselNoFooter", lang);
    if (carousel.length < LIMITS.carouselMin || carousel.length > LIMITS.carouselMax) {
      errors.carousel = message("carouselCount", lang);
    }
    const withBody = carousel.filter((c) => String(c?.body ?? "").trim()).length;
    if (withBody && withBody !== carousel.length) errors.carousel = message("carouselBodyAll", lang);
    payload.carousel = carousel.map((card, index) => {
      const key = `carousel.card.${index}`;
      const media = card?.headerMedia || {};
      if (!String(media.handle ?? "").trim()) errors[`${key}.headerMedia`] = message("mediaHandle", lang);
      const cardBody = String(card?.body ?? "").trim();
      const out = {
        header_media: {
          format: String(media.format || "IMAGE").toUpperCase(),
          handle: String(media.handle ?? "").trim(),
        },
      };
      if (cardBody) {
        out.body = cardBody;
        if (cardBody.length > LIMITS.body) errors[`${key}.body`] = message("bodyTooLong", lang);
        const gap = positionalProblem(cardBody, lang);
        if (gap) errors[`${key}.body`] = gap;
        else if (variablesIn(cardBody).length) {
          const given = (card.bodyExamples || []).filter((v) => String(v ?? "").trim()).length;
          if (given < variablesIn(cardBody).length) errors[`${key}.examples`] = message("examples", lang);
          else out.body_examples = card.bodyExamples.map((v) => String(v ?? "").trim());
        }
      }
      if ((card?.buttons || []).length) {
        if (card.buttons.length > LIMITS.carouselButtons) {
          errors[`${key}.buttons`] = message("carouselCardButtons", lang);
        }
        checkButtons(card.buttons, category, lang, errors, `${key}.buttons`);
        out.buttons = card.buttons.map((b) => ({ ...b, type: String(b.type || "").toUpperCase() }));
      }
      return out;
    });
  }

  if (callPermission) {
    if (category !== "MARKETING" && category !== "UTILITY") errors.category = message("callCategory", lang);
    if (!body.trim()) errors.body = message("callBody", lang);
    if (isOtp || carousel.length || isOffer || buttons.length) errors.shape = message("callNoOthers", lang);
    payload.call_permission_request = true;
  }

  if (buttons.length) {
    checkButtons(buttons, category, lang, errors);
    payload.buttons = buttons.map((b) => ({ ...b, type: String(b.type || "").toUpperCase() }));
  }

  if (Object.keys(errors).length) return { ok: false, errors };
  return { ok: true, payload };
}

const componentOf = (components, type) =>
  (components || []).find((c) => String(c?.type || "").toUpperCase() === type);

const buttonFromComponent = (button) => {
  const type = String(button?.type || "QUICK_REPLY").toUpperCase();
  const draft = { ...newButton(type), text: String(button?.text ?? "") };
  if (type === "URL") {
    draft.url = String(button?.url ?? "");
    // Meta stores the example as a one-item list; the draft holds the value itself.
    draft.example = String(Array.isArray(button?.example) ? button.example[0] ?? "" : button?.example ?? "");
  }
  if (type === "PHONE_NUMBER") draft.phone_number = String(button?.phone_number ?? "");
  if (type === "COPY_CODE") draft.example = String(button?.example ?? "");
  if (type === "FLOW") {
    draft.flow_id = String(button?.flow_id ?? "");
    draft.flow_name = String(button?.flow_name ?? "");
    draft.flow_json = String(button?.flow_json ?? "");
    draft.flow_action = String(button?.flow_action || "navigate").toLowerCase();
    draft.navigate_screen = String(button?.navigate_screen ?? "");
  }
  return draft;
};

const buttonsFromComponent = (components) =>
  (componentOf(components, "BUTTONS")?.buttons || [])
    .filter((b) => String(b?.type || "").toUpperCase() !== "OTP")
    .map(buttonFromComponent);

const mediaFromHeader = (header) => ({
  format: String(header?.format || "IMAGE").toUpperCase(),
  handle: String(header?.example?.header_handle?.[0] ?? ""),
});

/**
 * The draft an existing template was built from, read back out of the
 * components the server stored (`GET /message-templates` carries them).
 * Editing a draft/rejected template starts here; without it the screen
 * would have to guess the header, buttons and examples back from the body
 * alone and silently drop them on save. A template with no components
 * (created before categories, or for another channel) reads as plain.
 */
export function draftFromTemplate(template) {
  const components = Array.isArray(template?.components) ? template.components : [];
  const draft = {
    ...newDraft(),
    name: String(template?.name ?? ""),
    language: String(template?.language || "ar"),
    category: String(template?.category || "UTILITY").toUpperCase(),
    body: String(template?.body_text ?? ""),
  };

  const header = componentOf(components, "HEADER");
  const body = componentOf(components, "BODY");
  const footer = componentOf(components, "FOOTER");
  const carousel = componentOf(components, "CAROUSEL");
  const offer = componentOf(components, "LIMITED_TIME_OFFER");
  const callPermission = (components || []).some(
    (c) => String(c?.type || "").toLowerCase() === "call_permission_request",
  );
  const otpButton = (componentOf(components, "BUTTONS")?.buttons || []).find(
    (b) => String(b?.type || "").toUpperCase() === "OTP",
  );

  if (body?.text) draft.body = String(body.text);
  draft.bodyExamples = [...(body?.example?.body_text?.[0] || [])].map(String);
  if (footer?.text) draft.footer = String(footer.text);

  if (otpButton) {
    draft.shape = "otp";
    draft.body = "";
    draft.bodyExamples = [];
    draft.footer = "";
    draft.otp = {
      otpType: String(otpButton?.otp_type || "COPY_CODE").toUpperCase(),
      addSecurityRecommendation: body?.add_security_recommendation !== false,
      codeExpirationMinutes: footer?.code_expiration_minutes
        ? String(footer.code_expiration_minutes)
        : "",
    };
    return draft;
  }
  if (carousel) {
    draft.shape = "carousel";
    draft.carousel = (carousel.cards || []).map((card) => {
      const parts = card?.components || [];
      const cardBody = componentOf(parts, "BODY");
      return {
        headerMedia: mediaFromHeader(componentOf(parts, "HEADER")),
        body: String(cardBody?.text ?? ""),
        bodyExamples: [...(cardBody?.example?.body_text?.[0] || [])].map(String),
        buttons: buttonsFromComponent(parts),
      };
    });
    return draft;
  }
  if (offer) {
    draft.shape = "offer";
    draft.footer = "";
    draft.offer = {
      text: String(offer.limited_time_offer?.text ?? ""),
      hasExpiration: offer.limited_time_offer?.has_expiration !== false,
    };
    return draft;
  }
  if (callPermission) {
    draft.shape = "call_permission";
    draft.callPermission = true;
    return draft;
  }
  if (header) {
    const format = String(header.format || "TEXT").toUpperCase();
    if (format === "TEXT") {
      draft.shape = "text_header";
      draft.headerText = String(header.text ?? "");
      draft.headerExample = String(header.example?.header_text?.[0] ?? "");
    } else if (format === "LOCATION") {
      draft.shape = "location_header";
      draft.headerLocation = true;
    } else {
      draft.shape = "media_header";
      draft.headerMedia = mediaFromHeader(header);
    }
  }
  draft.buttons = buttonsFromComponent(components);
  return draft;
}
