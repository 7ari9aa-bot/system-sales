/** Visual assistant decks: pure adapters from real API rows to glass cards.
 *
 *  One card shape for every deck — { id, title, value, valueLabel, sub,
 *  imageUrl, searchText } (products add stock/stockState for the badge) —
 *  so the carousel renders essentials only and
 *  never invents a number: every figure comes from the row the server sent,
 *  money is summed in integer minor units (cashier/api/money.js), and the
 *  currency sign is the shop's own (cashier/lib/format currencySign, set
 *  from the tenant in AuthContext — ج.م until the shop says otherwise).
 */
import { api } from "../../lib/api";
import { optionAxis } from "../../cashier/api/catalogAdapter";
import { fromMinor, toMinor } from "../../cashier/api/money";
import { currencySign } from "../../cashier/lib/format";
import { colorHex } from "../../cashier/lib/uiConstants";

/** Visual-first order: what is hard to describe by voice (a model's photo,
 *  a customer's photo, the owner's own photo) leads the rail; the numbers
 *  decks are secondary — reports/expenses/suppliers are easy by voice. */
export const DECKS = [
  "products",
  "customer_photos",
  "photo",
  "reports",
  "expenses",
  "suppliers",
];
export const PRIMARY_DECKS = ["products", "customer_photos"];
export const NUMBER_DECKS = ["reports", "expenses", "suppliers"];

/** At or below this many available pieces a product card warns «قرب يخلص». */
export const LOW_STOCK_MAX = 5;

/** Rows from an endpoint, whatever envelope it uses: a bare list is the
 *  common case here, but a {rows|items|data} wrapper must not read as empty. */
export function rowsOf(payload) {
  if (Array.isArray(payload)) return payload;
  for (const key of ["rows", "items", "data", "results"]) {
    if (Array.isArray(payload?.[key])) return payload[key];
  }
  return [];
}

/** Integer minor units -> "1,250.00 ج.م". Grouping is string work on the
 *  exact decimal text fromMinor produced — no float ever touches money. */
export function formatMoneyMinor(minor, sign = currencySign()) {
  const text = fromMinor(minor);
  const negative = text.startsWith("-");
  const [whole, frac] = (negative ? text.slice(1) : text).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `\u2068${negative ? "-" : ""}${grouped}.${frac} ${sign}\u2069`;
}

/** A money string off the wire -> display text; anything unreadable is a
 *  dash, never a zero that looks like a real amount. */
export function formatMoney(value, sign = currencySign()) {
  try {
    return formatMoneyMinor(toMinor(value), sign);
  } catch {
    return "—";
  }
}

function minorOrNull(value) {
  try {
    return toMinor(value);
  } catch {
    return null;
  }
}

const text = (value) => (typeof value === "string" ? value.trim() : "");

/* ------------------------------------------------------------------ */
/* Products: GET /products?limit=100 + GET /inventory/balances?limit=500 */

export function productCards(productsPayload, balancesPayload, labels = {}) {
  const left = labels.stockLeft ?? "فاضل {count}";
  // Available per variant: on_hand minus reserved, clamped per balance row
  // (a variant can sit in more than one warehouse), then summed.
  const available = new Map();
  for (const row of rowsOf(balancesPayload)) {
    const variantId = row?.variant_id;
    if (variantId == null) continue;
    const free = Math.max(0, (Number(row.on_hand) || 0) - (Number(row.reserved) || 0));
    available.set(String(variantId), (available.get(String(variantId)) ?? 0) + free);
  }
  return rowsOf(productsPayload)
    .filter((product) => product && product.id != null)
    .map((product) => {
      const variants = Array.isArray(product.variants) ? product.variants : [];
      let stock = 0;
      let cheapest = null;
      // The visual axes of the active variants: colour names (with the
      // shop palette's hex for the dot) and size names, de-duplicated in
      // the order the variants carry them. Inactive variants are not
      // offered, so their colours/sizes never reach the card.
      const colors = [];
      const sizes = [];
      for (const variant of variants) {
        stock += available.get(String(variant?.id)) ?? 0;
        if (variant?.is_active === false) continue;
        const price = minorOrNull(variant?.price);
        if (price != null && (cheapest == null || price < cheapest)) cheapest = price;
        const { color, size } = optionAxis(variant?.option_values);
        if (color && !colors.some((c) => c.name === color)) {
          colors.push({ name: color, hex: colorHex(color) });
        }
        if (size && !sizes.includes(size)) sizes.push(size);
      }
      const image = Array.isArray(product.images) ? product.images[0] : null;
      const title = text(product.title) || text(product.name) || "—";
      return {
        id: String(product.id),
        title,
        value: cheapest == null ? "—" : formatMoneyMinor(cheapest),
        valueLabel: "",
        sub: left.replace("{count}", String(stock)),
        // The badge's raw material: how many are left, and whether that
        // is comfortable, nearly gone (a handful — the shop's «قرب يخلص»
        // band), or gone. The words live in the component's i18n labels.
        stock,
        stockState: stock <= 0 ? "out" : stock <= LOW_STOCK_MAX ? "low" : "ok",
        imageUrl: text(image?.url) || (typeof image === "string" ? image : "") || null,
        colors,
        sizes,
        searchText: [title, ...colors.map((c) => c.name), ...sizes].join(" "),
      };
    });
}

/* ------------------------------------------------------------------ */
/* Reports: GET /pos/reports/sales?since=…&until=… (last 30 days)      */

/** Local YYYY-MM-DD — the shop's day, not UTC's. */
export function localDateString(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** The 30-day window ending today, inclusive on both ends. */
export function reportRange(today = new Date()) {
  const until = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const since = new Date(until);
  since.setDate(since.getDate() - 29);
  return { since: localDateString(since), until: localDateString(until) };
}

export function reportCards(payload, { today = new Date(), labels = {} } = {}) {
  const rows = rowsOf(payload);
  const todayKey = localDateString(today);
  const sumMinor = (field) =>
    rows.reduce((total, row) => total + (minorOrNull(row?.[field]) ?? 0), 0);
  const sumCount = (field) =>
    rows.reduce((total, row) => total + (Number(row?.[field]) || 0), 0);
  const todayRow = rows.find((row) => text(row?.date).slice(0, 10) === todayKey);
  const last30 = labels.last30 ?? "آخر ٣٠ يوم";
  const card = (id, title, value, sub) => ({
    id,
    title,
    value,
    valueLabel: "",
    sub,
    imageUrl: null,
    searchText: title,
  });
  return [
    card(
      "sales_today",
      labels.salesToday ?? "مبيعات النهاردة",
      formatMoneyMinor(minorOrNull(todayRow?.net) ?? 0),
      labels.today ?? "النهاردة",
    ),
    card("sales_30d", labels.sales30 ?? "المبيعات", formatMoneyMinor(sumMinor("net")), last30),
    card(
      "invoices_30d",
      labels.invoices30 ?? "الفواتير",
      String(sumCount("invoices")),
      last30,
    ),
    card(
      "returns_30d",
      labels.returns30 ?? "المرتجعات",
      formatMoneyMinor(sumMinor("returns")),
      last30,
    ),
    card("pieces_30d", labels.pieces30 ?? "القطع المباعة", String(sumCount("pieces")), last30),
  ];
}

/* ------------------------------------------------------------------ */
/* Expenses: GET /expenses?limit=100 + GET /expenses/categories        */

export function expenseCards(expensesPayload, categoriesPayload) {
  const categories = new Map(
    rowsOf(categoriesPayload)
      .filter((category) => category && category.id != null)
      .map((category) => [String(category.id), text(category.name)]),
  );
  return rowsOf(expensesPayload)
    .filter((row) => row && row.id != null && text(row.status).toLowerCase() !== "voided")
    .map((row) => {
      const title = text(row.description) || text(row.number) || "—";
      const category = categories.get(String(row.category_id)) ?? "";
      const date = text(row.expense_date).slice(0, 10);
      return {
        id: String(row.id),
        title,
        value: formatMoney(row.amount),
        valueLabel: "",
        sub: [category, date].filter(Boolean).join(" • "),
        imageUrl: null,
        searchText: [title, category].filter(Boolean).join(" "),
      };
    });
}

/* ------------------------------------------------------------------ */
/* Suppliers: GET /suppliers                                           */

export function supplierCards(payload, labels = {}) {
  return rowsOf(payload)
    .filter((row) => row && row.id != null)
    .map((row) => {
      const balance = minorOrNull(row.statement?.balance ?? row.balance);
      const title = text(row.name) || text(row.company) || "—";
      const sub = [text(row.company), text(row.city)].filter(Boolean).join(" • ");
      return {
        id: String(row.id),
        title,
        value: balance == null ? "—" : formatMoneyMinor(balance),
        // Same wording as the suppliers screen: a negative balance is not
        // "owed to the supplier", it is credit in the shop's favour.
        valueLabel:
          balance != null && balance < 0
            ? (labels.creditForShop ?? "رصيد لصالح المحل")
            : (labels.owed ?? "المستحق"),
        sub,
        imageUrl: null,
        searchText: [title, text(row.company), text(row.city)].filter(Boolean).join(" "),
      };
    });
}

/* ------------------------------------------------------------------ */
/* Customer photos: GET /voice/visual/customer-photos?limit=30         */
/* The photos customers sent the shop — the hard-to-describe things a   */
/* customer asks about («الموديل اللي في الصورة ده عندكم؟»).          */

const CHANNEL_LABELS = {
  whatsapp: "واتساب",
  messenger: "ماسنجر",
  instagram: "إنستجرام",
  telegram: "تيليجرام",
  facebook: "فيسبوك",
  webchat: "ويب شات",
  web_chat: "ويب شات",
};

export function customerPhotoCards(payload, labels = {}) {
  const channels = { ...CHANNEL_LABELS, ...(labels.channels ?? {}) };
  return rowsOf(payload)
    .filter((row) => row && row.id != null && text(row.image_url))
    .map((row) => {
      const name = text(row.customer_name);
      const channelKey = text(row.channel).toLowerCase();
      const channel = channels[channelKey] ?? text(row.channel);
      const date = text(row.created_at).slice(0, 10);
      const body = text(row.body);
      return {
        id: String(row.id),
        title: name || (labels.customerPhoto ?? "صورة عميل"),
        value: "",
        valueLabel: "",
        sub: [channel, date].filter(Boolean).join(" • "),
        body,
        imageUrl: text(row.image_url),
        conversationId: row.conversation_id != null ? String(row.conversation_id) : null,
        searchText: [name, body, channel].filter(Boolean).join(" "),
      };
    });
}

/* ------------------------------------------------------------------ */
/* The owner's own photo: POST /voice/visual/photo (raw image bytes)   */

export function uploadedPhotoCard(uploaded, labels = {}) {
  return {
    id: String(uploaded.id),
    title: labels.myPhoto ?? "صورة من عندي",
    value: "",
    valueLabel: "",
    sub: "",
    body: "",
    imageUrl: text(uploaded.image_url) || null,
    searchText: labels.myPhoto ?? "صورة من عندي",
  };
}

/** Upload one image file as raw bytes (the api client already carries
 *  rawBody + contentType, with the session cookie, CSRF header, scope
 *  headers and the longer upload timeout). A response without the
 *  {id, image_url} pair is a failure, never a card with a fake id —
 *  the assistant resolves the photo by that id server-side. */
export async function uploadPhoto(file, { apiFn = api, labels = {} } = {}) {
  const uploaded = await apiFn("/voice/visual/photo", {
    method: "POST",
    body: file,
    rawBody: true,
    contentType: file?.type || "image/jpeg",
  });
  if (!uploaded || uploaded.id == null || !text(uploaded.image_url)) {
    throw new Error("photo upload response missing id/image_url");
  }
  return uploadedPhotoCard(uploaded, labels);
}

/* ------------------------------------------------------------------ */

/** Search filters the deck by what the card says; first match gets focus. */
export function filterCards(cards, query) {
  const needle = text(query).toLowerCase();
  if (!needle) return cards;
  return cards.filter((card) =>
    `${card.searchText ?? card.title} ${card.sub ?? ""}`.toLowerCase().includes(needle),
  );
}

/** Load one deck from the real APIs. Lazy: only called on first open. */
/** Page through an offset endpoint until a short page; capped so a huge
 *  catalog cannot hang the call. `truncated` says the cap was hit, so the
 *  deck can say so instead of silently showing wrong stock (E-32). */
async function fetchAllPages(apiFn, path, pageSize, maxPages = 10) {
  const rows = [];
  for (let page = 0; page < maxPages; page += 1) {
    const sep = path.includes("?") ? "&" : "?";
    const payload = await apiFn(`${path}${sep}limit=${pageSize}&offset=${page * pageSize}`);
    const batch = rowsOf(payload);
    rows.push(...batch);
    if (batch.length < pageSize) return { rows, truncated: false };
  }
  return { rows, truncated: true };
}

export async function loadDeck(deck, { apiFn = api, today = new Date(), labels = {} } = {}) {
  switch (deck) {
    case "products": {
      const [products, balances] = await Promise.all([
        fetchAllPages(apiFn, "/products", 100),
        fetchAllPages(apiFn, "/inventory/balances", 500),
      ]);
      const cards = productCards(products.rows, balances.rows, labels);
      cards.truncated = products.truncated || balances.truncated;
      return cards;
    }
    case "reports": {
      const { since, until } = reportRange(today);
      const rows = await apiFn(`/pos/reports/sales?since=${since}&until=${until}`);
      return reportCards(rows, { today, labels });
    }
    case "expenses": {
      const [expenses, categories] = await Promise.all([
        fetchAllPages(apiFn, "/expenses", 100),
        apiFn("/expenses/categories"),
      ]);
      const cards = expenseCards(expenses.rows, categories);
      cards.truncated = expenses.truncated;
      return cards;
    }
    case "suppliers": {
      const suppliers = await apiFn("/suppliers");
      return supplierCards(suppliers, labels);
    }
    case "customer_photos": {
      const photos = await apiFn("/voice/visual/customer-photos?limit=30");
      return customerPhotoCards(photos, labels);
    }
    // "photo" has no loader: its one card is the owner's upload, held by
    // the component. Loading it here would invent a deck that is not there.
    default:
      return [];
  }
}
