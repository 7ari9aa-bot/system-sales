const LINES = Array.from({ length: 30 }, (_, i) => ({ variant_id: `v-${i}`, title: `صنف ${i + 1}`, sku: `SKU-${i}`, quantity: 2, unit_price: "50.00", total: "100.00", returned_qty: 0 }));
const buildReceipt = ({ lines, customerName }) => ({ receipt: { id: "inv-1", number: "INV-1", issued_at: "2026-10-26T10:00:00Z", change_amount: "0", tendered_amount: "3000.00", kind: "sale", session_id: "s1", order_id: "o-1" },
  order: { id: "o-1", number: "ORD-1", discount_total: "0", grand_total: "3000.00", status: "paid", fully_returned: false, customer_name: customerName }, lines, tenders: [{ method: "cash", amount: "3000.00" }] });
// A started cashier day with one 30-line sale, so the real sell / return / exchange screens render (not the "till not set up" card).
export async function mockCashierDay(page, { restockDefault = false, lines = LINES, customerName = null } = {}) {
  const RECEIPT = buildReceipt({ lines, customerName });
  await page.context().addCookies([{ name: "csrf_token", value: "test", url: new URL(process.env.BASE_URL || "http://127.0.0.1:4173").origin }]);
  // The cashier screens are Arabic-first and these specs address them by their Arabic
  // labels; pin the language so the browser locale (en-US on CI) cannot flip the UI to
  // English and make every Arabic locator time out.
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));
  await page.route("**/api/v1/**", (r) => {
    const u = r.request().url();
    // The shell's realtime hub opens an EventSource; answer it as a stream, not JSON,
    // or the browser logs a MIME error and keeps reconnecting under every cashier screen.
    if (u.includes("/realtime/stream-token")) return r.fulfill({ json: { stream_token: "e2e" } });
    if (u.includes("/realtime/events")) return r.fulfill({ status: 200, contentType: "text/event-stream", body: 'data: {"error":"e2e"}\n\n' });
    if (u.includes("/auth/me")) return r.fulfill({ json: { id: "u1", email: "t@e.com", full_name: "T", role: "owner", tenants: [{ id: "tenant", name: "Shop", slug: "shop", role_code: "owner" }] } });
    if (/\/pos\/registers$/.test(u.split("?")[0])) return r.fulfill({ json: [{ id: "r1", name: "Main", code: "MAIN", is_active: true }] });
    if (u.includes("/working-session")) return r.fulfill({ json: { started: true, session: { id: "s1", register_id: "r1", status: "OPEN", opening_float: "100.00", opened_at: "2026-10-26T08:00:00Z" } } });
    // The shop's own return choices: with reasons set, the return and exchange bars carry the picker.
    if (/\/return-policy/.test(u)) return r.fulfill({ json: { restock_default: restockDefault, reasons: ["size", "defect", "changed_mind", "wrong_item"], return_max_days: 30, exchange_max_days: 30 } });
    if (/\/pos\/receipts\/search/.test(u)) return r.fulfill({ json: [{ ...RECEIPT.receipt, order_number: "ORD-1", total: "3000.00" }] });
    if (/\/pos\/receipts\/[^/?]+/.test(u)) return r.fulfill({ json: RECEIPT });
    if (/\/pos\/sessions\/[^/]+\/receipts/.test(u)) return r.fulfill({ json: [{ ...RECEIPT.receipt, order_number: "ORD-1", total: "3000.00" }] });
    return r.fulfill({ json: [] });
  });
}
