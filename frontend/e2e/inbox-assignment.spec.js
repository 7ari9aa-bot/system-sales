import { expect, test } from "@playwright/test";

// Conversation assignment over mocked HTTP: the header menu calls the real
// assign route shape, the button names the assignee the server confirmed,
// and the mine/unassigned tabs filter with the server counts. A refusal
// keeps the old assignee and says why in فصحى.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const ME = "u-me";
const MONA = "u-mona";

function makeRows() {
  const at = (h) => `2026-11-17T${String(h).padStart(2, "0")}:00:00+00:00`;
  const r = (id, name, over = {}) => ({
    id, channel: "whatsapp", status: "open", customer_id: `cust-${id}`, customer_name: name,
    customer_phone: `+2010000000${id}`, unread_count: 0, assignee_user_id: null,
    last_message_at: at(9), last_message_preview: `hello ${name}`, last_message_content_type: "text",
    last_message_direction: "inbound", last_message_status: "received",
    pinned_at: null, muted_until: null, archived_at: null, marked_unread: false, ...over,
  });
  return [
    r("2", "Sara", { last_message_at: at(11), last_message_direction: "outbound", last_message_status: "read" }),
    r("3", "Omar", { last_message_at: at(8) }),
  ];
}

async function boot(page, { failAssign = false, rows: initialRows = null } = {}) {
  const rows = initialRows || makeRows();
  const calls = [];
  const inboxUrls = [];
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  // The e2e environment defaults to English; this spec asserts the Arabic
  // assignment copy, so it pins the language like the other Arabic specs.
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const send = (data, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });
    if (url.pathname === "/api/v1/auth/me") {
      return send({ id: ME, email: "m@example.com", full_name: "حامد", is_platform_admin: false, tenants: [{ id: "t", name: "Shop", slug: "shop", role_code: "owner" }] });
    }
    if (url.pathname === "/api/v1/inbox/assignees") {
      return send([{ id: ME, name: "حامد" }, { id: MONA, name: "منى سامي" }]);
    }
    const assign = url.pathname.match(/\/conversations\/([^/]+)\/assign$/);
    if (assign && req.method() === "POST") {
      const body = req.postDataJSON();
      calls.push(body);
      if (failAssign) return send({ detail: "boom" }, 500);
      const row = rows.find((x) => x.id === assign[1]);
      row.assignee_user_id = body.user_id;
      return send({ id: "assignment-1", conversation_id: row.id, assignee_user_id: body.user_id });
    }
    if (url.pathname === "/api/v1/inbox") {
      inboxUrls.push(url.search);
      // The poll's one-row read-back of the open conversation.
      const conversationId = url.searchParams.get("conversation_id");
      if (conversationId) {
        return send({ items: rows.filter((x) => x.id === conversationId), next_cursor: null, counts: null });
      }
      const archived = url.searchParams.get("archived") === "true";
      let items = rows.filter((x) => Boolean(x.archived_at) === archived);
      if (url.searchParams.get("unassigned") === "true") items = items.filter((x) => !x.assignee_user_id);
      const assignee = url.searchParams.get("assignee_user_id");
      if (assignee) items = items.filter((x) => x.assignee_user_id === assignee);
      const live = rows.filter((x) => !x.archived_at);
      return send({
        items,
        next_cursor: null,
        counts: {
          whatsapp: {
            total: live.length, unread: 0, waiting: live.length, approvals: 0,
            mine: live.filter((x) => x.assignee_user_id === ME).length,
            unassigned: live.filter((x) => !x.assignee_user_id).length,
          },
        },
      });
    }
    return send({ items: [], next_cursor: null });
  });
  await page.goto("/inbox", { waitUntil: "domcontentloaded", timeout: 30_000 });
  await expect(page.getByTestId("chat-list")).toBeVisible();
  await expect(page.getByTestId("assignment-button")).toBeVisible();
  return { rows, calls, inboxUrls };
}

test("assigning to me updates the header, the counts and the mine/unassigned tabs", async ({ page }) => {
  const { calls } = await boot(page);
  const button = page.getByTestId("assignment-button");
  await expect(button).toContainText("غير مسندة");
  await expect(page.getByTestId("tab-unassigned")).toContainText("2");

  await button.click();
  await page.getByTestId("assign-to-me").click();
  await expect.poll(() => calls.length).toBe(1);
  expect(calls[0]).toEqual({ user_id: ME });
  await expect(button).toContainText("مسندة إليّ");
  await expect(page.getByTestId("tab-mine")).toContainText("1");
  await expect(page.getByTestId("tab-unassigned")).toContainText("1");

  await page.getByTestId("tab-mine").click();
  await expect(page.getByTestId("chat-row")).toHaveCount(1);
  await expect(page.getByTestId("chat-row").first()).toContainText("Sara");

  await page.getByTestId("tab-unassigned").click();
  await expect(page.getByTestId("chat-row")).toHaveCount(1);
  await expect(page.getByTestId("chat-row").first()).toContainText("Omar");
  // The list narrowed; the open conversation did not move — not on the
  // click, and not when the debounced server answer replaced the rows.
  await page.waitForTimeout(700);
  await expect(button).toContainText("مسندة إليّ");
  await expect(page.getByTestId("header-name")).toHaveText("Sara");
});

test("assigning to a colleague names her, and unassigning clears it", async ({ page }) => {
  const { calls } = await boot(page);
  const button = page.getByTestId("assignment-button");

  await button.click();
  await page.getByTestId(`assign-to-${MONA}`).click();
  await expect.poll(() => calls.length).toBe(1);
  expect(calls[0]).toEqual({ user_id: MONA });
  await expect(button).toContainText("مسندة إلى منى سامي");

  await button.click();
  await page.getByTestId("assign-unassign").click();
  await expect.poll(() => calls.length).toBe(2);
  expect(calls[1]).toEqual({ user_id: null });
  await expect(button).toContainText("غير مسندة");
});

test("a refused assignment keeps the old assignee and says why in فصحى", async ({ page }) => {
  const { calls } = await boot(page, { failAssign: true });
  const button = page.getByTestId("assignment-button");

  await button.click();
  await page.getByTestId("assign-to-me").click();
  await expect.poll(() => calls.length).toBe(1);
  await expect(page.getByText("تعذر إسناد المحادثة. حاول مرة أخرى.")).toBeVisible();
  await expect(button).toContainText("غير مسندة");
  // The menu stays open next to the error, so the choice can be retried.
  await expect(page.getByTestId("assignment-menu")).toBeVisible();
});

test("switching to mine never swaps the open conversation for the filter's first row", async ({ page }) => {
  const rows = makeRows();
  rows[0].assignee_user_id = MONA; // Sara, the open one, belongs to a colleague
  rows[1].assignee_user_id = ME; // Omar is mine
  await boot(page, { rows });
  const button = page.getByTestId("assignment-button");

  await page.getByTestId("chat-row").filter({ hasText: "Sara" }).click();
  await expect(button).toContainText("مسندة إلى منى سامي");

  await page.getByTestId("tab-mine").click();
  // The server's filtered answer replaces the list with Omar alone…
  await expect(page.getByTestId("chat-row")).toHaveCount(1);
  await expect(page.getByTestId("chat-row").first()).toContainText("Omar");
  // …and after that replacement lands, Sara is still the open conversation.
  await page.waitForTimeout(700);
  await expect(button).toContainText("مسندة إلى منى سامي");
  await expect(page.getByTestId("header-name")).toHaveText("Sara");
});

test("the poll after reassigning the open chat away does not swap it either", async ({ page }) => {
  test.setTimeout(60_000);
  const rows = makeRows();
  rows[0].assignee_user_id = ME; // Sara mine
  rows[1].assignee_user_id = ME; // Omar mine, and the one we open
  const { inboxUrls } = await boot(page, { rows });
  const button = page.getByTestId("assignment-button");

  await page.getByTestId("tab-mine").click();
  await expect(page.getByTestId("chat-row")).toHaveCount(2);
  await page.getByTestId("chat-row").filter({ hasText: "Omar" }).click();
  await expect(button).toContainText("مسندة إليّ");

  const mineFetches = () => inboxUrls.filter((search) => search.includes("assignee_user_id")).length;
  await button.click();
  await page.getByTestId(`assign-to-${MONA}`).click();
  await expect(button).toContainText("مسندة إلى منى سامي");
  await expect(page.getByTestId("chat-row")).toHaveCount(1); // Omar leaves the mine list at once
  const before = mineFetches();

  // Wait for the 15s poll (or a realtime tick) to fetch the mine view again:
  // its server answer no longer contains Omar at all.
  await expect.poll(mineFetches, { timeout: 25_000 }).toBeGreaterThan(before);
  await page.waitForTimeout(700);
  await expect(page.getByTestId("chat-row")).toHaveCount(1);
  await expect(page.getByTestId("chat-row").first()).toContainText("Sara");
  // Omar is still open — the replacement narrowed the list, not the pane.
  await expect(button).toContainText("مسندة إلى منى سامي");
  await expect(page.getByTestId("header-name")).toHaveText("Omar");
});

test("the poll refreshes the open chat a colleague reassigned outside the filter", async ({ page }) => {
  test.setTimeout(60_000);
  const rows = makeRows();
  rows[0].assignee_user_id = MONA; // Sara, the open one, belongs to a colleague
  rows[1].assignee_user_id = ME; // Omar is mine
  const { inboxUrls } = await boot(page, { rows });
  const button = page.getByTestId("assignment-button");

  await page.getByTestId("chat-row").filter({ hasText: "Sara" }).click();
  await expect(button).toContainText("مسندة إلى منى سامي");
  await page.getByTestId("tab-mine").click();
  await expect(page.getByTestId("chat-row")).toHaveCount(1);
  await page.waitForTimeout(700);
  await expect(button).toContainText("مسندة إلى منى سامي");

  // A colleague unassigns Sara on the server. She stays outside the mine
  // filter, so the list answer never carries her row again — the poll's
  // one-row read-back is what must move the header, without swapping the
  // open conversation.
  rows[0].assignee_user_id = null;
  const readBacks = () => inboxUrls.filter((search) => search.includes("conversation_id=")).length;
  const before = readBacks();
  await expect.poll(readBacks, { timeout: 25_000 }).toBeGreaterThan(before);
  await expect(button).toContainText("غير مسندة");
  await expect(page.getByTestId("header-name")).toHaveText("Sara");
  await expect(page.getByTestId("chat-row")).toHaveCount(1);
});
