import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import {
  MIC_ERROR_TEXT,
  STREAM_STATE,
  closeVoiceSession,
  createMicSource,
  openVoiceSession,
  parseTranscriptFrame,
  parsePlaybackStopFrame,
  parseCallReadyFrame,
  createPcmPlayer,
  PCM_REBUFFER_LEAD_SECONDS,
  describeStreamState,
  floatToPcm16,
  resampleTo,
  startBrowserCall,
  streamStateForClose,
  streamStateForStatus,
  websocketUrl,
  resolveWsOrigin,
  VOICE_WS_ORIGIN,
  wsOriginMissing,
  wsOriginWarning,
} from "./browserCall";

const SESSION = "11111111-1111-1111-1111-111111111111";

function fakeSocket() {
  const socket = {
    readyState: 1,
    sent: [],
    binaryType: "blob",
    closed: [],
    send: vi.fn(function send(chunk) {
      socket.sent.push(chunk);
    }),
    close: vi.fn(function close(code) {
      socket.closed.push(code);
      socket.readyState = 3;
    }),
    onmessage: null,
    onclose: null,
  };
  let handler = null;
  Object.defineProperty(socket, "onmessage", {
    get: () => handler,
    set: (fn) => {
      handler = fn;
      // The server's readiness word, as production sends it.
      queueMicrotask(() => handler?.({ data: JSON.stringify({ type: "call_ready" }) }));
    },
  });
  return socket;
}

function fakeMic() {
  const mic = {
    start: vi.fn(async (onChunk) => {
      mic.onChunk = onChunk;
    }),
    stop: vi.fn(),
  };
  return mic;
}

function fakePlayer() {
  return {
    play: vi.fn(),
    stop: vi.fn(),
    flush: vi.fn(),
    prime: vi.fn(async () => {}),
    resume: vi.fn(async () => {}),
    isSuspended: () => false,
  };
}

const ticketOk = async () => ({ ticket: "the-ticket", path: `/api/v1/voice/sessions/${SESSION}/stream` });

describe("browserCall helpers", () => {
  it("maps each server refusal to its own state", () => {
    expect(streamStateForStatus(409)).toBe(STREAM_STATE.REFUSED);
    expect(streamStateForStatus(404)).toBe(STREAM_STATE.NOT_FOUND);
    expect(streamStateForStatus(503)).toBe(STREAM_STATE.UNAVAILABLE);
    expect(streamStateForStatus(500)).toBe(STREAM_STATE.FAILED);
    expect(streamStateForClose(1008)).toBe(STREAM_STATE.REFUSED);
    expect(streamStateForClose(1011)).toBe(STREAM_STATE.UNAVAILABLE);
    expect(streamStateForClose(1000)).toBe(STREAM_STATE.CLOSED);
    expect(describeStreamState(STREAM_STATE.REFUSED)).toContain("الصوت المباشر");
  });

  it("talks to the same origin as the API, over ws", () => {
    expect(websocketUrl("/api/v1/voice/sessions/x/stream", () => "https://api.example.com/api/v1/voice/sessions/x/stream"))
      .toBe("wss://api.example.com/api/v1/voice/sessions/x/stream");
  });

  it("stays on the page's own host while developing locally", () => {
    // المطوّر اللي شغّال على localhost كان صوته بيروح لمخدم الإنتاج البعيد.
    expect(resolveWsOrigin({}, { hostname: "localhost" })).toBe("");
    expect(resolveWsOrigin({}, { hostname: "127.0.0.1" })).toBe("");
    expect(
      websocketUrl("/api/v1/voice/sessions/x/stream", (p) => p, resolveWsOrigin({}, { hostname: "localhost" })),
    ).toBe("/api/v1/voice/sessions/x/stream");
  });

  it("uses the configured origin when one is set, in every environment", () => {
    expect(resolveWsOrigin({ VITE_VOICE_WS_ORIGIN: "wss://voice.example.com/" }, { hostname: "localhost" }))
      .toBe("wss://voice.example.com");
    expect(
      resolveWsOrigin({ PROD: true, VITE_VOICE_WS_ORIGIN: "wss://voice.example.com" }, { hostname: "fihrist.world" }),
    ).toBe("wss://voice.example.com");
  });

  it("falls back to the page's own origin instead of a hardcoded deployment host", () => {
    // عنوان النشر المثبت في الكود كان بيبعت صوت أي بيئة تانية لنفس السيرفر القديم.
    expect(resolveWsOrigin({ PROD: true }, { hostname: "fihrist.world" })).toBe("");
    expect(wsOriginMissing({ PROD: true }, { hostname: "fihrist.world" })).toBe(true);
    expect(wsOriginMissing({ PROD: true, VITE_VOICE_WS_ORIGIN: "wss://voice.example.com" }, { hostname: "fihrist.world" }))
      .toBe(false);
    // البناء التطويري واللوكال ميهمهمش إعداد: أصل الصفحة هو الصح.
    expect(wsOriginMissing({}, { hostname: "fihrist.world" })).toBe(false);
    expect(wsOriginMissing({ PROD: true }, { hostname: "localhost" })).toBe(false);
  });

  it("says out loud when a production build has no socket origin", () => {
    expect(wsOriginWarning({ PROD: true }, { hostname: "fihrist.world" })).toContain("VITE_VOICE_WS_ORIGIN");
    expect(wsOriginWarning({ PROD: true, VITE_VOICE_WS_ORIGIN: "wss://voice.example.com" }, { hostname: "fihrist.world" }))
      .toBe("");
  });

  it("keeps no deployment host written into the module", () => {
    // حارس: أي wss:// مثبت في الملف معناه رجوع للعنوان المخمّن بدل الإعداد.
    const source = readFileSync(new URL("./browserCall.js", import.meta.url), "utf8");
    expect(source).not.toMatch(/wss:\/\//);
    expect(source).not.toMatch(/\.code\.run/);
  });

  it("opens the socket on the configured API host, because the site proxy drops the upgrade", () => {
    // الـAPI بيرجّع مسار نسبي على الإنتاج، والواجهة بتوكّله HTTP. الـwebsocket لازم يقابل
    // الـAPI نفسه وإلا الطلب يرجع 404 عادي (اللي حصل فعلاً على fihrist.world).
    expect(websocketUrl("/api/v1/voice/sessions/x/stream", (p) => p, "wss://api.example.com"))
      .toBe("wss://api.example.com/api/v1/voice/sessions/x/stream");
    // الافتراضي في الاختبارات (jsdom على localhost) فاضي بقصد.
    expect(VOICE_WS_ORIGIN).toBe("");
    const production = resolveWsOrigin(
      { PROD: true, VITE_VOICE_WS_ORIGIN: "wss://api.example.com/" },
      { hostname: "fihrist.world" },
    );
    expect(production).toBe("wss://api.example.com");
  });

  it("clamps instead of wrapping when a sample is out of range", () => {
    const pcm = floatToPcm16(new Float32Array([0, 1, -1, 2, -2]));
    expect(pcm[0]).toBe(0);
    expect(pcm[1]).toBe(32767);
    expect(pcm[2]).toBe(-32768);
    expect(pcm[3]).toBe(32767);
    expect(pcm[4]).toBe(-32768);
  });

  it("takes a 48k buffer down to 24k", () => {
    const input = new Float32Array(4800);
    expect(resampleTo(input, 48000, 24000)).toHaveLength(2400);
    expect(resampleTo(input, 24000, 24000)).toBe(input);
  });

  it("averages instead of nearest-neighbour, so HF noise does not alias into speech", () => {
    // Alternating +1/-1 is energy above the 24k Nyquist: nearest
    // neighbour kept it at full amplitude, area averaging cancels it.
    const input = new Float32Array([1, -1, 1, -1, 1, -1, 1, -1]);
    expect(Array.from(resampleTo(input, 48000, 24000))).toEqual([0, 0, 0, 0]);
  });
});

describe("openVoiceSession", () => {
  it("sends the caller's client key so a re-press resumes the same session", async () => {
    const apiFn = vi.fn(async () => ({ session_id: "sess-9" }));

    const opened = await openVoiceSession({ apiFn, clientKey: "screen-key" });

    expect(opened.sessionId).toBe("sess-9");
    expect(apiFn.mock.calls[0][0]).toBe("/voice/sessions");
    expect(apiFn.mock.calls[0][1].body).toEqual({ channel: "web_voice", client_key: "screen-key" });
  });

  it("names the open conversation so the call joins it instead of opening a second one", async () => {
    const apiFn = vi.fn(async () => ({ session_id: "sess-11" }));

    await openVoiceSession({ apiFn, clientKey: "screen-key", threadId: "thread-7" });

    // نفس المحادثة اللي بيتكتب فيها: الكلام مايبدأش محادثة جديدة
    expect(apiFn.mock.calls[0][1].body).toEqual({
      channel: "web_voice",
      client_key: "screen-key",
      thread_id: "thread-7",
    });
  });

  it("sends no thread field when the screen has no conversation yet", async () => {
    const apiFn = vi.fn(async () => ({ session_id: "sess-12" }));

    await openVoiceSession({ apiFn, clientKey: "screen-key", threadId: null });

    expect(apiFn.mock.calls[0][1].body).toEqual({ channel: "web_voice", client_key: "screen-key" });
  });

  it("still opens a session when no key is supplied", async () => {
    const apiFn = vi.fn(async () => ({ id: "sess-10" }));

    await openVoiceSession({ apiFn });

    expect(apiFn.mock.calls[0][1].body.client_key).toBeTruthy();
  });
});

describe("startBrowserCall", () => {
  it("interrupt stops the speaker and tells the server, without ending the call", async () => {
    const socket = fakeSocket();
    const mic = fakeMic();
    const player = fakePlayer();

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => mic,
      playerFactory: () => player,
    });

    call.interrupt();

    // The speaker goes quiet immediately (flush keeps the context for
    // the next answer), and the frame the server reads as barge-in is
    // a text control frame, never audio.
    expect(player.flush).toHaveBeenCalledTimes(1);
    expect(socket.sent).toContain(JSON.stringify({ type: "interrupt" }));
    expect(socket.close).not.toHaveBeenCalled();
    expect(mic.stop).not.toHaveBeenCalled();
  });

  it("a call that never opened ignores an interrupt instead of throwing", async () => {
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: async () => {
        throw Object.assign(new Error("nope"), { status: 503 });
      },
      wsFactory: async () => fakeSocket(),
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
    });

    expect(() => call.interrupt()).not.toThrow();
  });

  it("mute holds mic audio in the browser without ending the call", async () => {
    const socket = fakeSocket();
    const mic = fakeMic();
    const player = fakePlayer();

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => mic,
      playerFactory: () => player,
    });

    expect(call.muted).toBe(false);
    mic.onChunk(new ArrayBuffer(8));
    expect(socket.sent).toHaveLength(1);

    call.mute(true);
    expect(call.muted).toBe(true);
    mic.onChunk(new ArrayBuffer(8));
    expect(socket.sent).toHaveLength(1); // held back, not sent
    expect(mic.stop).not.toHaveBeenCalled();
    expect(socket.close).not.toHaveBeenCalled();

    call.mute(false);
    mic.onChunk(new ArrayBuffer(8));
    expect(socket.sent).toHaveLength(2);
  });

  it("sends mic audio and plays what comes back, then closes everything once", async () => {
    const socket = fakeSocket();
    const mic = fakeMic();
    const player = fakePlayer();
    const states = [];

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => mic,
      playerFactory: () => player,
      onState: (state) => states.push(state),
    });

    expect(states).toEqual([STREAM_STATE.OPENING, STREAM_STATE.LIVE]);

    mic.onChunk(new ArrayBuffer(8));
    expect(socket.sent).toHaveLength(1);

    const audio = new ArrayBuffer(16);
    socket.onmessage({ data: audio });
    expect(player.play).toHaveBeenCalledWith(audio);

    call.stop();
    call.stop();

    expect(mic.stop).toHaveBeenCalledTimes(1);
    expect(player.stop).toHaveBeenCalledTimes(1);
    expect(socket.closed).toEqual([1000]);
  });

  it("never opens the socket when the ticket is refused", async () => {
    const wsFactory = vi.fn();
    const micFactory = vi.fn();
    const states = [];
    const refused = Object.assign(new Error("refused"), { status: 409 });

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: async () => {
        throw refused;
      },
      wsFactory,
      micFactory,
      onState: (state) => states.push(state),
    });

    expect(call.state).toBe(STREAM_STATE.REFUSED);
    expect(wsFactory).not.toHaveBeenCalled();
    expect(micFactory).not.toHaveBeenCalled();
    expect(states.at(-1)).toBe(STREAM_STATE.REFUSED);
  });

  it("stops the mic when the server closes the socket with 1008", async () => {
    const socket = fakeSocket();
    const mic = fakeMic();
    const player = fakePlayer();
    const states = [];

    await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => mic,
      playerFactory: () => player,
      onState: (state) => states.push(state),
    });

    socket.onclose({ code: 1008 });

    expect(mic.stop).toHaveBeenCalledTimes(1);
    expect(player.stop).toHaveBeenCalledTimes(1);
    expect(states.at(-1)).toBe(STREAM_STATE.REFUSED);
  });

  it("never opens the voice socket when the mic is refused", async () => {
    // الشاشة كانت بتوصل "قناة الصوت: متصلة" والمايك لسه معلّق على نافذة الإذن، فالعميل بيدفع
    // جلسة صوتية لشخص مستحيل يسمعه. الترتيب بقى المايك الأول: مفيش مايك = مفيش سوكت خالص.
    const socket = fakeSocket();
    const wsFactory = vi.fn(async () => socket);
    const mic = {
      start: vi.fn(async () => {
        throw new Error("no microphone");
      }),
      stop: vi.fn(),
    };
    const player = fakePlayer();
    const onMicError = vi.fn();

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory,
      micFactory: () => mic,
      playerFactory: () => player,
      onMicError,
    });

    expect(call.state).toBe(STREAM_STATE.FAILED);
    expect(wsFactory).not.toHaveBeenCalled();
    expect(socket.closed).toEqual([]);
    expect(mic.stop).toHaveBeenCalledTimes(1);
    // The primed speaker context must not leak across denied attempts.
    expect(player.stop).toHaveBeenCalledTimes(1);
    expect(onMicError).toHaveBeenCalledWith({ code: "mic_failed" });
  });

  it("tells the caller WHY the mic failed, not just that the call failed", async () => {
    // Live 2026-12-06: a call with no mic ended silently — the state machine
    // knew the mic was the problem (onMicError) but the failure state carried
    // only the generic "could not open the mic or connect" line, and the
    // provider then wiped even that. The FAILED state must carry the
    // mic-specific instruction, so every surface (composer, circle, screen)
    // shows the reason and the next step instead of a generic failure.
    const onState = vi.fn();
    const denied = Object.assign(new Error("denied"), { code: "mic_denied" });
    const mic = { start: vi.fn(async () => { throw denied; }), stop: vi.fn() };
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: vi.fn(async () => fakeSocket()),
      micFactory: () => mic,
      playerFactory: fakePlayer,
      onState,
    });
    expect(call.state).toBe(STREAM_STATE.FAILED);
    expect(onState).toHaveBeenCalledWith(STREAM_STATE.FAILED, MIC_ERROR_TEXT.mic_denied);
  });

  it("starts the mic before it dials, so a granted mic still opens the call", async () => {
    const order = [];
    const socket = fakeSocket();
    const mic = {
      start: vi.fn(async () => {
        order.push("mic");
      }),
      stop: vi.fn(),
      isSuspended: () => false,
    };

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => {
        order.push("socket");
        return socket;
      },
      micFactory: () => mic,
      playerFactory: () => fakePlayer(),
    });

    expect(order).toEqual(["mic", "socket"]);
    expect(call.state).toBe(STREAM_STATE.LIVE);
  });

  it("tells the user why the mic failed instead of preparing it forever", async () => {
    // الطلب المعلّق: المتصفح بيسيب getUserMedia معلّقة لو نافذة الإذن ما اتجاوبتش.
    const hanging = { getUserMedia: () => new Promise(() => {}) };
    const source = createMicSource({ win: { navigator: { mediaDevices: hanging } }, timeoutMs: 10 });
    await expect(source.start(() => {})).rejects.toMatchObject({ code: "mic_timeout" });

    const denied = {
      getUserMedia: async () => {
        throw Object.assign(new Error("Permission denied"), { name: "NotAllowedError" });
      },
    };
    await expect(createMicSource({ win: { navigator: { mediaDevices: denied } } }).start(() => {})).rejects.toMatchObject({
      code: "mic_denied",
    });

    const missing = {
      getUserMedia: async () => {
        throw Object.assign(new Error("no device"), { name: "NotFoundError" });
      },
    };
    await expect(createMicSource({ win: { navigator: { mediaDevices: missing } } }).start(() => {})).rejects.toMatchObject({
      code: "mic_missing",
    });

    const none = { navigator: {} };
    await expect(createMicSource({ win: none }).start(() => {})).rejects.toMatchObject({ code: "mic_missing" });
  });

  it("stops a mic stream that arrives after the deadline", async () => {
    const track = { stop: vi.fn() };
    let release;
    const late = {
      getUserMedia: () =>
        new Promise((resolve) => {
          release = () => resolve({ getTracks: () => [track] });
        }),
    };
    const source = createMicSource({ win: { navigator: { mediaDevices: late } }, timeoutMs: 5 });
    await expect(source.start(() => {})).rejects.toMatchObject({ code: "mic_timeout" });
    release();
    await new Promise((r) => setTimeout(r, 5));
    expect(track.stop).toHaveBeenCalledTimes(1);
  });

  it("every mic failure has one instruction the user can act on", async () => {
    for (const code of ["mic_denied", "mic_timeout", "mic_missing", "mic_failed"]) {
      expect(MIC_ERROR_TEXT[code]).toBeTruthy();
      expect(MIC_ERROR_TEXT[code]).not.toMatch(/[a-z]{4,}/i); // مفيش إنجليزي وسط الرسالة
    }
  });

  it("reads the session_id the server actually returns", async () => {
    // الشكل الحقيقي من POST /voice/sessions: {"session_id": ..., "tenant_id": ..., "state": ...}
    const apiFn = vi.fn(async () => ({
      session_id: "8f14e45f-ceea-467a-9f0b-1c0d1e2f3a4b",
      tenant_id: "b7c1f0d2-1111-4222-8333-944455556666",
      persona: "merchant_assistant",
      state: "CONFIGURING",
      scopes: ["analytics:read"],
      trace_id: "voice-8f14e45f",
      last_completed_turn: 0,
    }));

    const opened = await openVoiceSession({ apiFn, clientKey: "screen-key" });

    expect(opened.sessionId).toBe("8f14e45f-ceea-467a-9f0b-1c0d1e2f3a4b");
  });

  it("carries the conversation the session owns so an empty screen can adopt it", async () => {
    const apiFn = vi.fn(async () => ({
      session_id: "sess-13",
      thread_id: "thread-99",
    }));

    const opened = await openVoiceSession({ apiFn, clientKey: "screen-key" });

    expect(opened.threadId).toBe("thread-99");
  });

  it("returns null when the server sends no id at all", async () => {
    const apiFn = vi.fn(async () => ({ state: "CONFIGURING" }));

    expect(await openVoiceSession({ apiFn, clientKey: "screen-key" })).toBeNull();
  });

  it("does not call a call live before the socket is actually open", async () => {
    // سوكت بيفضل معلّق: مفيش open ومفيش close. الشاشة مكانتش بتعرف الفرق.
    const pending = { ...fakeSocket(), readyState: 0 };
    const notes = [];
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => pending,
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
      onSocket: (event) => notes.push(event.type),
      openTimeoutMs: 10,
    });

    expect(call.state).toBe(STREAM_STATE.FAILED);
    expect(notes).toEqual(["unopened"]);
  });

  it("reports open and goes live when the handshake completes", async () => {
    const socket = fakeSocket();
    socket.readyState = 0;
    const notes = [];
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => {
        setTimeout(() => {
          socket.readyState = 1;
          socket.onopen?.();
        }, 0);
        return socket;
      },
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
      onSocket: (event) => notes.push(event.type),
      openTimeoutMs: 50,
    });

    expect(call.state).toBe(STREAM_STATE.LIVE);
    expect(notes).toContain("open");
  });
});

describe("the model's audio actually comes back", () => {
  it("counts every audio delta the socket delivers and reports it as it arrives", async () => {
    const socket = fakeSocket();
    const player = fakePlayer();
    const heard = [];

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => fakeMic(),
      playerFactory: () => player,
      onAudio: (counts) => heard.push(counts),
    });

    // The socket opened and the mic started, but nothing has been heard yet.
    expect(call.audio).toEqual({ frames: 0, bytes: 0 });

    socket.onmessage({ data: new ArrayBuffer(480) });
    socket.onmessage({ data: new ArrayBuffer(480) });

    expect(player.play).toHaveBeenCalledTimes(2);
    expect(call.audio).toEqual({ frames: 2, bytes: 960 });
    expect(heard).toEqual([
      { frames: 1, bytes: 480 },
      { frames: 2, bytes: 960 },
    ]);
  });

  it("does not count a control frame as audio", async () => {
    const socket = fakeSocket();
    const player = fakePlayer();

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => fakeMic(),
      playerFactory: () => player,
    });

    socket.onmessage({ data: JSON.stringify({ type: "session.started" }) });

    expect(player.play).not.toHaveBeenCalled();
    expect(call.audio).toEqual({ frames: 0, bytes: 0 });
  });
});

describe("a suspended microphone is announced, not hidden", () => {
  it("says the browser needs a gesture, and resumeMic clears it once audio flows", async () => {
    const socket = fakeSocket();
    let suspended = true;
    const mic = {
      ...fakeMic(),
      isSuspended: () => suspended,
      resume: vi.fn(async () => {
        suspended = false;
      }),
    };
    const prompts = [];

    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => mic,
      playerFactory: () => fakePlayer(),
      onNeedsGesture: (info) => prompts.push(info),
    });

    // The call is live, but the screen was told the mic is silent.
    expect(call.state).toBe(STREAM_STATE.LIVE);
    expect(prompts).toEqual([{ reason: "suspended" }]);

    expect(await call.resumeMic()).toBe(true);
    expect(mic.resume).toHaveBeenCalledTimes(1);
  });

  it("says nothing when the microphone is already running", async () => {
    const prompts = [];
    await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => fakeSocket(),
      micFactory: () => ({ ...fakeMic(), isSuspended: () => false }),
      playerFactory: () => fakePlayer(),
      onNeedsGesture: (info) => prompts.push(info),
    });

    expect(prompts).toEqual([]);
  });
});

describe("the words on the call screen", () => {
  it("reads a transcript frame as text, not as audio", async () => {
    const socket = fakeSocket();
    const player = fakePlayer();
    const heard = [];
    const audio = [];

    await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: fakeMic,
      playerFactory: () => player,
      onTranscript: (line) => heard.push(line),
      onAudio: (counts) => audio.push(counts.frames),
    });

    socket.onmessage({
      data: JSON.stringify({ type: "transcript", role: "user", text: "كام قميص اتباع اليوم؟" }),
    });
    socket.onmessage({ data: JSON.stringify({ type: "transcript", role: "assistant", text: "اتباع 12 قميص." }) });

    expect(heard).toEqual([
      { role: "user", text: "كام قميص اتباع اليوم؟", status: "final" },
      { role: "assistant", text: "اتباع 12 قميص.", status: "final" },
    ]);
    // إطار نصي مش صوت: ما يتشغّلش ولا بيتحسب في عدّاد الحزم.
    expect(player.play).not.toHaveBeenCalled();
    expect(audio).toEqual([]);
  });

  it("ignores anything that is not a transcript frame", () => {
    expect(parseTranscriptFrame("not json")).toBeNull();
    expect(parseTranscriptFrame(JSON.stringify({ type: "ping" }))).toBeNull();
    expect(parseTranscriptFrame(JSON.stringify({ type: "transcript", role: "system", text: "x" }))).toBeNull();
    expect(parseTranscriptFrame(JSON.stringify({ type: "transcript", role: "user", text: "   " }))).toBeNull();
    expect(parseTranscriptFrame(new ArrayBuffer(4))).toBeNull();
    expect(parseTranscriptFrame(JSON.stringify({ type: "transcript", role: "user", text: " أيوه " }))).toEqual({
      role: "user",
      text: "أيوه",
      status: "final",
    });
  });

  it("marks a partial caption as interim, never as a finished line", () => {
    expect(
      parseTranscriptFrame(JSON.stringify({ type: "transcript", status: "partial", role: "user", text: "كام مبي" })),
    ).toEqual({ role: "user", text: "كام مبي", status: "partial" });
    expect(
      parseTranscriptFrame(JSON.stringify({ type: "transcript", status: "final", role: "assistant", text: "تمام." })),
    ).toEqual({ role: "assistant", text: "تمام.", status: "final" });
    // A frame with no status is a completed turn, the only kind the server
    // sent before partials existed.
    expect(
      parseTranscriptFrame(JSON.stringify({ type: "transcript", role: "user", text: "أيوه" })).status,
    ).toBe("final");
  });
});


describe("closeVoiceSession", () => {
  it("tells the server the call ended, with the reason", async () => {
    const apiFn = vi.fn(async () => ({ session_id: SESSION, state: "CLOSED" }));

    expect(await closeVoiceSession(SESSION, "caller_hangup", { apiFn })).toBe(true);
    expect(apiFn).toHaveBeenCalledWith(`/voice/sessions/${SESSION}/close`, {
      method: "POST",
      body: { reason: "caller_hangup" },
    });
  });

  it("swallows a failed close: the call is over either way", async () => {
    const apiFn = vi.fn(async () => {
      throw Object.assign(new Error("gone"), { status: 404 });
    });

    expect(await closeVoiceSession(SESSION, "setup_failed", { apiFn })).toBe(false);
  });

  it("does nothing without a session id", async () => {
    const apiFn = vi.fn();

    expect(await closeVoiceSession(null, "caller_hangup", { apiFn })).toBe(false);
    expect(apiFn).not.toHaveBeenCalled();
  });
});


describe("reconnect — a dropped socket is not the end of the call", () => {
  const tick = (ms = 5) => new Promise((resolve) => setTimeout(resolve, ms));

  async function started({ sockets, notes = [], ...options } = {}) {
    const mic = fakeMic();
    const player = fakePlayer();
    const apiFn = vi.fn(ticketOk);
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn,
      wsFactory: async () => sockets.shift(),
      micFactory: () => mic,
      playerFactory: () => player,
      onSocket: (event) => notes.push(event.type),
      reconnectDelayMs: 0,
      ...options,
    });
    return { call, apiFn, mic, player, notes };
  }

  it("reconnects on the same session instead of ending the call", async () => {
    // تذكرة جديدة لنفس الجلسة: السياق والترانسكريبت ما بيروحوش مع هزة الشبكة.
    const first = fakeSocket();
    const second = fakeSocket();
    const { call, apiFn, notes } = await started({ sockets: [first, second] });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    await tick();

    expect(apiFn).toHaveBeenCalledTimes(2);
    expect(apiFn).toHaveBeenLastCalledWith(`/voice/sessions/${SESSION}/stream-ticket`, {
      method: "POST",
    });
    expect(call.state).toBe(STREAM_STATE.LIVE);
    expect(notes).toContain("reopen");
  });

  it("does not reconnect a call the caller closed", async () => {
    const first = fakeSocket();
    const { call, apiFn, mic } = await started({ sockets: [first] });

    call.stop();
    first.onclose({ code: 1000 });
    await tick();

    expect(apiFn).toHaveBeenCalledTimes(1);
    expect(mic.stop).toHaveBeenCalled();
    expect(call.state).toBe(STREAM_STATE.CLOSED);
  });

  it("gives up on a refused socket instead of retrying a permission it will not get", async () => {
    const first = fakeSocket();
    const { call, apiFn } = await started({ sockets: [first] });

    first.readyState = 3;
    first.onclose({ code: 1008 });
    await tick();

    expect(apiFn).toHaveBeenCalledTimes(1);
    expect(call.state).toBe(STREAM_STATE.REFUSED);
  });

  it("ends the call when the attempts are used up, and names it a drop", async () => {
    const first = fakeSocket();
    const { call, apiFn } = await started({ sockets: [first], reconnectAttempts: 0 });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    await tick();

    expect(apiFn).toHaveBeenCalledTimes(1);
    // المكالمة دي كانت يعملة (started() بيمرّ بـLIVE) فقفلها انقطاع مش إنهاء من المتصل:
    // CLOSED معناها «هو اللي قفل» والكومبوزر بيمسح رسالتها، فالمتصل ما كانش بيشوف نص.
    expect(call.state).toBe(STREAM_STATE.DROPPED);
  });

  it("keeps the microphone it already has, and does not open a second one", async () => {
    const first = fakeSocket();
    const second = fakeSocket();
    const { call, mic } = await started({ sockets: [first, second] });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    await tick();

    expect(mic.start).toHaveBeenCalledTimes(1);
    expect(mic.stop).not.toHaveBeenCalled();
    expect(call.state).toBe(STREAM_STATE.LIVE);
  });

  it("hangup during the reconnect delay opens no zombie socket", async () => {
    const first = fakeSocket();
    const second = fakeSocket();
    const sockets = [first, second];
    const { call, apiFn } = await started({ sockets });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    call.stop();
    await tick(20);

    expect(apiFn).toHaveBeenCalledTimes(1);
    expect(sockets).toEqual([second]); // never dialled
    expect(call.state).toBe(STREAM_STATE.CLOSED);
  });

  it("close-before-ready during reconnect ends terminally, no third socket", async () => {
    const first = fakeSocket();
    const second = fakeSocket();
    // This server never readies the reopened socket.
    Object.defineProperty(second, "onmessage", {
      get: () => second._handler,
      set: (fn) => {
        second._handler = fn;
      },
    });
    const third = fakeSocket();
    const sockets = [first, second, third];
    const { call, apiFn } = await started({ sockets, reconnectAttempts: 1 });

    first.readyState = 3;
    first.onclose({ code: 1006 });
    await tick(20);
    expect(apiFn).toHaveBeenCalledTimes(2);

    second.readyState = 3;
    second.onclose({ code: 1006 });
    await tick(20);

    expect(call.state).toBe(STREAM_STATE.DROPPED);
    expect(apiFn).toHaveBeenCalledTimes(2);
    expect(sockets).toEqual([third]); // no zombie reopen after cleanup
  });

  it("reconnects the very first socket too, before it ever opened", async () => {
    // السوكت الأول قفل قبل ما يفتح: المكالمة كانت بتفشل من أول محاولة. البداية نفسها
    // لسه معلّقة على السوكت، فبنمسك الـpromise ونقفل السوكت من برّه.
    const first = { ...fakeSocket(), readyState: 0 };
    const second = fakeSocket();
    const queue = [first, second];
    const apiFn = vi.fn(ticketOk);
    const pending = startBrowserCall({
      sessionId: SESSION,
      apiFn,
      wsFactory: async () => queue.shift(),
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
      reconnectDelayMs: 0,
    });

    await tick(0);
    first.onclose({ code: 1006 });
    const call = await pending;

    expect(apiFn).toHaveBeenCalledTimes(2);
    expect(call.state).toBe(STREAM_STATE.LIVE);
  });

  it("initial retry open-timeout ends FAILED, not caller-closed", async () => {
    const first = { ...fakeSocket(), readyState: 0 };
    const second = { ...fakeSocket(), readyState: 0 };
    second.close = (code) => second.onclose?.({ code });
    const queue = [first, second];
    const pending = startBrowserCall({
      sessionId: SESSION,
      apiFn: vi.fn(ticketOk),
      wsFactory: async () => queue.shift(),
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
      reconnectDelayMs: 0,
      reconnectAttempts: 1,
      openTimeoutMs: 10,
    });
    await tick(0);
    first.onclose({ code: 1006 });
    const call = await pending;
    expect(call.state).toBe(STREAM_STATE.FAILED);
  });

  it("close-before-open during reopen settles without the open timeout", async () => {
    const first = { ...fakeSocket(), readyState: 0 };
    const second = { ...fakeSocket(), readyState: 0 };
    const queue = [first, second];
    const pending = startBrowserCall({
      sessionId: SESSION,
      apiFn: vi.fn(ticketOk),
      wsFactory: async () => queue.shift(),
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
      reconnectDelayMs: 0,
      reconnectAttempts: 1,
      openTimeoutMs: 60000,
    });
    await tick(0);
    first.onclose({ code: 1006 });
    await tick(20);
    second.onclose({ code: 1006 });
    const call = await pending;
    expect(call.state).toBe(STREAM_STATE.FAILED);
  });
});

describe("playback stop", () => {
  it("parses only the playback_stop shape", () => {
    expect(parsePlaybackStopFrame(JSON.stringify({ type: "playback_stop" }))).toEqual({
      type: "playback_stop",
    });
    expect(parsePlaybackStopFrame(JSON.stringify({ type: "transcript" }))).toBeNull();
    expect(parsePlaybackStopFrame("not json")).toBeNull();
    expect(parsePlaybackStopFrame(new ArrayBuffer(4))).toBeNull();
  });

  it("a server playback_stop flushes scheduled speech without ending the call", async () => {
    const socket = fakeSocket();
    const mic = fakeMic();
    const player = fakePlayer();
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => mic,
      playerFactory: () => player,
    });

    socket.onmessage({ data: JSON.stringify({ type: "playback_stop" }) });

    expect(player.flush).toHaveBeenCalledTimes(1);
    expect(player.stop).not.toHaveBeenCalled();
    expect(socket.close).not.toHaveBeenCalled();
    call.stop();
  });

  it("flush stops every scheduled source and keeps the context for the next answer", () => {
    const sources = [];
    class FakeAudioContext {
      constructor() {
        this.currentTime = 10;
        this.destination = {};
      }
      createBuffer(_channels, length, rate) {
        return { duration: length / rate, copyToChannel: vi.fn() };
      }
      createBufferSource() {
        const source = {
          buffer: null,
          onended: null,
          connect: vi.fn(),
          disconnect: vi.fn(),
          start: vi.fn(),
          stop: vi.fn(),
        };
        sources.push(source);
        return source;
      }
      close() {
        this.closed = true;
      }
    }
    const player = createPcmPlayer({ win: { AudioContext: FakeAudioContext } });
    player.play(new Int16Array(2400).buffer);
    player.play(new Int16Array(2400).buffer);
    expect(sources).toHaveLength(2);
    // First frame re-primes the jitter cushion; the second schedules
    // contiguously after it (0.1 s of audio), no rebuffer gap between.
    expect(sources[0].start).toHaveBeenCalledWith(10 + PCM_REBUFFER_LEAD_SECONDS);
    expect(sources[1].start).toHaveBeenCalledWith(10 + PCM_REBUFFER_LEAD_SECONDS + 0.1);

    player.flush();

    expect(sources[0].stop).toHaveBeenCalledTimes(1);
    expect(sources[1].stop).toHaveBeenCalledTimes(1);
    // Next answer is not behind the flushed schedule: it re-primes the
    // cushion from now instead of waiting out the old playhead.
    player.play(new Int16Array(2400).buffer);
    expect(sources[2].start).toHaveBeenCalledWith(10 + PCM_REBUFFER_LEAD_SECONDS);
    player.stop();
  });

  it("a turn boundary is not an underrun and never grows the lead", () => {
    const sources = [];
    let now = 10;
    class FakeAudioContext {
      constructor() {
        this.destination = {};
      }
      get currentTime() {
        return now;
      }
      createBuffer(_channels, length, rate) {
        return { duration: length / rate, copyToChannel: vi.fn() };
      }
      createBufferSource() {
        const source = {
          buffer: null,
          onended: null,
          connect: vi.fn(),
          disconnect: vi.fn(),
          start: vi.fn(),
          stop: vi.fn(),
        };
        sources.push(source);
        return source;
      }
      close() {}
    }
    const player = createPcmPlayer({ win: { AudioContext: FakeAudioContext } });
    player.play(new Int16Array(2400).buffer); // turn 1, 0.1 s
    now = 20; // long silence: the next turn's first frame
    player.play(new Int16Array(2400).buffer);
    now = 30;
    player.play(new Int16Array(2400).buffer);
    // Every turn starts at the base lead; none counts as starvation.
    expect(player.stats()).toEqual({
      underruns: 0,
      rebufferLeadSeconds: PCM_REBUFFER_LEAD_SECONDS,
    });
    expect(sources[2].start).toHaveBeenCalledWith(30 + PCM_REBUFFER_LEAD_SECONDS);
    // Mid-stream starvation still counts and grows the lead.
    now = 30.5; // frame arrives 0.5 s after the last, playhead passed
    player.play(new Int16Array(2400).buffer);
    expect(player.stats().underruns).toBe(1);
    expect(player.stats().rebufferLeadSeconds).toBe(PCM_REBUFFER_LEAD_SECONDS * 2);
    player.stop();
  });
});

describe("audible open: ready word and a resumed speaker", () => {
  it("parses only the call_ready shape", () => {
    expect(parseCallReadyFrame(JSON.stringify({ type: "call_ready" }))).toEqual({
      type: "call_ready",
    });
    expect(parseCallReadyFrame(JSON.stringify({ type: "transcript" }))).toBeNull();
    expect(parseCallReadyFrame("not json")).toBeNull();
    expect(parseCallReadyFrame(new ArrayBuffer(4))).toBeNull();
  });

  it("does not call the call live on socket-open alone", async () => {
    const socket = fakeSocket();
    // Silence the fake's automatic ready word: this server never readies.
    Object.defineProperty(socket, "onmessage", {
      get: () => socket._handler,
      set: (fn) => {
        socket._handler = fn;
      },
    });
    const states = [];
    const call = await startBrowserCall({
      sessionId: SESSION,
      apiFn: ticketOk,
      wsFactory: async () => socket,
      micFactory: () => fakeMic(),
      playerFactory: () => fakePlayer(),
      onState: (state) => states.push(state),
      readyTimeoutMs: 20,
      reconnectAttempts: 0,
    });
    expect(states).not.toContain(STREAM_STATE.LIVE);
    expect(call.state).toBe(STREAM_STATE.UNAVAILABLE);
  });

  it("resumes a suspended speaker context instead of scheduling into silence", async () => {
    const sources = [];
    class SuspendedAudioContext {
      constructor() {
        this.currentTime = 0;
        this.destination = {};
        this.state = "suspended";
        this.resume = vi.fn(async () => {
          this.state = "running";
        });
      }
      createBuffer(_channels, length, rate) {
        return { duration: length / rate, copyToChannel: vi.fn() };
      }
      createBufferSource() {
        const source = {
          buffer: null,
          onended: null,
          connect: vi.fn(),
          disconnect: vi.fn(),
          start: vi.fn(),
          stop: vi.fn(),
        };
        sources.push(source);
        return source;
      }
      close() {}
    }
    const player = createPcmPlayer({ win: { AudioContext: SuspendedAudioContext } });
    await player.prime();
    expect(player.isSuspended()).toBe(false);
    player.play(new Int16Array(2400).buffer);
    expect(sources).toHaveLength(1);
    player.stop();
  });
});
