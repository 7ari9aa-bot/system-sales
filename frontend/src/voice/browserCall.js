/**
 *
 *  المتصفح ماسكش مفتاح الـgateway: السيرفر هو اللي فاتح سوكت GPT-Live، والمتصفح بياخد
 *  تذكرة عمرها 60 ثانية لجلسة واحدة بس. التذكرة بتتحوّل مرة واحدة، فحتى لو اتسربت مش
 *  هتفتح حاجة بعد ما الصفحة تتصل.
 *
 *  كل حاجة خارجية (fetch، WebSocket، المايك، السمّاعة) بتتحقن، فالمسار كله بيتست من غير
 *  شبكة ولا مايك حقيقي.
 */
import { api, apiUrl } from "../lib/api";
import { float32Level, pcm16Level } from "./orb/levels";

export const STREAM_STATE = {
  IDLE: "idle",
  OPENING: "opening",
  LIVE: "live",
  REFUSED: "refused",
  UNAVAILABLE: "unavailable",
  NOT_FOUND: "not_found",
  FAILED: "failed",
  CLOSED: "closed",
  // المكالمة كانت شغالة واتقطعت (شبكة، تاب اتقفل، المزوّد قطع). مش زي CLOSED اللي
  // معناها المتصل هو اللي قفل، ومش زي FAILED اللي معناها ما بدأتش.
  DROPPED: "dropped",
};

const MESSAGES = {
  [STREAM_STATE.OPENING]: "جارٍ تهيئة الميكروفون…",
  [STREAM_STATE.LIVE]: "أنت تتحدث الآن",
  [STREAM_STATE.REFUSED]: "هذه الجلسة لا تدعم الصوت المباشر حالياً.",
  [STREAM_STATE.UNAVAILABLE]: "خدمة الصوت غير متاحة حالياً، يرجى المحاولة بعد قليل.",
  [STREAM_STATE.NOT_FOUND]: "الجلسة غير موجودة أو لا تخص حسابك.",
  [STREAM_STATE.FAILED]: "تعذّر فتح الميكروفون أو الاتصال بالخادم.",
  [STREAM_STATE.CLOSED]: "تم إنهاء المكالمة.",
  [STREAM_STATE.DROPPED]: "انقطعت المكالمة قبل أن تنتهي. اضغط الاتصال مرة أخرى لتكمل.",
};

export function describeStreamState(state) {
  return MESSAGES[state] ?? "";
}

/** الحالات اللي السيرفر بيرفضها، وكل واحدة ليها معنى مختلف عن التانية. */
export function streamStateForStatus(status) {
  if (status === 409) return STREAM_STATE.REFUSED;
  if (status === 404) return STREAM_STATE.NOT_FOUND;
  if (status === 503) return STREAM_STATE.UNAVAILABLE;
  return STREAM_STATE.FAILED;
}

/** الحالة لما السوكت يقفل من غير ما حد يطلبه.
 *
 *  المكالمة اللي كانت شغالة ووقعت مش "تعذّر بدء المكالمة": المتصل كان بيتكلم وسمع رد
 *  وفجأة سكت كل حاجة. قبل كده الحالة كانت بترجع CLOSED، والكومبوزر بيمسح رسالة CLOSED
 *  عشان دي معناها إن المتصل هو اللي قفل — فاللي بيقع وسط المكالمة ما كانش بيشوف أي نص.
 */
export function stateForUnexpectedClose({ code = null, wasLive = false } = {}) {
  if (FATAL_CLOSE_CODES.has(code)) return streamStateForClose(code);
  // Never-live is a setup failure, not a caller hangup: CLOSED's
  // wording («تم إنهاء المكالمة») blames the caller for a socket
  // that died before the call ever opened.
  return wasLive ? STREAM_STATE.DROPPED : STREAM_STATE.FAILED;
}

/** close codes من الـwebsocket: 1008 رفض صلاحية، 1011 الرانتايم مش مظبّط. */
export function streamStateForClose(code) {
  if (code === 1008) return STREAM_STATE.REFUSED;
  if (code === 1011) return STREAM_STATE.UNAVAILABLE;
  return STREAM_STATE.CLOSED;
}

/** أصل الـwebsocket: إعداد بيئة، مش عنوان مثبت في الكود.
 *
 *  الـAPI على الإنتاج مش على نفس أصل الموقع (Vercel بيوكّل الـHTTP بس ومابيعدّيش ترقية
 *  الـwebsocket، فالطلب على fihrist.world كان بيرجع 404 عادي بدل ما يفتح السوكت). لكن عنوان
 *  النشر المثبت في الكود عيبين مع بعض: تغيير الاستضافة بيحتاج نشر واجهة جديد، وأي بيئة تانية
 *  (staging، دومين تاني) كانت بتبعت صوتها لنفس السيرفر القديم.
 *
 *  فالقيمة بقت `VITE_VOICE_WS_ORIGIN` إجباريًا في أي بناء إنتاجي. لو ناقصة، الأصل بيرجع لأصل
 *  الصفحة (السلوك الأصح افتراضيًا) وبنسجّل تحذيرًا صريحًا بدل ما نبعت الصوت لمكان مخمّن.
 */
export function resolveWsOrigin(env, location) {
  const configured = env?.VITE_VOICE_WS_ORIGIN;
  if (configured) return String(configured).replace(/\/+$/, "");
  return "";
}

/** هل ده بناء إنتاجي بيشتغل على دومين حقيقي بلا أصل websocket مضبوط؟ */
export function wsOriginMissing(env, location) {
  if (env?.VITE_VOICE_WS_ORIGIN) return false;
  if (!env?.PROD) return false;
  const host = location?.hostname ?? "";
  return Boolean(host) && !/^(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)$/.test(host);
}

/** تحذير واحد واضح، لأن فشله بيبان للمستخدم كـ«تعذّر الاتصال بالخادم» بلا سبب. */
export function wsOriginWarning(env, location) {
  if (!wsOriginMissing(env, location)) return "";
  return (
    "VITE_VOICE_WS_ORIGIN is not set in this production build: the voice socket will use " +
    `${location?.hostname ?? "the page host"}, which the site proxy does not upgrade.`
  );
}

const BUILD_ENV = typeof import.meta !== "undefined" ? import.meta.env : undefined;
const PAGE_LOCATION = typeof window !== "undefined" ? window.location : undefined;

export const VOICE_WS_ORIGIN = resolveWsOrigin(BUILD_ENV, PAGE_LOCATION);

const ORIGIN_WARNING = wsOriginWarning(BUILD_ENV, PAGE_LOCATION);
if (ORIGIN_WARNING && typeof console !== "undefined") console.warn(`[voice] ${ORIGIN_WARNING}`);

export function websocketUrl(path, apiUrlFn = apiUrl, wsOrigin = VOICE_WS_ORIGIN) {
  const absolute = apiUrlFn(path);
  if (typeof absolute === "string" && /^https?:\/\//.test(absolute)) {
    return absolute.replace(/^http/, "ws");
  }
  if (wsOrigin) return `${wsOrigin}${absolute}`;
  if (typeof window === "undefined" || !window.location) return absolute;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${absolute}`;
}

/** PCM16 نضيف من float، مع قص القيم اللي برة المدى بدل ما تلفّ وتعمل ضوضاء. */
export function floatToPcm16(samples) {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out;
}

/** الـgateway بياخد 24kHz؛ لو الـAudioContext شغال على 48k بننزّل المعدل.
 *
 *  Area averaging, not nearest-neighbour: picking every second sample
 *  aliases everything above 12 kHz back into the speech band as noise
 *  the STT then has to hear through (clear speech transcribed as
 *  garbage, production 2026-12-19). Averaging each output sample's
 *  input window is a cheap box anti-alias filter. */
export function resampleTo(samples, fromRate, toRate = 24000) {
  if (!fromRate || fromRate === toRate) return samples;
  const ratio = fromRate / toRate;
  const length = Math.floor(samples.length / ratio);
  const out = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(samples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
    let sum = 0;
    for (let j = start; j < end; j += 1) sum += samples[j];
    out[i] = sum / (end - start);
  }
  return out;
}

/** جلسة صوت جديدة بنفس الـclient_key ترجع نفس الجلسة بدل ما تفتح مكالمة تانية مدفوعة.
 *  ولو فيه محادثة مفتوحة بنبعت الـthread_id: الكلام بيتكتب في نفس المحادثة اللي بتكتب فيها،
 *  مش في محادثة تانية يفتحها زر المكالمة. */
export async function openVoiceSession({ apiFn = api, clientKey, threadId } = {}) {
  const key = clientKey ?? (typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `tab-${Date.now()}`);
  const session = await apiFn("/voice/sessions", {
    method: "POST",
    body: threadId
      ? { channel: "web_voice", client_key: key, thread_id: threadId }
      : { channel: "web_voice", client_key: key },
  });
  // السيرفر بيرجّع `session_id`. القارئ القديم كان بيقرا `id`، فكل دوسة كانت بتفتح جلسة
  // ناجحة (201) وبعدين تقرا null وتقول "الجلسة غير موجودة" من غير ما تطلب تذكرة أصلاً.
  const sessionId = session?.session_id ?? session?.id ?? null;
  if (!sessionId) return null;
  // الجلسة بتملك محادثة من أول ثانية. الشاشة الفاضية مكانتش بتعرفها، فالترانسكريبت كان
  // بيتكتب في محادثة محدش يقدر يفتحها. بنرجّعها مع الجلسة عشان الشاشة تتبنّاها.
  return { sessionId, threadId: session?.thread_id ?? null };
}

/** إقفال الجلسة على السيرفر لما المكالمة تخلص من عند المتصل.
 *
 *  السوكت لما بيتقفل لوحده السيرفر بيفصل الصوت بس: سجل الجلسة بيفضل مفتوح، فمفيش حدث
 *  `voice.sessions` ولا وقف لاستهلاك ولا حد في المنظومة يعرف إن المكالمة خلصت. النداء ده
 *  هو اللي بيقفل السجل في نفس المعاملة اللي بتعلن النهاية. الفشل هنا ما بيفشّلش حاجة:
 *  المكالمة خلصت خلاص، والمستخدم مش مستني رد.
 */
export async function closeVoiceSession(
  sessionId,
  reason = "caller_hangup",
  { apiFn = api } = {}
) {
  if (!sessionId) return false;
  try {
    await apiFn(`/voice/sessions/${sessionId}/close`, { method: "POST", body: { reason } });
    return true;
  } catch {
    return false;
  }
}

async function defaultWsFactory(url) {
  return new WebSocket(url);
}

/** مهلة طلب المايك: بعدها بنقول للمستخدم إن المتصفح ما ردّش بدل ما الشاشة تفضل تقول "بيتهيّأ".
 *  المتصفح بيسيب الطلب معلّق لو نافذة الإذن اتفتحت وما اتجاوبتش (أو التاب مش في المقدمة). */
export const MIC_TIMEOUT_MS = 12000;

/** إعادة الاتصال: هزة نت مش نهاية مكالمة.
 *
 *  السوكت لما بيقفل من غير أمر منّا كانت المكالمة تخلص وكل السياق يروح، مع إن الجلسة لسه
 *  موجودة على السيرفر والتذكرة بتتصدر من جديد لنفس الجلسة. محاولتين ورا بعض كفاية لهزة
 *  قصيرة، والتأخير بيدي الشبكة فرصة قبل ما نستسلم.
 */
export const RECONNECT_ATTEMPTS = 2;
export const RECONNECT_DELAY_MS = 1200;

/** أكواد القفل اللي مفيش فايدة من إعادة المحاولة فيها: صلاحية مرفوضة أو رانتايم مش مظبّط. */
const FATAL_CLOSE_CODES = new Set([1008, 1011]);

/** كل سبب فشل للمايك وترجمته لتعليمة واحدة تنفّذها. الشاشة ما بتعرضش رسالة المتصفح الإنجليزي. */
export const MIC_ERROR_TEXT = {
  mic_denied: "المتصفح رفض إذن الميكروفون. اسمح بالوصول من أيقونة القفل ثم افتح المكالمة من جديد.",
  mic_timeout: "لم يصل رد من المتصفح على طلب الميكروفون. اضغط على الشاشة واسمح بالوصول ثم أعد المحاولة.",
  mic_missing: "لا يوجد ميكروفون متصل بهذا الجهاز.",
  mic_failed: "تعذّر تشغيل الميكروفون على هذا المتصفح.",
};

/** خطأ المايك بكود نعرف نترجمه لتعليمة للمستخدم، مش نص إنجليزي من المتصفح. */
export function micError(code) {
  const error = new Error(code);
  error.code = code;
  return error;
}

/** طلب الميكروفون بمهلة. لو المتصفح ردّ بعد ما المهلة خلصت، بنقفل الستريم فوراً عشان مايفضلش شغال. */
function requestStream(win, timeoutMs) {
  // Echo cancellation + gain control are the browser's job and are
  // requested exact: a soft `true` lets some browsers quietly skip
  // them, and the assistant's own voice then re-enters the mic.
  // Noise suppression is OFF: stacked on the server pipeline it
  // smeared consonants and clear Egyptian speech reached Deepgram
  // mangled (production 2026-12-19). One processing stage, not three.
  const request = win.navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: { exact: true },
      autoGainControl: { exact: true },
      noiseSuppression: false,
    },
  });
  let timer = null;
  const guard = new Promise((_, reject) => {
    timer = setTimeout(() => {
      request.then(
        (late) => late?.getTracks?.().forEach((track) => track.stop()),
        () => {}
      );
      reject(micError("mic_timeout"));
    }, timeoutMs);
  });
  return Promise.race([request, guard]).catch((error) => {
    if (error?.code) throw error;
    const name = error?.name || "";
    if (name === "NotAllowedError" || name === "SecurityError") throw micError("mic_denied");
    if (name === "NotFoundError" || name === "DevicesNotFoundError") throw micError("mic_missing");
    throw micError("mic_failed");
  }).finally(() => clearTimeout(timer));
}

/** المايك الحقيقي: دفعات 40ms عبر ScriptProcessor. */
export function createMicSource({
  win = typeof window !== "undefined" ? window : undefined,
  timeoutMs = MIC_TIMEOUT_MS,
} = {}) {
  let context = null;
  let stream = null;
  let node = null;

  async function start(onChunk, onLevel = () => {}) {
    if (!win?.navigator?.mediaDevices?.getUserMedia) throw micError("mic_missing");
    stream = await requestStream(win, timeoutMs);
    const Ctx = win.AudioContext || win.webkitAudioContext;
    context = new Ctx();
    const source = context.createMediaStreamSource(stream);
    const rate = context.sampleRate;
    const chunkSamples = Math.floor(rate / 25); // 40ms: interim latency is heard
    let buffer = new Float32Array(chunkSamples);
    let filled = 0;

    const flush = (samples) => {
      const pcm = floatToPcm16(resampleTo(samples, rate, 24000));
      onLevel(float32Level(samples));
      onChunk(pcm.buffer);
    };

    // ScriptProcessor أوسع دعم من worklet ومفيش ملف إضافي.
    node = context.createScriptProcessor(2048, 1, 1);
    node.onaudioprocess = (event) => {
      const input = event.inputBuffer.getChannelData(0);
      for (let i = 0; i < input.length; i += 1) {
        buffer[filled] = input[i];
        filled += 1;
        if (filled === chunkSamples) {
          flush(buffer);
          filled = 0;
        }
      }
    };
    source.connect(node);
    node.connect(context.destination);
  }

  function stop() {
    try {
      if (node) node.disconnect();
      if (stream) stream.getTracks().forEach((t) => t.stop());
      if (context) context.close();
    } finally {
      node = null;
      stream = null;
      context = null;
    }
  }

  return {
    start,
    stop,
    isSuspended: () => Boolean(context && context.state === "suspended"),
    resume: () => (context ? context.resume() : Promise.resolve()),
  };
}

/** Cushion re-primed whenever playback (re)starts: at call open and
 *  after any underrun. Answer audio is generated at roughly realtime
 *  and paced with a server-side lead, but relay/network jitter can
 *  still starve the playhead; scheduling the next frame at
 *  currentTime then replays that jitter as chopped speech, frame
 *  after frame. One short rebuffer pause rebuilds the cushion so
 *  following frames schedule contiguously. */
export const PCM_REBUFFER_LEAD_SECONDS = 0.22;
/** Adaptive cushion ceiling: each underrun doubles the rebuffer lead
 *  up to this, so a link that keeps starving the playhead trades a
 *  little latency for contiguous speech instead of chopping every
 *  180 ms forever (production 2026-12-19). A clean flush (barge-in,
 *  hangup) resets it: the next call starts responsive again. */
export const PCM_REBUFFER_MAX_SECONDS = 0.9;

/** السمّاعة: كل دلتا PCM16 24k بتتحوّل AudioBuffer وتتجدول ورا بعضها.
 *
 *  المصادر المجدولة بتتتبّع، فـflush() تقدر تسكّت اللي اتجدول فعلاً
 *  (مقاطعة من السيرفر/تسليم لإنسان/قفل) من غير ما تقفل الـcontext —
 *  الإجابة الجاية تكمل على نفس السمّاعة. stop() هي القفل الكامل. */
export function createPcmPlayer({ win = typeof window !== "undefined" ? window : undefined } = {}) {
  let context = null;
  let playhead = 0;
  const sources = new Set();
  let underruns = 0;
  let hasPlayed = false;
  let rebufferLead = PCM_REBUFFER_LEAD_SECONDS;
  // When the last frame ARRIVED. A frame arriving long after the
  // previous one is a new turn, not starvation: counting the turn
  // boundary as an underrun doubled the lead every turn until it
  // pinned at the 0.9 s ceiling and every answer paid it
  // (production 2026-12-19).
  let lastFrameAt = null;

  function ensure() {
    if (!context) {
      const Ctx = win.AudioContext || win.webkitAudioContext;
      context = new Ctx();
      playhead = context.currentTime;
    }
    // A context created on the first answer frame is far from the
    // click that opened the call, so strict autoplay policies leave
    // it suspended: frames schedule, the orb lights, and the caller
    // hears nothing. Resume on every ensure — a no-op once running.
    if (context.state === "suspended") {
      try {
        context.resume()?.catch?.(() => {});
      } catch {
        /* the gesture prompt is the fallback, not a crash */
      }
    }
    return context;
  }

  /** Create + resume the speaker inside the call-opening gesture. */
  function prime() {
    try {
      return ensure().resume?.() ?? Promise.resolve();
    } catch {
      return Promise.resolve();
    }
  }

  function play(arrayBuffer) {
    const ctx = ensure();
    const pcm = new Int16Array(arrayBuffer);
    if (!pcm.length) return;
    const floats = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i += 1) floats[i] = pcm[i] / 0x8000;
    const buffer = ctx.createBuffer(1, floats.length, 24000);
    buffer.copyToChannel(floats, 0);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    // Contiguous while the cushion holds; on start/underrun
    // (playhead at or behind now) re-prime the cushion instead of
    // scheduling at currentTime with zero margin. An underrun after
    // playback already started grows the lead (adaptive cushion).
    let startAt;
    if (playhead > ctx.currentTime) {
      startAt = playhead;
    } else {
      const starvedMidStream =
        hasPlayed && lastFrameAt !== null && ctx.currentTime - lastFrameAt < 1.0;
      if (starvedMidStream) {
        underruns += 1;
        rebufferLead = Math.min(PCM_REBUFFER_MAX_SECONDS, rebufferLead * 2);
      } else {
        // New utterance (or first frame): the server prebuffer is
        // the cushion; start from the base lead, never an adapted
        // one carried over from a previous turn.
        rebufferLead = PCM_REBUFFER_LEAD_SECONDS;
      }
      startAt = ctx.currentTime + rebufferLead;
    }
    hasPlayed = true;
    lastFrameAt = ctx.currentTime;
    sources.add(source);
    source.onended = () => sources.delete(source);
    source.start(startAt);
    playhead = startAt + buffer.duration;
  }

  function flush() {
    for (const source of sources) {
      try {
        source.onended = null;
        source.stop();
      } catch {
        /* مصدر خلّص خلاص — مفيش حاجة تتسكّت */
      }
      try {
        source.disconnect();
      } catch {
        /* نفس الكلام */
      }
    }
    sources.clear();
    playhead = context ? context.currentTime : 0;
    underruns = 0;
    hasPlayed = false;
    lastFrameAt = null;
    rebufferLead = PCM_REBUFFER_LEAD_SECONDS;
  }

  function stop() {
    flush();
    if (context) {
      context.close();
      context = null;
    }
    playhead = 0;
  }

  return {
    play,
    stop,
    flush,
    prime,
    resume: prime,
    stats: () => ({ underruns, rebufferLeadSeconds: rebufferLead }),
    isSuspended: () => Boolean(context && context.state === "suspended"),
  };
}

/** سطر من الكلام اللي السيرفر بيبعته على نفس سوكت الصوت.
 *
 *  السوكت كان بيشيل صوت بس، فالشاشة كانت كرة بتتنور من غير كلمة واحدة: المتصل بيسمع
 *  إجابة ومش عارف المساعد فهم إيه. السيرفر بقى بيبعت إطارين نصيين لكل turn — كلام
 *  المتصل والإجابة — والقراءة هنا بترفض أي حاجة مش من الشكل ده بدل ما تخمّن.
 */
export function parseTranscriptFrame(data) {
  if (typeof data !== "string") return null;
  let payload;
  try {
    payload = JSON.parse(data);
  } catch {
    return null;
  }
  if (!payload || payload.type !== "transcript") return null;
  const text = typeof payload.text === "string" ? payload.text.trim() : "";
  if (!text) return null;
  const role = payload.role === "assistant" ? "assistant" : payload.role === "user" ? "user" : null;
  if (!role) return null;
  // Interim captions are not messages: a partial line is only ever shown as a
  // caption while the speaker is still talking, and the final frame (or the
  // server's saved turn) is what lands in the thread. A frame with no status is
  // a completed turn, the only kind the server sent before partials existed.
  const status = payload.status === "partial" ? "partial" : "final";
  // The turn's render blocks (chart/kpi/…) ride the final frame: voice and
  // chat are one system, so the chart the stored turn will carry is shown on
  // the call screen while the headline is spoken. Blocks are passed through
  // untouched — the block vocabulary is validated by its renderer, and a
  // malformed entry renders nothing there.
  const blocks = status === "final" ? payload.blocks?.filter((b) => b && typeof b === "object") : null;
  return { role, text, status, ...(blocks?.length ? { blocks } : {}) };
}

/** إطار التركيز البصري اللي السيرفر بيبعته: «ورّي المالك العنصر ده».
 *  نفس انضباط إطار الكلام: شكل واحد مقبول، والباقي بيترفض من غير تخمين. */
export function parseVisualFocusFrame(data) {
  if (typeof data !== "string") return null;
  let payload;
  try {
    payload = JSON.parse(data);
  } catch {
    return null;
  }
  if (!payload || payload.type !== "visual_focus") return null;
  const deck = typeof payload.deck === "string" ? payload.deck.trim() : "";
  if (!deck) return null;
  const itemId =
    payload.item_id == null || payload.item_id === "" ? null : String(payload.item_id);
  return { deck, itemId };
}

/** إطار الجاهزية من السيرفر: السوكت فتح لا يعني أن أحدًا يسمع بعد —
 *  وحدة الصوت قد تكون ما زالت تُبنى. LIVE لا تُعلن إلا بهذا الإطار. */
export function parseCallReadyFrame(data) {
  if (typeof data !== "string") return null;
  let payload;
  try {
    payload = JSON.parse(data);
  } catch {
    return null;
  }
  if (!payload || payload.type !== "call_ready") return null;
  return { type: "call_ready" };
}

/** إطار إيقاف التشغيل من السيرفر: المقاطعة/التسليم/القفل فضّى طابور
 *  الصوت عنده، واللي اتجدول هنا لازم يتسكّت فوراً بدل ما يكمّل فوق
 *  كلام المتصل. شكل واحد مقبول، والباقي بيترفض من غير تخمين. */
export function parsePlaybackStopFrame(data) {
  if (typeof data !== "string") return null;
  let payload;
  try {
    payload = JSON.parse(data);
  } catch {
    return null;
  }
  if (!payload || payload.type !== "playback_stop") return null;
  return { type: "playback_stop" };
}

/** إطار السياق البصري اللي بنبعته: المالك شايف إيه دلوقتي بالكامل —
 *  الـdeck المفتوح، الكارت المركّز، اللي بيطلّوا على شماله ويمينه،
 *  والبحث ومكانه بين الكروت الظاهرة. مراجع بس، من غير أي رقم من
 *  عندنا: السيرفر بيحلّ كل كارت لبياناته الحقيقية وقت الرد.
 *  null معناها صريحة: مفيش كروت معروضة دلوقتي. */
export function visualContextFrame(context) {
  return JSON.stringify({
    type: "visual_context",
    deck: context?.deck ?? null,
    item_id: context?.itemId ?? null,
    left_id: context?.leftId ?? null,
    right_id: context?.rightId ?? null,
    query: context?.query ?? "",
    count: context?.count ?? null,
    position: context?.position ?? null,
    state: context?.state ?? (context?.deck ? "ready" : null),
  });
}

/** تذكرة الستريم: 60 ثانية، جلسة واحدة، وتتحوّل مرة واحدة على السيرفر. */
export async function requestStreamTicket(sessionId, { apiFn = api } = {}) {
  const ticket = await apiFn(`/voice/sessions/${sessionId}/stream-ticket`, { method: "POST" });
  if (!ticket?.ticket || !ticket?.path) return null;
  return ticket;
}

/** مكالمة واحدة من أولها لآخرها. بيرجّع handle فيه stop() والحالة الحالية. */
export async function startBrowserCall({
  sessionId,
  apiFn = api,
  wsFactory = defaultWsFactory,
  micFactory = createMicSource,
  playerFactory = createPcmPlayer,
  onState = () => {},
  onSocket = () => {},
  onAudio = () => {},
  onLevel = () => {},
  onNeedsGesture = () => {},
  onMicError = () => {},
  onTranscript = () => {},
  onVisualFocusRequest = () => {},
  openTimeoutMs = 8000,
  readyTimeoutMs = 25000,
  reconnectAttempts = RECONNECT_ATTEMPTS,
  reconnectDelayMs = RECONNECT_DELAY_MS,
} = {}) {
  const state = { value: STREAM_STATE.IDLE };
  const setState = (next, message) => {
    state.value = next;
    onState(next, message ?? describeStreamState(next));
  };

  if (!sessionId) {
    setState(STREAM_STATE.NOT_FOUND);
    return { stop: () => {}, interrupt: () => {}, sendVisualContext: () => {}, get state() { return state.value; } };
  }

  setState(STREAM_STATE.OPENING);
  let ticket;
  try {
    ticket = await requestStreamTicket(sessionId, { apiFn });
  } catch (error) {
    setState(streamStateForStatus(error?.status ?? error?.response?.status));
    return { stop: () => {}, interrupt: () => {}, sendVisualContext: () => {}, get state() { return state.value; } };
  }
  if (!ticket) {
    setState(STREAM_STATE.UNAVAILABLE);
    return { stop: () => {}, interrupt: () => {}, sendVisualContext: () => {}, get state() { return state.value; } };
  }

  const mic = micFactory();
  const player = playerFactory();
  // Prime the speaker now, while the opening click is still the
  // document's freshest gesture; waiting for the first answer frame
  // is how a suspended context silently swallows the greeting.
  try {
    player.prime?.()?.catch?.(() => {});
  } catch {
    /* play() resumes again on the first frame */
  }
  let socket = null;
  let stopped = false;
  // One retry owner: every close/cleanup bumps the generation, and a
  // scheduled reopen that wakes under a newer generation does nothing.
  // Without it, close-before-ready during a reconnect scheduled a
  // second reopen while the first failure path cleaned up — a zombie
  // paid pipeline no handle could close.
  let generation = 0;
  let reopening = false;
  const readyWaiters = new Set();
  const settleReadyWaiters = (value) => {
    for (const resolve of readyWaiters) resolve(value);
    readyWaiters.clear();
  };
  // Muted means the mic still runs but its chunks never leave the browser: the
  // caller stays in the call and can unmute without re-asking for the mic.
  let muted = false;
  const setMuted = (next) => {
    muted = Boolean(next);
  };

  // What the owner is looking at (visual assistant). Remembered here, not
  // just sent: a reconnect opens a fresh socket on the same session, and
  // the server must hear the current focus again or the assistant goes
  // blind mid-conversation. Setting it while the socket is down only
  // stores it — reopen() resends it once the new socket is open.
  // undefined = لسه ما اتبعتش حالة شاشة أصلاً؛ null = اتقالت صريحة
  // «مفيش كروت معروضة». الفرق مهم مع إعادة الاتصال: الحالة المقفولة
  // بتتبعت تاني على السوكت الجديد عشان المساعد ما يفضلش فاكر كروت
  // اتقفلت، واللي ما اتقالش أصلاً ما بيتبعتش.
  let visualContext;
  const sendVisualContext = (context) => {
    visualContext = context?.deck
      ? {
          deck: context.deck,
          itemId: context.itemId ?? null,
          leftId: context.leftId ?? null,
          rightId: context.rightId ?? null,
          query: context.query ?? "",
          count: context.count ?? null,
          position: context.position ?? null,
          state: context.state ?? "ready",
        }
      : null;
    try {
      if (socket && socket.readyState === 1) socket.send(visualContextFrame(visualContext));
    } catch {
      /* السياق محفوظ وهيتبعت مع إعادة الاتصال */
    }
  };

  // المايك الأول وبعدين السوكت: الشاشة كانت بتقول "قناة الصوت: متصلة" والمايك لسه معلّق
  // على نافذة إذن المتصفح، فنفتح جلسة صوتية مدفوعة لشخص مستحيل يسمعه. لو الإذن مرفوض أو
  // ما اتجاوبش، بنفشل قبل أي حجز وبنقول السبب.
  try {
    await mic.start(
      (chunk) => {
        if (muted) return;
        if (socket && socket.readyState === 1) socket.send(chunk);
      },
      (level) => onLevel({ mic: level })
    );
  } catch (error) {
    // The failure state carries WHY the mic failed, not just that the call
    // failed: a denied mic needs "allow it from the lock icon", a missing
    // mic needs a different fix, and the generic "could not open the mic or
    // connect" line tells the owner neither. The provider wipes micError
    // when the call ends, so the message — not the code — is what survives
    // to the composer, the circle and the full-screen view.
    const code = error?.code || "mic_failed";
    onMicError({ code });
    setState(
      STREAM_STATE.FAILED,
      MIC_ERROR_TEXT[code] ?? describeStreamState(STREAM_STATE.FAILED),
    );
    mic.stop();
    try {
      player.stop();
    } catch {
      /* primed context must not leak across mic-denied attempts */
    }
    return { stop: () => mic.stop(), interrupt: () => {}, sendVisualContext: () => {}, get state() { return state.value; } };
  }

  const cleanup = () => {
    if (stopped) return;
    stopped = true;
    generation += 1;
    settleReadyWaiters(false);
    try {
      mic.stop();
    } catch {
      /* المايك بيتقفل حتى لو فشل */
    }
    try {
      player.stop();
    } catch {
      /* نفس الحكاية للسمّاعة */
    }
    try {
      // CONNECTING too: a socket left to finish its handshake after
      // FAILED/CLOSED opens a paid pipeline nobody owns.
      if (socket && socket.readyState !== 3) socket.close(1000);
    } catch {
      /* القفل مش هيفشل المكالمة */
    }
    socket = null;
  };

  try {
    socket = await wsFactory(`${websocketUrl(ticket.path)}?ticket=${encodeURIComponent(ticket.ticket)}`);
  } catch {
    setState(STREAM_STATE.FAILED);
    cleanup();
    return { stop: cleanup, interrupt: () => {}, sendVisualContext: () => {}, get state() { return state.value; } };
  }

  // صوت المساعد: كل دلتا PCM16 بتتعدّ قبل ما تتشغّل. العدّاد هو الدليل إن الصوت راجع
  // فعلاً — من غيره "أنت تتحدث الآن" بتثبت إن السوكت فتح بس، مش إن حد سمع حاجة.
  const audio = { frames: 0, bytes: 0 };
  // Readiness is the server's word, not the socket's: call_ready (or
  // the first audio/transcript, which proves the same thing) is what
  // turns OPENING into LIVE. A cold voice unit takes seconds to build
  // after the upgrade; announcing LIVE at socket-open had the caller
  // talking into a bounded buffer nobody was draining yet.
  let callReady = false;
  const markReady = (from) => {
    if (stopped || (from && socket && from !== socket)) return;
    if (callReady) return;
    callReady = true;
    settleReadyWaiters(true);
  };
  const waitForReady = (from) => {
    if (callReady && (!from || from === socket)) return Promise.resolve(true);
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        readyWaiters.delete(done);
        resolve(false);
      }, readyTimeoutMs);
      const done = (value) => {
        clearTimeout(timer);
        resolve(value);
      };
      readyWaiters.add(done);
    });
  };
  const onMessage = (event, from) => {
    if (typeof event?.data === "string") {
      // إطار نصي: كلام مش صوت. ما بيدخلش السمّاعة ولا بيتحسب في عدّاد الحزم.
      if (parseCallReadyFrame(event.data)) {
        markReady(from);
        onSocket({ type: "ready" });
        return;
      }
      if (parsePlaybackStopFrame(event.data)) {
        try {
          if (typeof player.flush === "function") player.flush();
          else player.stop();
        } catch {
          /* الصوت بيتوقف حتى لو حصل خطأ */
        }
        return;
      }
      const line = parseTranscriptFrame(event.data);
      if (line) {
        markReady(from);
        onTranscript(line);
        return;
      }
      const focus = parseVisualFocusFrame(event.data);
      if (focus) onVisualFocusRequest(focus);
      return;
    }
    if (!(event?.data instanceof ArrayBuffer)) return;
    markReady(from);
    audio.frames += 1;
    audio.bytes += event.data.byteLength;
    try {
      player.play(event.data);
    } finally {
      onAudio({ frames: audio.frames, bytes: audio.bytes });
      // نفس الحزمة اللي بتتسمع هي اللي بتنوّر الكرة: مستوى الصوت الحقيقي مش مؤقّت.
      onLevel({ assistant: pcm16Level(event.data) });
    }
  };
  const firstSocket = socket;
  socket.onmessage = (event) => onMessage(event, firstSocket);
  socket.binaryType = "arraybuffer";

  // مكالمة "شغالة" معناها السوكت مفتوح فعلاً. قبل كده كنا بنعلن LIVE بعد ما المايك
  // يفتح، فالشاشة كانت بتقول "أنت تتحدث الآن" والسوكت لسه معلّق في الهاندشيك من غير
  // ما يوصل للسيرفر — والفرق بين الاتنين هو الفرق بين صوت بيشتغل وواجهة بتكدب.
  let closeCode = null;
  let resolveOpen;
  const opened = new Promise((resolve) => {
    resolveOpen = resolve;
  });
  const timer = setTimeout(() => resolveOpen(socket.readyState === 1), openTimeoutMs);
  const settle = (value) => {
    clearTimeout(timer);
    resolveOpen(value);
  };

  // محاولات إعادة الاتصال المتبقية. بتتصفّر لما السوكت يرجع، فمكالمة طويلة بتقدر تستحمل
  // أكتر من هزة واحدة من غير ما تتحول لمحاولات لا نهائية.
  let reconnectsLeft = reconnectAttempts;
  // الصوت كان شغال فعلًا قبل القفل؟ بيفرق بين "المكالمة وقعت" و"ما بدأتش".
  let wasLive = false;
  // السوكت الأول لو قفل قبل ما يفتح، إعادة الاتصال بتشتغل بدل ما المكالمة تفشل من أول هزة.
  let retryPending = false;
  let resolveRetry = null;
  const retryDone = new Promise((resolve) => {
    resolveRetry = resolve;
  });

  /** سوكت اتقفل: يا إما إحنا اللي قفلناه، يا إما الشبكة، يا إما رفض نهائي. */
  const onSocketClose = (from, code) => {
    closeCode = code ?? null;
    onSocket({ type: "close", code: closeCode });
    if (stopped || from !== socket) return;
    socket = null;
    callReady = false;
    settleReadyWaiters(false);
    if (reopening) {
      // The in-flight reopen owns the retry decision: its ready/open
      // wait just resolved false, and scheduleReconnect's callback
      // decides whether another attempt remains. Scheduling here too
      // is how a second reopen outlived terminal cleanup.
      return;
    }
    if (FATAL_CLOSE_CODES.has(closeCode) || reconnectsLeft <= 0) {
      cleanup();
      setState(stateForUnexpectedClose({ code: closeCode, wasLive }));
      resolveRetry?.(false);
      return;
    }
    scheduleReconnect();
  };

  const scheduleReconnect = () => {
    // نفس الجلسة: تذكرة جديدة ومسار صوت جديد، والترانسكريبت والسياق زي ما هما.
    reconnectsLeft -= 1;
    retryPending = true;
    setState(STREAM_STATE.OPENING);
    const gen = generation;
    setTimeout(async () => {
      if (stopped || gen !== generation) return;
      reopening = true;
      let back = false;
      try {
        back = await reopen(gen);
      } finally {
        reopening = false;
      }
      if (stopped || gen !== generation) return;
      if (back) {
        retryPending = false;
        wasLive = true;
        setState(STREAM_STATE.LIVE);
        resolveRetry?.(true);
        return;
      }
      if (!FATAL_CLOSE_CODES.has(closeCode) && reconnectsLeft > 0) {
        scheduleReconnect();
        return;
      }
      retryPending = false;
      cleanup();
      setState(stateForUnexpectedClose({ code: closeCode, wasLive }));
      resolveRetry?.(false);
    }, reconnectDelayMs);
  };

  /** فتح سوكت جديد على نفس الجلسة، بنفس المايك ونفس السمّاعة. */
  async function reopen(gen) {
    const stale = () => stopped || gen !== generation;
    let granted = null;
    try {
      granted = await requestStreamTicket(sessionId, { apiFn });
    } catch {
      return false;
    }
    if (!granted || stale()) return false;
    let next;
    try {
      next = await wsFactory(
        `${websocketUrl(granted.path)}?ticket=${encodeURIComponent(granted.ticket)}`
      );
    } catch {
      return false;
    }
    if (stale()) {
      try {
        next.onmessage = null;
        next.onclose = null;
        if (next.readyState !== 3) next.close(1000);
      } catch {
        /* socket already gone */
      }
      return false;
    }
    socket = next;
    callReady = false;
    next.binaryType = "arraybuffer";
    next.onmessage = (event) => onMessage(event, next);
    next.onerror = () => onSocket({ type: "error" });
    next.onclose = (event) => onSocketClose(next, event?.code ?? null);
    const isOpen = await new Promise((resolve) => {
      const wait = setTimeout(() => resolve(next.readyState === 1), openTimeoutMs);
      const done = (value) => {
        clearTimeout(wait);
        resolve(value);
      };
      next.onopen = () => {
        onSocket({ type: "reopen" });
        done(true);
      };
      next.onerror = () => {
        onSocket({ type: "error" });
        done(false);
      };
      // Close-before-open settles the wait now, not at open timeout.
      const handleClose = next.onclose;
      next.onclose = (event) => {
        handleClose(event);
        done(false);
      };
      if (next.readyState === 1) {
        onSocket({ type: "reopen" });
        done(true);
      }
    });
    if (!isOpen || stale()) {
      if (!stale() && socket === next) socket = null;
      try {
        // Our own close must not overwrite the real close code:
        // a never-opened call ends FAILED, not «تم إنهاء المكالمة».
        next.onmessage = null;
        next.onclose = null;
        if (next.readyState !== 3) next.close(1000);
      } catch {
        /* socket already gone */
      }
      return false;
    }
    // Socket-open is not listening: the rebuilt unit must say ready
    // (or speak) before this call is LIVE again.
    if (!(await waitForReady(next)) || stale()) {
      if (!stale() && socket === next) socket = null;
      try {
        next.onmessage = null;
        next.onclose = null;
        if (next.readyState !== 3) next.close(1000);
      } catch {
        /* socket already gone */
      }
      return false;
    }
    // الاتصال رجع: محاولات الإعادة بتترجع كاملة للمرة الجاية.
    reconnectsLeft = reconnectAttempts;
    // والتركيز البصري بيتبعت تاني على السوكت الجديد، وإلا المساعد يفقد
    // عينه على اللي المالك شايفه بعد أول هزة شبكة.
    if (visualContext !== undefined) {
      try {
        next.send(visualContextFrame(visualContext));
      } catch {
        /* هيتبعت مع أي إعادة اتصال جاية */
      }
    }
    return true;
  }

  firstSocket.onopen = () => {
    onSocket({ type: "open" });
    settle(true);
  };
  firstSocket.onerror = () => {
    onSocket({ type: "error" });
    settle(false);
  };
  firstSocket.onclose = (event) => {
    settle(false);
    onSocketClose(firstSocket, event?.code ?? null);
  };
  // سوكت اتبنى مفتوح خلاص (بينضرب في التستات وفي متصفحات نادرة): مفيش استنى.
  if (socket.readyState === 1) {
    onSocket({ type: "open" });
    settle(true);
  }

  const makeHandle = () => ({
    stop: () => {
      cleanup();
      setState(STREAM_STATE.CLOSED);
    },
    resumeMic: async () => {
      try {
        await mic.resume?.();
      } catch {
        /* الفشل هنا معناه المايك لسه ساكت، والشاشة بتفضل تقول كده */
      }
      try {
        await player.resume?.();
      } catch {
        /* السمّاعة كذلك: المحاولة التالية مع أول إطار صوت */
      }
      return !mic.isSuspended?.() && !player.isSuspended?.();
    },
    get audio() {
      return { frames: audio.frames, bytes: audio.bytes };
    },
    mute: setMuted,
    sendVisualContext,
    get muted() {
      return muted;
    },
    interrupt: () => {
      // Barge-in: silence the speaker now, and tell the server to drop the rest
      // of the model's turn. The call stays open — the caller is still talking.
      try {
        player.flush ? player.flush() : player.stop();
      } catch {
        /* الصوت بيتوقف حتى لو حصل خطأ */
      }
      try {
        if (socket && socket.readyState === 1) {
          socket.send(JSON.stringify({ type: "interrupt" }));
        }
      } catch {
        /* لو الإرسال فشل، المكالمة مكمّلة زي ما هي */
      }
    },
    get state() {
      return state.value;
    },
  });

  const openedOk = await opened;
  // LIVE means the unit is listening, not that the upgrade completed.
  const readyOk = openedOk ? await waitForReady(socket) : false;
  if (!readyOk) {
    // السوكت قفل قبل الجاهزية وفي محاولة إعادة مجدولة: بنستناها بدل ما نعلن الفشل.
    if (retryPending && (await retryDone)) {
      wasLive = true;
      setState(STREAM_STATE.LIVE);
      return makeHandle();
    }
    onSocket({ type: "unopened", code: closeCode });
    if (!stopped) {
      setState(
        closeCode === null && openedOk
          ? STREAM_STATE.UNAVAILABLE
          : closeCode === null
            ? STREAM_STATE.FAILED
            : streamStateForClose(closeCode),
      );
    }
    cleanup();
    return { stop: cleanup, interrupt: () => {}, sendVisualContext: () => {}, get state() { return state.value; } };
  }

  // المتصفح بيعلّق الـAudioContext قبل أي تفاعل، فالمايك بيفضل ساكت من غير أي خطأ.
  // الإشارة دي بتخلّي الشاشة تطلب دوسة بدل ما تعلن إن المكالمة شغالة وصوت المستخدم مش واصل.
  if (mic.isSuspended?.() || player.isSuspended?.()) onNeedsGesture({ reason: "suspended" });

  wasLive = true;
  setState(STREAM_STATE.LIVE);
  return makeHandle();
}
