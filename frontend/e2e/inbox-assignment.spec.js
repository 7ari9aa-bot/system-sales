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

async function boot(page, { failAssign = false } = {}) {
  const rows = makeRows();
  const calls = [];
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
  return { rows, calls };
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
