/** قراءة رد المساعد وهو بيتكتب (SSE) — نفس اللي بيحصل في ChatGPT/Intercom.
 *
 *  السبب المقاس على fihrist.world: الرد خلص عند 4.2 ث لكن الشخص شافه عند 6.3 ث،
 *  لأن مفيش حاجة بتخرج من السيرفر غير لما الرد كله يوصل ويتحقق ويتسجل. OpenAI
 *  latency guide (developers.openai.com/api/docs/guides/latency-optimization) بتقول
 *  البثّ مش بيقصّر الرد، هو بينقل اللي القارئ مستنيه لأول توكن — 1.76 ث عندنا.
 *
 *  قاعدة الأمان اللي الملف ده بيحترمها: النص المعروض وقت البثّ **مسودة**، والرسالة
 *  المخزّنة في إطار `done` هي الحقيقة. لو بوابة الأرقام رفضت رقم في المسودة،
 *  الاستدعاء بيستبدل اللي على الشاشة بالنص المخزّن بدل ما يسيبه.
 */
import { apiUrl } from "./api";

function csrfToken() {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

function scopeHeaders() {
  try {
    const workspaceId = window.localStorage.getItem("fihrist:workspace-id");
    const locationId = window.localStorage.getItem("fihrist:location-id");
    return {
      ...(workspaceId ? { "X-Workspace-Id": workspaceId } : {}),
      ...(locationId ? { "X-Location-Id": locationId } : {}),
    };
  } catch {
    return {};
  }
}

/** يفك إطارات SSE من نص تراكمي ويرجّع الإطارات الكاملة + الباقي غير المكتمل. */
export function readFrames(buffer) {
  const frames = [];
  let rest = buffer;
  let cut = rest.indexOf("\n\n");
  while (cut !== -1) {
    const block = rest.slice(0, cut);
    rest = rest.slice(cut + 2);
    let event = "message";
    let data = "";
    for (const line of block.split("\n")) {
      if (line.startsWith("event: ")) event = line.slice(7).trim();
      else if (line.startsWith("data: ")) data += line.slice(6);
    }
    if (data) {
      let parsed = null;
      try {
        parsed = JSON.parse(data);
      } catch {
        parsed = null; // إطار مش JSON ما يتعرضش ولا يوقف القراءة
      }
      if (parsed !== null) frames.push({ event, data: parsed });
    }
    cut = rest.indexOf("\n\n");
  }
  return { frames, rest };
}

/**
 * يبعت السؤال ويقرا الحروف وهو نازلة.
 *
 * onDelta(text) بتتنادى مع كل جزء، وonDone(message) مرة واحدة بالرسالة المخزّنة.
 * لو السيرفر ما بيدعمش البثّ (بروكسي بيبلع الـstream، أو رد JSON عادي)، بيرجع
 * `{ streamed: false }` وبيسيب للمتصل إنه يكمّل بالمسار العادي بدل ما الشاشة تفضل
 * معلّقة للأبد.
 */
export async function streamSalesChatMessage({
  threadId,
  content,
  idempotencyKey,
  photoId,
  currentPath,
  onDelta,
  onDone,
  signal,
  fetchImpl,
}) {
  const doFetch = fetchImpl ?? fetch;
  const response = await doFetch(apiUrl(`/ai/sales-chat/threads/${threadId}/messages/stream`), {
    method: "POST",
    credentials: "include",
    signal,
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      ...(csrfToken() ? { "X-CSRF-Token": csrfToken() } : {}),
      ...scopeHeaders(),
    },
    body: JSON.stringify({ content, idempotency_key: idempotencyKey, ...(photoId ? { photo_id: photoId } : {}), ...(currentPath ? { current_path: currentPath } : {}) }),
  });

  const type = response.headers?.get?.("content-type") ?? "";
  if (!response.ok || !type.includes("text/event-stream") || !response.body) {
    return { streamed: false, response };
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let message = null;
  let failure = null;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { frames, rest } = readFrames(buffer);
      buffer = rest;
      for (const frame of frames) {
        if (frame.event === "delta" && typeof frame.data?.text === "string") {
          // validated=false on deltas: the draft has not passed the
          // numbers gate yet — the caller shows the draft affordance.
          onDelta?.(frame.data.text, frame.data.validated === true);
        } else if (frame.event === "done") {
          message = frame.data;
        } else if (frame.event === "error") {
          failure = frame.data;
        }
      }
    }
  } finally {
    try {
      reader.releaseLock?.();
    } catch {
      /* the stream is already gone; nothing to release */
    }
  }

  if (message) onDone?.(message);
  return { streamed: true, message, failure };
}
