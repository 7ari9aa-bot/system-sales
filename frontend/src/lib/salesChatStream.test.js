import { describe, expect, it, vi } from "vitest";

import { readFrames, streamSalesChatMessage } from "./salesChatStream";

function sseResponse(frames, { type = "text/event-stream" } = {}) {
  const body = frames
    .map(({ event, data }) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
  const encoder = new TextEncoder();
  const chunks = body.match(/[\s\S]{1,20}/g) ?? [""];
  let i = 0;
  return {
    ok: true,
    headers: { get: () => type },
    body: {
      getReader: () => ({
        read: async () =>
          i < chunks.length ? { value: encoder.encode(chunks[i++]), done: false } : { done: true },
        releaseLock: () => {},
      }),
    },
  };
}

describe("readFrames", () => {
  it("يفك الإطارات الكاملة ويسيب الجزء الناقص للقراءة الجاية", () => {
    const { frames, rest } = readFrames('event: delta\ndata: {"text":"أ"}\n\nevent: del');
    expect(frames).toEqual([{ event: "delta", data: { text: "أ" } }]);
    expect(rest).toBe("event: del");
  });

  it("يتجاهل إطار مش JSON بدل ما يوقف القراءة", () => {
    const { frames } = readFrames("event: delta\ndata: <html>\n\n");
    expect(frames).toEqual([]);
  });
});

describe("streamSalesChatMessage", () => {
  it("يسلّم الحروف واحدة واحدة والنص المخزّن في الآخر", async () => {
    const onDelta = vi.fn();
    const onDone = vi.fn();
    const fetchImpl = vi.fn(async () =>
      sseResponse([
        { event: "delta", data: { text: "أعلى صنف " } },
        { event: "delta", data: { text: "TSHIRT-M" } },
        { event: "done", data: { id: "m1", content: "أعلى صنف TSHIRT-M بـ6,487.06" } },
      ]),
    );

    const out = await streamSalesChatMessage({
      threadId: "t1",
      content: "أعلى صنف؟",
      idempotencyKey: "k1",
      onDelta,
      onDone,
      fetchImpl,
    });

    expect(out.streamed).toBe(true);
    expect(onDelta.mock.calls.map((c) => c[0])).toEqual(["أعلى صنف ", "TSHIRT-M"]);
    expect(onDone).toHaveBeenCalledWith({ id: "m1", content: "أعلى صنف TSHIRT-M بـ6,487.06" });
    expect(fetchImpl.mock.calls[0][1].credentials).toBe("include");
  });

  it("يبلّغ إن الرد مخزّن ومصحّح مختلف عن المسودة اللي اتعرضت", async () => {
    const seen = [];
    const out = await streamSalesChatMessage({
      threadId: "t1",
      content: "الصافي؟",
      idempotencyKey: "k2",
      onDelta: (t) => seen.push(t),
      fetchImpl: async () =>
        sseResponse([
          { event: "delta", data: { text: "الصافي 13,501.06" } },
          { event: "done", data: { id: "m2", content: "الصافي 11,424.64" } },
        ]),
    });

    expect(seen.join("")).not.toBe(out.message.content);
    expect(out.message.content).toBe("الصافي 11,424.64");
  });

  it("يرجّع streamed=false لو السيرفر رد JSON عادي، فالمتصل يكمّل بالمسار العادي", async () => {
    const out = await streamSalesChatMessage({
      threadId: "t1",
      content: "؟",
      idempotencyKey: "k3",
      fetchImpl: async () => ({
        ok: true,
        headers: { get: () => "application/json" },
        body: null,
      }),
    });

    expect(out.streamed).toBe(false);
  });

  it("يوصل إطار الخطأ للمتصل بدل نهاية صامتة", async () => {
    const out = await streamSalesChatMessage({
      threadId: "t1",
      content: "؟",
      idempotencyKey: "k4",
      fetchImpl: async () => sseResponse([{ event: "error", data: { detail: "RuntimeError" } }]),
    });

    expect(out.streamed).toBe(true);
    expect(out.message).toBeNull();
    expect(out.failure).toEqual({ detail: "RuntimeError" });
  });
});
