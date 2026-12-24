// The form behind "send buttons / a list / a link / a product / the catalog /
// a location request / a Flow". Pure logic, so every rule can be tested
// without a screen.
//
// The limits are Meta's, copied from the server (backend/.../whatsapp_interactive.py) so that a
// field turns red while the agent types instead of after the server refuses. The server stays the
// judge: it checks the same things again and is the only one that decides.
//
// The three kinds do NOT share every limit (a list body takes 4096, buttons 1024; a list header is
// text only), which is why each is stated on its own.

export const KINDS = ["buttons", "list", "cta_url", "product", "product_list", "catalog_message", "location", "flow"];

export const LIMITS = {
  footer: 60,
  headerText: 60,
  buttonsBody: 1024,
  buttons: 3,
  buttonTitle: 20,
  buttonId: 256,
  listBody: 4096,
  listButton: 20,
  sections: 10,
  rows: 10, // across ALL sections together
  sectionTitle: 24,
  rowTitle: 24,
  rowDescription: 72,
  rowId: 200,
  ctaBody: 1024,
  ctaLabel: 20,
  url: 2000,
  productBody: 1024,
  retailerId: 256,
  catalogId: 256,
  productSections: 10,
  productSectionTitle: 24,
  productItems: 30,
  locationBody: 1024,
  flowBody: 1024,
  flowCta: 30,
  flowId: 256,
};

const text = (v) => (typeof v === "string" ? v.trim() : "");
// Meta counts characters, not bytes or UTF-16 units: an emoji is one.
const len = (s) => [...s].length;

/** A short, collision-free id for a choice the agent did not name (the customer never sees it). */
export function nextId(prefix, taken) {
  const used = new Set(taken);
  let n = 1;
  while (used.has(`${prefix}_${n}`)) n += 1;
  return `${prefix}_${n}`;
}

export function emptyForm(kind = "buttons") {
  return {
    kind,
    header: "",
    body: "",
    footer: "",
    buttons: [{ title: "" }],
    listButton: "",
    sections: [{ title: "", rows: [{ title: "", description: "" }] }],
    label: "",
    url: "",
    productRetailerId: "",
    catalogId: "",
    productSections: [{ title: "", items: [""] }],
    thumbnailRetailerId: "",
    flowId: "",
    flowName: "",
    flowCta: "",
    flowMode: "published",
  };
}

/** Switching kind keeps what the kinds share (header, body, footer) and starts the rest clean. */
export function switchKind(form, kind) {
  if (form.kind === kind) return form;
  return { ...emptyForm(kind), header: form.header, body: form.body, footer: form.footer };
}

export function bodyLimit(kind) {
  if (kind === "list") return LIMITS.listBody;
  if (kind === "cta_url") return LIMITS.ctaBody;
  if (kind === "product" || kind === "product_list" || kind === "catalog_message") return LIMITS.productBody;
  if (kind === "location") return LIMITS.locationBody;
  if (kind === "flow") return LIMITS.flowBody;
  return LIMITS.buttonsBody;
}

export function productItemCount(form) {
  return (form.productSections || []).reduce((n, s) => n + s.items.length, 0);
}
export function canAddProductSection(form) {
  return form.productSections.length < LIMITS.productSections && productItemCount(form) < LIMITS.productItems;
}
export function canAddProductItem(form) {
  return productItemCount(form) < LIMITS.productItems;
}

export function rowCount(form) {
  return form.sections.reduce((n, s) => n + s.rows.length, 0);
}

export function canAddButton(form) {
  return form.buttons.length < LIMITS.buttons;
}
export function canAddSection(form) {
  return form.sections.length < LIMITS.sections && rowCount(form) < LIMITS.rows;
}
export function canAddRow(form) {
  return rowCount(form) < LIMITS.rows;
}

function httpUrl(value) {
  try {
    const u = new URL(value);
    return (u.protocol === "https:" || u.protocol === "http:") && Boolean(u.host);
  } catch {
    return false;
  }
}

/**
 * Check the form. Returns `{ ok: true, spec }` (the exact shape the server takes) or
 * `{ ok: false, errors }` where `errors` maps a field path to its message key, e.g.
 * `buttons.1.title` or `sections.0.rows.2.title`. `t` turns a key and its numbers into words.
 */
export function buildInteractive(form, t = (key) => key) {
  const errors = {};
  const need = (path, value, max) => {
    const s = text(value);
    if (!s) errors[path] = t("required");
    else if (len(s) > max) errors[path] = t("tooLong", { max });
    return s;
  };
  const optional = (path, value, max) => {
    const s = text(value);
    if (s && len(s) > max) errors[path] = t("tooLong", { max });
    return s;
  };

  const kind = form.kind;
  if (!KINDS.includes(kind)) return { ok: false, errors: { kind: t("required") } };

  const spec = { kind };
  spec.body = need("body", form.body, bodyLimit(kind));
  if (kind !== "location") {
    const header = optional("header", form.header, LIMITS.headerText);
    if (header) spec.header = { type: "text", text: header };
    const footer = optional("footer", form.footer, LIMITS.footer);
    if (footer) spec.footer = footer;
  }

  if (kind === "buttons") {
    const seen = new Set();
    spec.buttons = form.buttons.map((b, i) => {
      const title = need(`buttons.${i}.title`, b.title, LIMITS.buttonTitle);
      const key = title.toLowerCase();
      if (title && seen.has(key)) errors[`buttons.${i}.title`] = t("duplicate");
      seen.add(key);
      return { id: b.id || `btn_${i + 1}`, title };
    });
    if (spec.buttons.length < 1) errors.buttons = t("atLeastOne");
    if (spec.buttons.length > LIMITS.buttons) errors.buttons = t("tooMany", { max: LIMITS.buttons });
  } else if (kind === "list") {
    spec.button = need("listButton", form.listButton, LIMITS.listButton);
    let total = 0;
    spec.sections = form.sections.map((s, si) => {
      const title = need(`sections.${si}.title`, s.title, LIMITS.sectionTitle);
      if (s.rows.length < 1) errors[`sections.${si}.rows`] = t("atLeastOne");
      const rows = s.rows.map((r, ri) => {
        total += 1;
        const row = { id: r.id || `row_${si + 1}_${ri + 1}`, title: need(`sections.${si}.rows.${ri}.title`, r.title, LIMITS.rowTitle) };
        const description = optional(`sections.${si}.rows.${ri}.description`, r.description, LIMITS.rowDescription);
        if (description) row.description = description;
        return row;
      });
      return { title, rows };
    });
    if (spec.sections.length < 1) errors.sections = t("atLeastOne");
    if (spec.sections.length > LIMITS.sections) errors.sections = t("tooMany", { max: LIMITS.sections });
    if (total > LIMITS.rows) errors.rows = t("tooManyRows", { max: LIMITS.rows });
  } else if (kind === "cta_url") {
    spec.label = need("label", form.label, LIMITS.ctaLabel);
    const url = need("url", form.url, LIMITS.url);
    if (url && !httpUrl(url)) errors.url = t("badUrl");
    spec.url = url;
  } else if (kind === "product") {
    spec.product_retailer_id = need("productRetailerId", form.productRetailerId, LIMITS.retailerId);
  } else if (kind === "product_list") {
    spec.catalog_id = need("catalogId", form.catalogId, LIMITS.catalogId);
    let total = 0;
    spec.sections = form.productSections.map((section, si) => {
      const title = optional(`productSections.${si}.title`, section.title, LIMITS.productSectionTitle);
      if (section.items.length < 1) errors[`productSections.${si}.items`] = t("atLeastOne");
      const items = section.items.map((item, ii) => {
        total += 1;
        return { product_retailer_id: need(`productSections.${si}.items.${ii}`, item, LIMITS.retailerId) };
      });
      return title ? { title, product_items: items } : { product_items: items };
    });
    if (spec.sections.length < 1) errors.productSections = t("atLeastOne");
    if (spec.sections.length > LIMITS.productSections) errors.productSections = t("tooMany", { max: LIMITS.productSections });
    if (total > LIMITS.productItems) errors.productItems = t("tooManyRows", { max: LIMITS.productItems });
  } else if (kind === "catalog_message") {
    const thumbnail = optional("thumbnailRetailerId", form.thumbnailRetailerId, LIMITS.retailerId);
    if (thumbnail) spec.thumbnail_product_retailer_id = thumbnail;
  } else if (kind === "flow") {
    spec.cta = need("flowCta", form.flowCta, LIMITS.flowCta);
    const flowId = optional("flowId", form.flowId, LIMITS.flowId);
    const flowName = optional("flowName", form.flowName, LIMITS.flowId);
    if (!flowId && !flowName) errors.flowId = t("required");
    if (flowId && flowName) errors.flowName = t("duplicate");
    if (flowId) spec.flow_id = flowId;
    if (flowName) spec.flow_name = flowName;
    if (form.flowMode === "draft") spec.mode = "draft";
  }

  return Object.keys(errors).length ? { ok: false, errors } : { ok: true, spec };
}

/** The same one-line-per-choice text the server keeps as the message's body. */
export function previewLines(spec) {
  const lines = [spec.body];
  if (spec.kind === "buttons") lines.push(...spec.buttons.map((b) => `[ ${b.title} ]`));
  else if (spec.kind === "list") {
    lines.push(`[ ${spec.button} ]`);
    for (const s of spec.sections) lines.push(...s.rows.map((r) => `- ${r.title}`));
  } else if (spec.kind === "cta_url") lines.push(`[ ${spec.label} ] ${spec.url}`);
  else if (spec.kind === "product") lines.push(`[ ${spec.product_retailer_id} ]`);
  else if (spec.kind === "product_list") {
    for (const s of spec.sections) {
      const ids = s.product_items.map((i) => i.product_retailer_id).join(", ");
      lines.push(`- ${s.title || ids}: ${ids}`);
    }
  } else if (spec.kind === "catalog_message") lines.push("[ الكتالوج ]");
  else if (spec.kind === "flow") lines.push(`[ ${spec.cta} ]`);
  else if (spec.kind === "location") lines.push("[ مشاركة الموقع ]");
  return lines.join("\n");
}

/**
 * The drawn shape (what the server returns for a sent message) from the spec we send, so the
 * message shows at once instead of after the next reload. It mirrors the server's builder and a
 * test compares the two on real server output.
 */
export function toDisplay(spec) {
  const out = { body: { text: spec.body } };
  if (spec.header) out.header = { type: "text", text: spec.header.text };
  if (spec.footer) out.footer = { text: spec.footer };
  if (spec.kind === "buttons") {
    return { type: "button", ...out, action: { buttons: spec.buttons.map((b) => ({ type: "reply", reply: { id: b.id, title: b.title } })) } };
  }
  if (spec.kind === "list") {
    return {
      type: "list", ...out,
      action: { button: spec.button, sections: spec.sections.map((s) => ({ title: s.title, rows: s.rows.map((r) => ({ id: r.id, title: r.title, ...(r.description ? { description: r.description } : {}) })) })) },
    };
  }
  if (spec.kind === "cta_url") {
    return { type: "cta_url", ...out, action: { name: "cta_url", parameters: { display_text: spec.label, url: spec.url } } };
  }
  if (spec.kind === "product") {
    return { type: "product", ...out, action: { name: "open_product", parameters: { product_retailer_id: spec.product_retailer_id } } };
  }
  if (spec.kind === "product_list") {
    return { type: "product_list", ...out, action: { catalog_id: spec.catalog_id, sections: spec.sections } };
  }
  if (spec.kind === "catalog_message") {
    const action = { name: "catalog_message" };
    if (spec.thumbnail_product_retailer_id) action.parameters = { thumbnail_product_retailer_id: spec.thumbnail_product_retailer_id };
    return { type: "catalog_message", ...out, action };
  }
  if (spec.kind === "location") {
    return { type: "location_request_message", body: out.body, action: { name: "send_location" } };
  }
  const parameters = { flow_message_version: "3", flow_cta: spec.cta };
  if (spec.flow_id) parameters.flow_id = spec.flow_id;
  if (spec.flow_name) parameters.flow_name = spec.flow_name;
  if (spec.mode) parameters.mode = spec.mode;
  return { type: "flow", ...out, action: { name: "flow", parameters } };
}

/**
 * A drawable shape from a form that may still be half filled, for the live preview. Empty choices
 * are left out and blank texts stay blank; nothing here decides whether the form can be sent
 * (buildInteractive does), it only lets the agent watch the message take shape.
 */
export function draftDisplay(form) {
  const keep = (list) => list.filter((x) => text(x.title));
  const spec = { kind: form.kind, body: text(form.body) };
  const header = text(form.header);
  if (header) spec.header = { type: "text", text: header };
  const footer = text(form.footer);
  if (footer) spec.footer = footer;
  if (form.kind === "buttons") {
    spec.buttons = keep(form.buttons).map((b, i) => ({ id: b.id || `btn_${i + 1}`, title: text(b.title) }));
  } else if (form.kind === "list") {
    spec.button = text(form.listButton);
    spec.sections = form.sections
      .map((s, si) => ({ title: text(s.title), rows: keep(s.rows).map((r, ri) => ({ id: r.id || `row_${si + 1}_${ri + 1}`, title: text(r.title), description: text(r.description) })) }))
      .filter((s) => s.rows.length > 0);
  } else if (form.kind === "cta_url") {
    spec.label = text(form.label);
    spec.url = text(form.url);
  } else if (form.kind === "product") {
    spec.product_retailer_id = text(form.productRetailerId);
  } else if (form.kind === "product_list") {
    spec.catalog_id = text(form.catalogId);
    spec.sections = (form.productSections || [])
      .map((section) => ({
        ...(text(section.title) ? { title: text(section.title) } : {}),
        product_items: section.items.filter((i) => text(i)).map((i) => ({ product_retailer_id: text(i) })),
      }))
      .filter((section) => section.product_items.length > 0);
  } else if (form.kind === "catalog_message") {
    if (text(form.thumbnailRetailerId)) spec.thumbnail_product_retailer_id = text(form.thumbnailRetailerId);
  } else if (form.kind === "flow") {
    spec.cta = text(form.flowCta);
    if (text(form.flowId)) spec.flow_id = text(form.flowId);
    else if (text(form.flowName)) spec.flow_name = text(form.flowName);
    if (form.flowMode === "draft") spec.mode = "draft";
  }
  return toDisplay(spec);
}
