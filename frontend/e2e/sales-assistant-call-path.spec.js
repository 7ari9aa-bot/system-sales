import { expect, test } from "@playwright/test";

// The call path, end to end: the button opens a session, the socket opens with a one-use ticket,
// what the server heard and answered shows up on the call screen while the call runs, the thread
// the session owns is adopted by the page and reaches the sidebar, and ending the call leaves no
// trace on the next one. Only HTTP, the socket and the browser's audio stack are faked.
//
// This is the seam that broke twice: the session owned a thread the page never adopted (the
// transcript was written into a conversation nobody could open), and the composer carried the
// `threadId` prop twice so a revert silently pointed the call at the wrong thread. The duplicate
// prop is held by `react/jsx-no-duplicate-props` in eslint.config.js; the adoption is held here.

const DESKTOP = { width: 1366, height: 800 };
const OPEN_THREAD = {
  id: "11111111-1111-4111-8111-111111111111",
  title: "محادثة مفتوحة",
  status: "active",
  context: {},
  created_at: "2026-11-30T10:00:00Z",
  updated_at: "2026-11-30T10:05:00Z",
  last_message_at: "2026-11-30T10:05:00Z",
};
const CALL_THREAD = {
  id: "22222222-2222-4222-8222-222222222222",
  title: "مكالمة صوتية جديدة",
  status: "active",
  context: {},
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:05:00Z",
  last_message_at: "2026-12-01T10:05:00Z",
};

/** A stand-in for the sales-chat API and the voice socket. `state` is what the test asserts on. */
async function mockCallDay(page, { withThread = false } = {}) {
  const state = {
    sessions: [],
    tickets: [],
    sent: [],
    interrupts: [],
    threadLists: 0,
    messageLists: [],
    lines: [],
  };
  let threads = withThread ? [OPEN_THREAD] : [];
  let sessionCount = 0;

  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: "http://127.0.0.1:4173" }]);
  await page.addInitScript(() => localStorage.setItem("salesos.lang", "ar"));

  // The socket the page opens for a session. The server side of it is the test's.
  await page.routeWebSocket(/\/api\/v1\/voice\/sessions\/[^/]+\/stream/, (ws) => {
    state.lines.push("open");
    // The real server proves readiness with call_ready once the call
    // factory returns; socket-open alone no longer says LIVE.
    ws.send(JSON.stringify({ type: "call_ready" }));
    ws.onMessage((message) => {
      // The microphone sends PCM16 forever; only the JSON control frames matter here.
      if (typeof message !== "string") return;
      try {
        state.sent.push(JSON.parse(message));
      } catch {
        state.sent.push(message);
      }
    });
    // Everything the test needs to say to the page goes through this handle.
    globalThis.__callSocket = ws;
  });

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
      state.threadLists += 1;
      return route.fulfill({ json: threads });
    }
    const messages = path.match(/^\/ai\/sales-chat\/threads\/([^/]+)\/messages$/);
    if (messages && req.method() === "GET") {
      state.messageLists.push(messages[1]);
      // The server writes the spoken turns into the thread the session owns.
      const rows =
        messages[1] === CALL_THREAD.id
          ? [
              {
                id: "m-call-2",
                thread_id: CALL_THREAD.id,
                sequence_no: 2,
                role: "assistant",
                status: "completed",
                content: "بعت ١٤ قميص الشهر ده.",
                structured_content: null,
                run_id: null,
                analysis_id: null,
                error_code: null,
                created_at: "2026-12-01T10:05:00Z",
              },
              {
                id: "m-call-1",
                thread_id: CALL_THREAD.id,
                sequence_no: 1,
                role: "user",
                status: "completed",
                content: "كام قميص بعت الشهر ده؟",
                structured_content: null,
                run_id: null,
                analysis_id: null,
                error_code: null,
                created_at: "2026-12-01T10:04:00Z",
              },
            ]
          : [];
      return route.fulfill({ json: rows });
    }
    if (path === "/voice/sessions" && req.method() === "POST") {
      const body = req.postDataJSON() ?? {};
      sessionCount += 1;
      const threadId = body.thread_id ?? CALL_THREAD.id;
      if (!body.thread_id) threads = [CALL_THREAD, ...threads];
      // `thread_id` here is what the page ASKED for; `owned_thread_id` is what the server chose.
      state.sessions.push({ ...body, session_id: `sess-${sessionCount}`, owned_thread_id: threadId });
      // The real response carries both ids: the session, and the conversation it owns.
      return route.fulfill({
        status: 201,
        json: { session_id: `sess-${sessionCount}`, thread_id: threadId, state: "created" },
      });
    }
    const ticket = path.match(/^\/voice\/sessions\/([^/]+)\/stream-ticket$/);
    if (ticket && req.method() === "POST") {
      state.tickets.push(ticket[1]);
      return route.fulfill({
        json: { ticket: "one-use", path: `/voice/sessions/${ticket[1]}/stream` },
      });
    }
    return route.fulfill({ json: [] });
  });

  return { state, say: (frame) => globalThis.__callSocket.send(JSON.stringify(frame)) };
}

async function open(page, options = {}) {
  await page.setViewportSize(DESKTOP);
  const day = await mockCallDay(page, options);
  await page.goto("/sales-assistant");
  await page.waitForLoadState("networkidle");
  return day;
}

/** A live call: press the button and wait until the screen says the socket is open. */
async function startCall(page, day) {
  await page.getByTestId("assistant-call").click();
  await expect(page.getByTestId("voice-screen")).toBeVisible();
  await expect.poll(() => day.state.lines.length).toBe(1);
  await expect(page.getByTestId("voice-screen-state")).toContainText("تتحدث");
}

test("a call from the empty screen owns a thread, and the page and the sidebar adopt it", async ({ page }) => {
  const day = await open(page, { withThread: false });
  const threadsBefore = day.state.threadLists;

  await startCall(page, day);

  // The session was opened for this tab with no thread, so the server picks the conversation.
  expect(day.state.sessions[0].channel).toBe("web_voice");
  expect(day.state.sessions[0].thread_id).toBeUndefined();
  expect(day.state.sessions[0].client_key).toBeTruthy();

  // A one-use ticket for that session, and the socket asked for it.
  expect(day.state.tickets).toEqual(["sess-1"]);

  // The page moved onto the thread the session returned: it re-read the thread list and the
  // messages of THAT thread, not of an empty screen.
  await expect.poll(() => day.state.threadLists).toBeGreaterThan(threadsBefore);
  await expect.poll(() => day.state.messageLists).toContain(CALL_THREAD.id);
  await expect(page.getByText(CALL_THREAD.title, { exact: true }).first()).toBeVisible();
});

test("what the server heard and answered shows on the call screen while the call runs", async ({ page }) => {
  const day = await open(page);
  await startCall(page, day);

  day.say({ type: "transcript", role: "user", text: "كام قميص بعت الشهر ده؟" });
  await expect(page.getByTestId("voice-screen-line-user")).toHaveText("كام قميص بعت الشهر ده؟");

  day.say({ type: "transcript", role: "assistant", text: "بعت ١٤ قميص الشهر ده." });
  await expect(page.getByTestId("voice-screen-line-assistant")).toHaveText("بعت ١٤ قميص الشهر ده.");

  // A frame that is not a transcript is not guessed at: no line, no crash.
  day.say({ type: "ping", role: "user", text: "مش كلام" });
  day.say({ type: "transcript", role: "nobody", text: "دور غريب" });
  await expect(page.getByTestId("voice-screen-transcript").getByRole("listitem")).toHaveCount(2);
});

test("a call started inside an open thread continues that thread instead of opening a new one", async ({ page }) => {
  const day = await open(page, { withThread: true });
  await page.getByText(OPEN_THREAD.title, { exact: true }).first().click();

  await startCall(page, day);

  // The open thread travelled with the session request, so the spoken turns land where the owner
  // is looking instead of in a second conversation he never sees.
  expect(day.state.sessions[0].thread_id).toBe(OPEN_THREAD.id);
  expect(day.state.sessions[0].client_key).toBeTruthy();
  // No new thread appeared in the list.
  await expect(page.getByText(CALL_THREAD.title, { exact: true })).toHaveCount(0);
});

test("the interrupt button tells the live socket to drop the rest of the answer", async ({ page }) => {
  const day = await open(page);
  await startCall(page, day);

  // The composer sits behind the call screen, so the button that is actually reachable is the
  // one on the screen itself.
  await page.getByTestId("voice-screen-interrupt").click();
  await expect.poll(() => day.state.sent.filter((m) => m?.type === "interrupt").length).toBe(1);
  // Barge-in keeps the call open: the caller is still talking.
  await expect(page.getByTestId("voice-screen")).toBeVisible();
});

test("ending a call clears the screen and the next call starts with no old lines", async ({ page }) => {
  const day = await open(page);
  await startCall(page, day);
  day.say({ type: "transcript", role: "assistant", text: "بعت ١٤ قميص الشهر ده." });
  await expect(page.getByTestId("voice-screen-line-assistant")).toBeVisible();

  await page.getByTestId("voice-screen-close").click();
  await expect(page.getByTestId("voice-screen")).toBeHidden();

  // A second call: a fresh screen, and nothing from the first call leaks into it.
  await page.getByTestId("assistant-call").click();
  await expect(page.getByTestId("voice-screen")).toBeVisible();
  await expect(page.getByTestId("voice-screen-transcript")).toHaveCount(0);
});

test("the spoken turns reach the thread on screen once the call ends", async ({ page }) => {
  const day = await open(page);
  await startCall(page, day);

  await page.getByTestId("voice-screen-close").click();
  await expect(page.getByTestId("voice-screen")).toBeHidden();

  // The page re-reads the thread the session wrote into, so the conversation the owner just had
  // is in the chat behind the call screen instead of only in the database.
  await expect.poll(() => day.state.messageLists.filter((id) => id === CALL_THREAD.id).length).toBeGreaterThan(0);
  await expect(page.getByText("بعت ١٤ قميص الشهر ده.").first()).toBeVisible();
});

test("a socket that drops without a hang-up reopens the same call with a new ticket", async ({ page }) => {
  const day = await open(page);
  await startCall(page, day);
  const sessionId = day.state.sessions[0].session_id;

  // The server side of the socket goes away: no close frame from the page, no hang-up. This is a
  // phone that changed networks, not a caller who ended the call.
  // The handle lives in the test process (the fake server), not in the page: closing it is the
  // server side of the socket going away.
  globalThis.__callSocket.close();

  // The page asks for a fresh one-use ticket for the SAME session and opens a second socket: a
  // reconnect that opened a new session would lose the transcript and the thread behind it.
  await expect.poll(() => day.state.tickets.length, { timeout: 8000 }).toBe(2);
  expect(day.state.tickets).toEqual([sessionId, sessionId]);
  expect(day.state.sessions).toHaveLength(1);
  await expect.poll(() => day.state.lines.length, { timeout: 8000 }).toBe(2);

  // The screen is still the same call, not an error and not a new one.
  await expect(page.getByTestId("voice-screen")).toBeVisible();
  await expect(page.getByTestId("voice-screen-state")).toContainText("تتحدث");
});

test("the call screen owns the whole viewport and the page underneath stops scrolling", async ({ page }) => {
  test.setTimeout(90_000);
  const day = await open(page);
  await startCall(page, day);

  const screen = page.getByTestId("voice-screen");
  const box = await screen.boundingBox();
  const viewport = page.viewportSize();

  // Full screen means the screen's own box is the viewport, not the composer's box. The old bug
  // rendered it inside the composer, so this box was a strip at the bottom of the conversation.
  expect(box.x).toBe(0);
  expect(box.y).toBe(0);
  expect(Math.abs(box.width - viewport.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(box.height - viewport.height)).toBeLessThanOrEqual(1);

  // The orb itself must fill that box. It was rendered as a strip at the top of the screen
  // because its host carried `relative` next to the caller's `absolute inset-0`, so the
  // canvas fell into normal flow at its default height and the rest of the screen stayed empty.
  const stage = await page.getByTestId("voice-stage").boundingBox();
  expect(Math.abs(stage.width - viewport.width)).toBeLessThanOrEqual(1);
  expect(Math.abs(stage.height - viewport.height)).toBeLessThanOrEqual(1);
  expect(stage.y).toBe(0);

  // The orb is drawn by the scene at the anchor box, so the anchor is what has to be a real
  // size in the middle of the screen instead of the 300px canvas strip that used to appear.
  const anchor = await page.getByTestId("voice-stage-anchor").boundingBox();
  expect(anchor.width).toBeGreaterThan(viewport.width * 0.3);
  expect(anchor.width).toBeLessThan(viewport.width * 0.6);
  // The orb sits a little below the middle of the screen, and its box stays inside the viewport
  // so it is never half cut off at the top or bottom.
  const anchorCentre = anchor.y + anchor.height / 2;
  expect(anchorCentre).toBeGreaterThan(viewport.height * 0.45);
  expect(anchorCentre).toBeLessThan(viewport.height * 0.75);
  expect(anchor.y).toBeGreaterThanOrEqual(0);
  expect(anchor.y + anchor.height).toBeLessThanOrEqual(viewport.height);

  // It is mounted on body itself, so no ancestor transform can clip it again.
  expect(await screen.evaluate((node) => node.parentElement === document.body)).toBe(true);

  // And the page underneath cannot be scrolled while the call is up.
  expect(await page.evaluate(() => document.documentElement.style.overflow)).toBe("hidden");

  await page.getByTestId("voice-screen-close").click();
  await expect(screen).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.style.overflow)).not.toBe("hidden");
});
