/**
 * Catalog WRITE client: products, variants, barcodes, price, opening stock, status.
 * (Reads already live in posApi.products / posApi.stockBalancesPage.)
 *
 * Backend facts this file is built on (probed against the real API, not guessed):
 *  - POST /products makes a DRAFT with NO variants. A draft is invisible to the POS (it only
 *    sells status === "active"), so createProduct() ends by activating it.
 *  - Every colour/size is its own variant: POST /products/{id}/variants { price, sku, option_values }.
 *  - SKU, barcode and slug are unique. A duplicate answers 409 with a readable message.
 *  - Stock enters by a ledger movement (direction "in"), never by editing a number.
 *  - Archiving does NOT remove the product from GET /products: callers must filter by status.
 *
 * MONEY goes through toWire(); a bad value throws BEFORE any request is made.
 */
import { api } from "@/lib/api";
import { toWire } from "./money";
import { materialText } from "@/cashier/lib/material";

const seg = (v) => encodeURIComponent(String(v));
// The kinds of stored code a till can scan (the same four the backend resolves a scan against).
const SCANNABLE_CODE_TYPES = ["ean", "gtin", "upc", "barcode"];
const text = (v) => String(v ?? "").trim();
const post = (path, body, opts = {}) => api(path, { method: "POST", body, ...opts });
const patch = (path, body, opts = {}) => api(path, { method: "PATCH", body, ...opts });
const put = (path, body, opts = {}) => api(path, { method: "PUT", body, ...opts });

/** URL-safe, unique slug. Arabic titles have no ASCII letters, so we fall back to a token. */
export function makeSlug(title, token = Date.now().toString(36)) {
  const ascii = String(title ?? "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40);
  return `${ascii || "item"}-${token}`.slice(0, 255);
}

/**
 * Next free SKU base, "SKU-0001" style, from the SKUs that already exist.
 * (The editor used Math.random, which collides: the backend answers 409 on a duplicate SKU.)
 * Pass the product's colour/size index to get "SKU-0007-0102".
 */
export function nextSkuBase(existingSkus = []) {
  const used = existingSkus
    .map((s) => /^SKU-(\d+)/.exec(String(s ?? "").toUpperCase()))
    .filter(Boolean)
    .map((m) => Number(m[1]));
  const next = (used.length ? Math.max(...used) : 0) + 1;
  return `SKU-${String(next).padStart(4, "0")}`;
}

/**
 * Which SKU base the form should use.
 * Editing keeps the product's own base. Adding takes the server's answer, and only falls back to
 * counting the catalog in the browser when the deploy has no /products/next-sku yet (serverBase null).
 */
export function resolveSkuBase({ product, serverBase, existingSkus = [] } = {}) {
  if (product?.sku) {
    const own = String(product.sku);
    // "SKU-0003-0101" loses its variant suffix; a bare base "SKU-0003" must keep its digits, or the
    // rows would be numbered "SKU-0101" and collide with the next product.
    const trimmed = own.replace(/-\d{2,4}$/, "");
    return /^[A-Za-z]+-\d+$/.test(trimmed) ? trimmed : own;
  }
  return serverBase || nextSkuBase(existingSkus);
}

/** The server's duplicate answers are English identifiers: say it in the shop's own words. */
function readable(e) {
  const m = String(e?.message ?? e ?? "");
  if (/already registered|already exists|duplicate/i.test(m)) {
    const code = /barcode:\s*(\d+)/i.exec(m)?.[1];
    if (code) return `الباركود ${code} مستخدم بالفعل لصنف آخر. امسحه من الخانة أو اضغط «توليد الباركودات» ليتولّد رقم جديد`;
    if (/sku/i.test(m)) return "كود الصنف (SKU) مستخدم بالفعل. غيّره وأعد المحاولة";
  }
  return m;
}

/**
 * EAN-13 check digit (weights 1,3 from the left over the first twelve digits).
 * A shop's own barcodes start with 2 and are always valid, so a 13-digit code starting with 2
 * that fails this is a typing slip: it would scan nowhere and could not be printed as a label.
 */
export function isValidEan13(code) {
  const t = String(code ?? "").trim();
  if (!/^\d{13}$/.test(t)) return false;
  let sum = 0;
  for (let i = 0; i < 12; i += 1) sum += Number(t[i]) * (i % 2 ? 3 : 1);
  return (10 - (sum % 10)) % 10 === Number(t[12]);
}

/** Validate the editor payload locally so an obviously wrong form never reaches the server. */
export function validateProduct(input) {
  const errors = [];
  if (!String(input?.name ?? "").trim()) errors.push("اسم المنتج مطلوب");
  const variants = input?.variants ?? [];
  if (variants.length === 0) errors.push("أضف تركيبة واحدة على الأقل (لون/مقاس)");
  const seenSku = new Set();
  const seenBarcode = new Set();
  variants.forEach((v, i) => {
    const n = i + 1;
    const sku = String(v.sku ?? "").trim();
    if (!sku) errors.push(`التركيبة ${n}: كود الصنف (SKU) مطلوب`);
    else if (seenSku.has(sku)) errors.push(`التركيبة ${n}: كود الصنف مكرر داخل نفس المنتج`);
    seenSku.add(sku);
    const bc = String(v.barcode ?? "").trim();
    if (bc) {
      if (seenBarcode.has(bc)) errors.push(`التركيبة ${n}: الباركود مكرر داخل نفس المنتج`);
      seenBarcode.add(bc);
      if (/^2\d{12}$/.test(bc) && !isValidEan13(bc)) {
        errors.push(`التركيبة ${n}: الباركود ${bc} غير صحيح (رقم التحقق الأخير لا يطابق). راجع الرقم أو امسحه ليتولّد تلقائياً`);
      }
    }
    try {
      toWire(v.sellPrice);
    } catch {
      errors.push(`التركيبة ${n}: سعر البيع غير صالح`);
    }
    const stock = Number(v.stock ?? 0);
    if (!Number.isInteger(stock) || stock < 0) errors.push(`التركيبة ${n}: الكمية لازم عدد صحيح 0 أو أكثر`);
  });
  return errors;
}

function optionValues(v) {
  const o = {};
  if (String(v.color ?? "").trim()) o.color = String(v.color).trim();
  if (String(v.size ?? "").trim()) o.size = String(v.size).trim();
  // The third axis (G12): the merchant-named key (length, fit, pack) rides
  // along under its own name, so the backend reads it as the third axis.
  if (String(v.thirdAxis ?? "").trim() && String(v.third ?? "").trim()) {
    o[String(v.thirdAxis).trim()] = String(v.third).trim();
  }
  return o;
}

/** One page of the catalog, filtered, sorted and counted by the server. */
export function productsPageQuery({ term, status, categoryId, brandId, season, sort, limit, offset } = {}) {
  const params = new URLSearchParams();
  if (term?.trim()) params.set("q", term.trim());
  if (status) params.set("status", status);
  if (categoryId) params.set("category_id", categoryId);
  if (brandId) params.set("brand_id", brandId);
  if (season) params.set("season", season);
  if (sort) params.set("sort", sort);
  params.set("limit", String(limit ?? 50));
  params.set("offset", String(offset ?? 0));
  return params.toString();
}

/** The shop's default warehouse id (first-use setup creates one). Needed before any opening balance. */
async function ensureWarehouseId() {
  const w = await catalogApi.ensureDefaultWarehouse();
  const id = w?.id ?? w?.warehouse?.id;
  if (!id) throw new Error("لا يوجد مخزن لاستلام الرصيد الافتتاحي");
  return id;
}

export const catalogApi = {
  /** The next SKU base the server hands out (SKU-0007). The screen no longer counts the catalog. */
  nextSku: () => api("/products/next-sku"),
  /** A page of products with its total, so a shop with 3000 items is not cut at 500. */
  productsPage: (filters) => api(`/products/page?${productsPageQuery(filters)}`),
  warehouses: () => api("/warehouses"),
  ensureDefaultWarehouse: () => post("/warehouses/ensure-default", {}),
  shopOptions: () => api("/apparel/options"),
  /** The shop's managed seasons (GET /apparel/seasons). Retired rows stay listed; the picker filters them. */
  shopSeasons: () => api("/apparel/seasons"),
  /** Add one season to the managed list. A duplicate is a 409 the caller surfaces; re-adding is a no-op merge. */
  addShopSeason: (name) => post("/apparel/seasons", { name }),
  /** Merge colours into the shop palette, one by one — never replace it. The product form
   * used to PUT its whole local list here, which replaced the palette the owner built in
   * settings with whatever this browser had (settings map D27, phase 6). Re-posting a
   * colour that is already there is a no-op merge, so the whole local list can be sent
   * every time a colour is added. */
  saveShopColours: async (colours) => {
    for (const colour of colours ?? []) {
      await post("/apparel/options/colours/add", colour);
    }
  },
  // Which optional stock screens the shop shows (the owner's two switches). Open to any member of the shop.
  stockScreens: () => api("/inventory/screens"),
  // The first-run activity setup: whether this owner is due to be asked, then the answer or a skip.
  activitySetup: () => api("/activity-setup"),
  completeActivitySetup: (body) => post("/activity-setup/complete", body),
  skipActivitySetup: () => post("/activity-setup/skip", {}),
  // Ask again from settings: moves the marker back to not_started and touches nothing else.
  reopenActivitySetup: () => post("/activity-setup/reopen", {}),
  categories: () => api("/categories"),
  brands: () => api("/brands"),
  createCategory: (name) => post("/categories", { name }),
  createBrand: (name) => post("/brands", { name }),

  /** One product with its variants, plus each variant's scannable code and that code's id. */
  async productForEdit(productId) {
    const product = await api(`/products/${seg(productId)}`);
    const pairs = await Promise.all(
      (product.variants ?? []).map(async (v) => {
        const ids = (await api(`/variants/${seg(v.id)}/identifiers`).catch(() => [])) ?? [];
        const list = Array.isArray(ids) ? ids : (ids.items ?? []);
        // The shop's own "barcode" first; otherwise any other code a till scans (ean, gtin, upc),
        // so a variant filed with only an EAN still shows its code here instead of looking empty.
        const code =
          list.find((i) => i.identifier_type === "barcode") ??
          list.find((i) => SCANNABLE_CODE_TYPES.includes(i.identifier_type));
        return [v.id, code?.value ?? "", code?.id ?? ""];
      }),
    );
    return {
      product,
      barcodes: Object.fromEntries(pairs.map(([id, value]) => [id, value])),
      barcodeIds: Object.fromEntries(pairs.map(([id, , codeId]) => [id, codeId])),
    };
  },

  /** Apply a plan from planProductEdit. Each step names itself in its error, and nothing runs twice. */
  async applyProductEdit(productId, plan, { warehouseId } = {}) {
    const done = [];
    const step = async (name, fn) => {
      try {
        const out = await fn();
        done.push(name);
        return out;
      } catch (e) {
        const err = new Error(`تعذّر ${name}${done.length ? ` (تم حفظ: ${done.join("، ")})` : ""}: ${e?.message ?? e}`);
        err.cause = e;
        throw err;
      }
    };
    if (Object.keys(plan.product).length) await step("حفظ بيانات المنتج", () => patch(`/products/${seg(productId)}`, plan.product));
    for (const { id, patch: body } of plan.variantPatches) await step("تعديل تركيبة", () => patch(`/variants/${seg(id)}`, body));
    for (const v of plan.newVariants) {
      const made = await step(`إضافة التركيبة ${v.sku}`, () =>
        post(`/products/${seg(productId)}/variants`, { sku: text(v.sku), price: toWire(v.sellPrice), option_values: optionValues(v) }),
      );
      if (text(v.barcode)) await step(`حفظ باركود ${v.sku}`, () => post(`/variants/${seg(made.id)}/identifiers`, { identifier_type: "barcode", value: text(v.barcode) }));
      // رصيد افتتاحي لتركيبة جديدة: حركة مخزون حقيقية على المخزن، مش رقم في النموذج.
      const opening = Number(v.stock ?? 0);
      if (Number.isInteger(opening) && opening > 0) {
        const store = warehouseId || (await ensureWarehouseId());
        await step(`تسجيل رصيد ${v.sku}`, () =>
          catalogApi.openingStock({
            variantId: made.id,
            warehouseId: store,
            quantity: opening,
            unitCost: v.unitCost,
            idempotencyKey: `opening-${made.id}-${store}-${opening}`,
          }),
        );
      }
    }
    // التركيبات اللي اتشالت من المصفوفة بتتعطّل بعد إنشاء الجداد: مش قابلة للبيع، وتاريخها باقي.
    for (const variantId of plan.deactivations ?? []) {
      await step("تعطيل تركيبة", () => patch(`/variants/${seg(variantId)}`, { is_active: false }));
    }
    for (const { id, unitCost } of plan.costChanges ?? []) {
      await step("تسجيل تكلفة الشراء", () => post(`/inventory/costs/set`, { variant_id: id, unit_cost: unitCost }));
    }
    for (const { id, level } of plan.reorderChanges ?? []) {
      await step("حفظ حد التنبيه", () => put(`/pos/stock/${seg(id)}/reorder-level`, { reorder_level: level }));
    }
    for (const b of plan.newBarcodes) {
      await step("حفظ باركود", () => post(`/variants/${seg(b.variantId)}/identifiers`, { identifier_type: "barcode", value: b.value }));
      // Only after the right code is safely filed: a failed filing must never leave the variant with none.
      if (b.replacesId) await step("حذف الباركود القديم", () => api(`/variants/${seg(b.variantId)}/identifiers/${seg(b.replacesId)}`, { method: "DELETE" }));
    }
    return done;
  },

  /**
   * Create a complete, SELLABLE product.
   *
   * ONE request when the API has POST /products/intake: the product, every variant, the typed
   * codes, the shop's own generated codes, the opening stock, the category/brand/season/fabric
   * and the activation all land inside that single transaction. A deploy that predates the
   * endpoint answers 404, and only then does the older step-by-step chain run (kept intact below,
   * so a rollback of the backend can never break the form).
   */
  async createProduct(input, { warehouseId, slugToken, idempotencyKey } = {}) {
    const errors = validateProduct(input);
    if (errors.length) throw new RangeError(errors.join(" • "));
    // Caught here rather than by the server: an opening balance needs a warehouse to land in.
    if (input.variants.some((v) => Number(v.stock ?? 0) > 0) && !warehouseId) {
      throw new Error("لا يوجد مخزن افتراضي لاستلام الكمية الافتتاحية");
    }

    try {
      return await createProductInOneRequest(input, { warehouseId, slugToken, idempotencyKey });
    } catch (e) {
      if (!isMissingIntakeEndpoint(e)) throw e;
      return createProductStepByStep(input, { warehouseId, slugToken });
    }
  },

  /* ---- products page (HAMED model 2026-12-24): bulk, duplicate, export,
     taxonomy. Quantities never ride these calls — purchases own stock. ---- */
  bulkPricePreview: ({ productIds, operation, value }) =>
    post("/products/bulk-price/preview", {
      product_ids: productIds,
      operation,
      value: value === "" || value == null ? null : String(value),
    }),
  bulkUpdate: ({ productIds, action, operation, value, categoryId, season, idempotencyKey }) =>
    post(
      "/products/bulk",
      {
        product_ids: productIds,
        action,
        operation: operation ?? null,
        value: value === "" || value == null ? null : String(value),
        category_id: categoryId || null,
        season: season ?? null,
      },
      idempotencyKey ? { headers: { "Idempotency-Key": String(idempotencyKey) } } : undefined,
    ),
  duplicateProduct: (id, { copyImages = false, idempotencyKey } = {}) =>
    post(
      `/products/${seg(id)}/duplicate`,
      { copy_images: Boolean(copyImages) },
      idempotencyKey ? { headers: { "Idempotency-Key": String(idempotencyKey) } } : undefined,
    ),
  /** The filtered catalog as a file body (CSV or printable price list). */
  exportProducts: async ({ format = "csv", scope = "product", term, status, categoryId, brandId, season } = {}) => {
    const params = new URLSearchParams({ format, scope });
    if (term?.trim()) params.set("q", term.trim());
    if (status) params.set("status", status);
    if (categoryId) params.set("category_id", categoryId);
    if (brandId) params.set("brand_id", brandId);
    if (season) params.set("season", season);
    const textBody = await api(`/products/export?${params.toString()}`, { responseType: "text" });
    return {
      text: textBody,
      filename: format === "price_list" ? "price-list.html" : "products.csv",
      type: format === "price_list" ? "text/html;charset=utf-8" : "text/csv;charset=utf-8",
    };
  },
  taxonomyOverview: () => api("/taxonomy/overview"),
  renameTaxonomy: (kind, id, name) =>
    patch(`/${kind === "category" ? "categories" : kind === "brand" ? "brands" : "seasons"}/${seg(id)}`, { name }),
  mergeTaxonomy: (kind, id, targetId) =>
    post(`/${kind === "category" ? "categories" : kind === "brand" ? "brands" : "seasons"}/${seg(id)}/merge`, {
      target_id: targetId,
    }),
  mergeLooseSeason: (sourceName, targetId) =>
    post("/seasons/merge-name", { source_name: sourceName, target_id: targetId }),
  deleteTaxonomy: (kind, id) =>
    api(`/${kind === "category" ? "categories" : kind === "brand" ? "brands" : "seasons"}/${seg(id)}`, {
      method: "DELETE",
    }),

  updateProduct: (id, fields) => patch(`/products/${seg(id)}`, fields),
  setVariantPrice: (variantId, price) => patch(`/variants/${seg(variantId)}`, { price: toWire(price) }),
  setVariantActive: (variantId, isActive) => patch(`/variants/${seg(variantId)}`, { is_active: !!isActive }),
  archiveProduct: (id) => post(`/products/${seg(id)}/archive`, {}),
  resolveBarcode: (value) => api(`/identifiers/barcode/${seg(value)}`),

  /** Stock IN/OUT/ADJUST as a ledger row. quantity is a positive integer; "adjust" SETS the balance to it. */
  moveStock: ({ variantId, warehouseId, direction, quantity, reason }) => {
    if (!["in", "out", "adjust"].includes(direction)) throw new RangeError(`catalogApi: bad direction "${direction}"`);
    // The backend rejects quantity <= 0 for EVERY direction (422), "adjust" included. "adjust" means
    // "set the balance TO this number" (probed: adjust 7 -> on_hand 7), so a counted ZERO cannot be
    // recorded with it: use an "out" for the whole remaining quantity instead (see countToMovement).
    if (!Number.isInteger(quantity) || quantity < 1) throw new RangeError("catalogApi: quantity must be a whole number >= 1");
    return post("/inventory/movements", { variant_id: variantId, warehouse_id: warehouseId, direction, quantity, reason });
  },
  movements: () => api("/inventory/movements?limit=500"),

  /**
   * Many movements in ONE atomic request (warehouse distribution): either
   * every leg lands or none does, and the intent key makes a retry after a
   * lost response replay instead of distributing the same pieces twice.
   * Fanning out into one moveStock per warehouse left half-distributed
   * stock behind whenever a leg failed midway.
   */
  moveStockBatch: (moves, { idempotencyKey } = {}) => {
    if (!Array.isArray(moves) || moves.length === 0) throw new RangeError("catalogApi: a movement batch needs at least one move");
    const movements = moves.map(({ variantId, warehouseId, direction, quantity, reason }) => {
      if (!["in", "out", "adjust"].includes(direction)) throw new RangeError(`catalogApi: bad direction "${direction}"`);
      if (!Number.isInteger(quantity) || quantity < 1) throw new RangeError("catalogApi: quantity must be a whole number >= 1");
      return { variant_id: variantId, warehouse_id: warehouseId, direction, quantity, reason };
    });
    const headers = idempotencyKey ? { "Idempotency-Key": String(idempotencyKey) } : undefined;
    return post("/inventory/movements/batch", { movements }, headers ? { headers } : undefined);
  },

  /**
   * Opening balances for many warehouses in ONE atomic request: every leg
   * is an `opening_stock` movement with its stated cost, either all legs
   * land or none does, and the intent key replays a lost response instead
   * of re-distributing. This is the distribution path — one openingStock
   * call per warehouse could leave half the starting position behind.
   */
  openingStockBatch: (items, { idempotencyKey } = {}) => {
    if (!Array.isArray(items) || items.length === 0) throw new RangeError("catalogApi: an opening batch needs at least one item");
    const wire = items.map(({ variantId, warehouseId, quantity, unitCost: costInput }) => {
      if (!Number.isInteger(quantity) || quantity < 1) throw new RangeError("catalogApi: opening quantity must be a whole number >= 1");
      const cost = unitCost(costInput);
      return { variant_id: variantId, warehouse_id: warehouseId, quantity, ...(cost ? { unit_cost: cost } : {}) };
    });
    const headers = idempotencyKey ? { "Idempotency-Key": String(idempotencyKey) } : undefined;
    return post("/inventory/opening-stock/batch", { items: wire }, headers ? { headers } : undefined);
  },

  /**
   * The starting position as its own recorded movement (reason
   * `opening_stock`, written by the server — the manual movements route
   * refuses that reason, so this used to masquerade as an `adjustment`
   * and pollute correction reports). One idempotency key per opening
   * intention: a retry replays instead of doubling the balance.
   */
  openingStock: ({ variantId, warehouseId, quantity, unitCost: costInput, idempotencyKey }) => {
    if (!Number.isInteger(quantity) || quantity < 1) throw new RangeError("catalogApi: opening quantity must be a whole number >= 1");
    const cost = unitCost(costInput);
    return post(
      "/inventory/opening-stock",
      { variant_id: variantId, warehouse_id: warehouseId, quantity, ...(cost ? { unit_cost: cost } : {}) },
      idempotencyKey ? { headers: { "Idempotency-Key": String(idempotencyKey) } } : undefined,
    );
  },
};

/**
 * Turn a physical count into the one ledger row that makes the system match it.
 * Probed rules: "adjust" sets the balance to quantity, but quantity must be >= 1, so a counted 0
 * becomes an "out" of everything on hand. Returns null when nothing differs (no row, no noise).
 */
export function countToMovement({ variantId, warehouseId, onHand, counted, reason = "adjustment" }) {
  if (!Number.isInteger(counted) || counted < 0) throw new RangeError("countToMovement: counted must be a whole number >= 0");
  if (!Number.isInteger(onHand) || onHand < 0) throw new RangeError("countToMovement: onHand must be a whole number >= 0");
  if (counted === onHand) return null;
  if (counted === 0) return { variantId, warehouseId, direction: "out", quantity: onHand, reason };
  return { variantId, warehouseId, direction: "adjust", quantity: counted, reason };
}


/** The form's alert level as the wire wants it: a whole number, or null for "no alert". */
function reorderLevel(value) {
  const text = String(value ?? "").trim();
  if (text === "") return null;
  const level = Number(text);
  if (!Number.isInteger(level) || level < 0) return null;
  return level;
}

/** True only for "this deploy has no /products/intake yet"; a real refusal must never fall back. */
function isMissingIntakeEndpoint(e) {
  const status = e?.status ?? e?.cause?.status ?? 0;
  return status === 404;
}

/** The whole product in ONE request: one transaction on the server, nothing half saved. */
/** تكلفة الوحدة من النموذج: فاضي أو مش رقم = null (مجهولة)، ورقم = نص عشري للسيرفر. */
function unitCost(value) {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const n = Number(raw);
  if (!Number.isFinite(n) || n < 0) return null;
  return n.toFixed(4);
}

async function createProductInOneRequest(input, { warehouseId, slugToken, idempotencyKey } = {}) {
  const season = String(input.season ?? "").trim();
  const fabric = materialText(input.material);
  const body = {
    title: String(input.name).trim(),
    slug: makeSlug(input.name, slugToken),
    description: input.description || null,
    category_id: input.categoryId || null,
    brand_id: input.brandId || null,
    season: season || null,
    material: fabric || null,
    attributes: {
      ...(input.fit ? { fit: input.fit } : {}),
      ...(input.sizeChart ? { size_chart: input.sizeChart } : {}),
      ...(input.targetGender ? { gender: input.targetGender } : {}),
      ...(input.attributes || {}),
    },
    status: "active",
    warehouse_id: warehouseId || null,
    variants: input.variants.map((v) => ({
      sku: String(v.sku).trim(),
      price: toWire(v.sellPrice),
      option_values: optionValues(v),
      barcode: String(v.barcode ?? "").trim() || null,
      stock: Number(v.stock ?? 0) || 0,
      auto_barcode: !!v.autoBarcode,
      // حد التنبيه اللي التاجر كتبه في النموذج — كان بيتبعت في السلسلة القديمة ومبيتبعتش هنا.
      reorder_level: reorderLevel(input.threshold),
      // تكلفة الوحدة: تدعم تكلفة محددة للتركيبة أو التكلفة الافتراضية للمنتج.
      unit_cost: unitCost(v.unitCost ?? input.unitCost),
    })),
  };
  const headers = idempotencyKey ? { "Idempotency-Key": String(idempotencyKey) } : undefined;
  const saved = await post("/products/intake", body, headers ? { headers } : undefined);
  return {
    product: { ...saved, status: saved?.status ?? "active" },
    variants: saved?.variants ?? [],
    barcodesAssigned: saved?.barcodes_assigned ?? 0,
  };
}

  /**
   * Create a complete, SELLABLE product. Steps run in order; if one fails the error says which
   * step and what already exists, so nothing is silently half-saved.
   */
async function createProductStepByStep(input, { warehouseId, slugToken }) {
    const errors = validateProduct(input);
    if (errors.length) throw new RangeError(errors.join(" • "));

    const created = [];
    const step = async (name, fn) => {
      try {
        return await fn();
      } catch (e) {
        const err = new Error(`تعذّر ${name}${created.length ? ` (تم حفظ: ${created.join("، ")})` : ""}: ${readable(e)}`);
        err.cause = e;
        err.partial = [...created];
        throw err;
      }
    };

    // A product with zero variants is an orphan (a draft nobody can sell). If the FIRST variant fails,
    // archive it so the failed attempt leaves nothing behind. Later failures keep what was saved and say so.
    const cleanupIfEmpty = async (productId, savedVariants) => {
      if (savedVariants === 0) await post(`/products/${seg(productId)}/archive`, {}).catch(() => {});
    };

    const product = await step("إنشاء المنتج", () =>
      post("/products", { title: String(input.name).trim(), slug: makeSlug(input.name, slugToken), description: input.description || null }),
    );
    created.push("المنتج");

    const out = [];
    const wantsAuto = [];
    for (const v of input.variants) {
      let variant;
      try {
        variant = await step(`إضافة التركيبة ${v.sku}`, () =>
          post(`/products/${seg(product.id)}/variants`, { sku: String(v.sku).trim(), price: toWire(v.sellPrice), option_values: optionValues(v) }),
        );
      } catch (e) {
        await cleanupIfEmpty(product.id, out.length);
        throw e;
      }
      created.push(v.sku);
      if (String(v.barcode ?? "").trim()) {
        await step(`حفظ باركود ${v.sku}`, () =>
          post(`/variants/${seg(variant.id)}/identifiers`, { identifier_type: "barcode", value: String(v.barcode).trim() }),
        );
      }
      const qty = Number(v.stock ?? 0);
      if (qty > 0) {
        if (!warehouseId) throw new Error("لا يوجد مخزن افتراضي لاستلام الكمية الافتتاحية");
        await step(`إدخال كمية ${v.sku}`, () =>
          catalogApi.openingStock({
            variantId: variant.id,
            warehouseId,
            quantity: qty,
            unitCost: v.unitCost ?? input.unitCost,
            idempotencyKey: `opening-${variant.id}-${warehouseId}-${qty}`,
          }),
        );
      }
      if (v.autoBarcode && !String(v.barcode ?? "").trim()) wantsAuto.push(variant.id);
      out.push(variant);
    }

    // The shop's own barcodes come from the backend counter (valid EAN-13, never repeated), not from a formula here.
    if (wantsAuto.length) await step("توليد الباركودات", () => post(`/products/${seg(product.id)}/barcodes`, { variant_ids: wantsAuto }));

    // Category and brand are not accepted by the create call: they are set with the same PATCH that activates.
    const classify = {};
    if (input.categoryId) classify.category_id = input.categoryId;
    if (input.brandId) classify.brand_id = input.brandId;
    if (String(input.season ?? "").trim()) classify.season = String(input.season).trim();
    // الخامة زي الموسم بالظبط: بتتبعت مع نفس PATCH التفعيل، مشذّبة، والفاضية مش بتتبعت خالص
    // (ولو الفاضي ده كان معناه "امسح الخامة" فده شغل التعديل في productEdit، مش الإنشاء).
    if (materialText(input.material)) classify.material = materialText(input.material);
    await step("تفعيل المنتج", () => patch(`/products/${seg(product.id)}`, { ...classify, status: "active" }));
    return { product: { ...product, status: "active" }, variants: out };
}
