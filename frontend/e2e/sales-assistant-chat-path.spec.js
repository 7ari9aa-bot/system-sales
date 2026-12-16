import { expect, test } from "@playwright/test";

// The chat path, end to end. The call path has had a spec since it broke twice; the chat had none,
// which is where the three questions an owner actually asks live: did my question go, did an
// answer come back, and when the model fails does the screen say so or just sit there thinking.
//
// Three things are held here:
//   1. a question in an open thread posts once and both turns reach the screen;
//   2. a retry after a failure resends the SAME idempotency key, so the server records one
//      question and not two (the key used to be Date.now(), which made every retry a new question);
//   3. a failed run shows a readable error with a retry, and a refused send hands the text back
//      instead of leaving the composer spinning forever.
//
// Only the API is faked. The page, the composer, the message list and the dictionary are real.

const DESKTOP = { width: 1366, height: 800 };
const THREAD = {
  id: "33333333-3333-4333-8333-333333333333",
  title: "مبيعات الشهر",
  status: "active",
  context: {},
  created_at: "2026-11-30T10:00:00Z",
  updated_at: "2026-12-01T10:05:00Z",
  last_message_at: "2026-12-01T10:05:00Z",
};
const QUESTION = "كام قميص بعت الشهر ده؟";
const ANSWER = "بعت ١٤ قميص الشهر ده.";

function row({ id, seq, role, content, status = "completed", error_code = null }) {
  return {
    id,
    thread_id: THREAD.id,
    sequence_no: seq,
    role,
    status,
    content,
    structured_content: null,
    run_id: null,
    analysis_id: null,
    error_code,
    created_at: "2026-12-01T10:05:00Z",
  };
}

/**
 * A stand-in for the sales-chat API.
 *
 * `state.sends` keeps every POST body, so a test can compare idempotency keys across attempts;
 * `state.rows` is what the message list returns on the next read.
 */
async function mockChatDay(page, { rows = [] } = {}) {
  const state = { sends: [], rows: [...rows], retries: [], reads: 0, failSends: 0 };

  await page.context().addCookies([
    { name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" },
  ]);
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));

  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/v1", "");

    if (path === "/auth/me") {
      return route.fulfill({
        json: {
          id: "u",
          email: "ui@example.com",
          full_name: "Merchant",
          is_active: true,
          tenants: [{ id: "tenant", name: "Shop", role_code: "owner" }],
        },
      });
    }
    if (path === "/ai/sales-chat/threads" && req.method() === "GET") {
      return route.fulfill({ json: [THREAD] });
    }

    const send = path.match(/^\/ai\/sales-chat\/threads\/([^/]+)\/messages$/);
    if (send && req.method() === "POST") {
      state.sends.push(req.postDataJSON() ?? {});
      if (state.failSends > 0) {
        state.failSends -= 1;
        return route.fulfill({ status: 500, json: { detail: "upstream" } });
      }
      const body = req.postDataJSON() ?? {};
      // The server's own idempotency: the same key never writes the question twice.
      const already = state.rows.some((r) => r.role === "user" && r.content === body.content);
      if (!already) {
        // The real turn writes the question and, a moment later, the answer; the page re-reads the
        // thread when the send settles, so both turns arrive on one read.
        state.rows = [
          ...state.rows,
          row({ id: "m-user", seq: 1, role: "user", content: body.content }),
          row({ id: "m-answer", seq: 2, role: "assistant", content: ANSWER }),
        ];
      }
      return route.fulfill({
        status: 201,
        json: { message_id: "m-user", status: "queued", duplicate: already },
      });
    }

    if (send && req.method() === "GET") {
      state.reads += 1;
      return route.fulfill({ json: state.rows });
    }

    const retry = path.match(/^\/ai\/sales-chat\/threads\/([^/]+)\/messages\/([^/]+)\/retry$/);
    if (retry && req.method() === "POST") {
      state.retries.push(retry[2]);
      state.rows = state.rows.map((r) =>
        r.id === retry[2] ? { ...r, status: "completed", error_code: null } : r,
      );
      return route.fulfill({ json: { status: "queued" } });
    }

    return route.fulfill({ json: [] });
  });

  return state;
}

async function open(page, options = {}) {
  await page.setViewportSize(DESKTOP);
  const state = await mockChatDay(page, options);
  await page.goto("/sales-assistant");
  await page.waitForLoadState("networkidle");
  // Open the existing conversation, so the test is about the chat and not about creating a thread.
  await page.getByText(THREAD.title, { exact: true }).first().click();
  await expect(field(page)).toBeVisible();
  return state;
}

/** The textarea inside the composer card; the testid sits on the card around it. */
const field = (page) => page.getByTestId("assistant-composer-field").locator("textarea");

async function ask(page, text) {
  await field(page).fill(text);
  await page.getByTestId("assistant-send").click();
}

test("a question in a thread posts once and both turns reach the screen", async ({ page }) => {
  const state = await open(page);

  await ask(page, QUESTION);

  await expect.poll(() => state.sends.length).toBe(1);
  expect(state.sends[0].content).toBe(QUESTION);
  expect(state.sends[0].idempotency_key).toBeTruthy();

  // The answer reaches the screen without a reload: the send settling re-reads the thread.
  await expect(page.getByTestId("assistant-message").last()).toContainText(ANSWER);
  await expect(page.getByTestId("user-message").filter({ hasText: QUESTION })).toHaveCount(1);
});

test("a retry after a refused send reuses the same idempotency key", async ({ page }) => {
  const state = await open(page);
  state.failSends = 1;

  await ask(page, QUESTION);

  // The refusal is shown and the text comes back: the owner is never left guessing.
  await expect(page.getByTestId("assistant-send-error")).toBeVisible();
  await expect(field(page)).toHaveValue(QUESTION);

  await page.getByTestId("assistant-send").click();

  await expect.poll(() => state.sends.length).toBe(2);
  // The whole point: same question, same key, so the server records one question and not two.
  expect(state.sends[1].idempotency_key).toBe(state.sends[0].idempotency_key);
  await expect(page.getByTestId("assistant-send-error")).toHaveCount(0);
  await expect(page.getByTestId("user-message").filter({ hasText: QUESTION })).toHaveCount(1);
});

test("a failed run shows a readable error and a retry, not a screen that keeps thinking", async ({
  page,
}) => {
  await open(page, {
    rows: [
      row({ id: "m-user", seq: 1, role: "user", content: QUESTION }),
      row({
        id: "m-failed",
        seq: 2,
        role: "assistant",
        content: "",
        status: "failed",
        error_code: "provider_unavailable",
      }),
    ],
  });

  const failed = page.getByTestId("assistant-message").last();
  // The owner reads a plain فصحى line, never the raw provider error code.
  await expect(failed.getByTestId("assistant-turn-error")).toHaveText(
    "تعذّر إكمال هذا الرد — حاول مرة أخرى.",
  );
  await expect(failed).not.toContainText("provider_unavailable");
  await expect(failed.getByRole("button", { name: "إعادة المحاولة" })).toBeVisible();
  // The thinking indicator belongs to a run in flight, and this run is over.
  await expect(page.getByTestId("assistant-pending")).toHaveCount(0);
  // The composer is usable again: a failure is not a lock.
  await expect(field(page)).toBeEnabled();
});

test("pressing retry asks the server to run that same message again", async ({ page }) => {
  const state = await open(page, {
    rows: [
      row({ id: "m-user", seq: 1, role: "user", content: QUESTION }),
      row({
        id: "m-failed",
        seq: 2,
        role: "assistant",
        content: "",
        status: "failed",
        error_code: "provider_unavailable",
      }),
    ],
  });

  await page.getByTestId("assistant-message").last().getByRole("button", { name: "إعادة المحاولة" }).click();

  await expect.poll(() => state.retries).toEqual(["m-failed"]);
  // No second question was created by retrying an answer.
  expect(state.sends).toHaveLength(0);
});
