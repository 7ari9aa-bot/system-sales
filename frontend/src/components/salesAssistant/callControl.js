/** حالة زر المكالمة في الكومبوزر، من غير React — عشان تتست لوحدها.
 *
 *  الزر بيعمل حاجة واحدة: يفتح جلسة صوت ويبدأ المكالمة، أو يقفلها. الرفض من السيرفر
 *  بيظهر كرسالة، والزر بيرجع مش شغّال — مفيش حالة "متصل" كدابة.
 */
import { STREAM_STATE } from "../../voice/browserCall";

const ENDED = new Set([
  STREAM_STATE.REFUSED,
  STREAM_STATE.UNAVAILABLE,
  STREAM_STATE.NOT_FOUND,
  STREAM_STATE.FAILED,
  STREAM_STATE.CLOSED,
  // انقطاع وسط المكالمة: رسالته بتوصل للمتصل، مش زي CLOSED اللي معناها إنه هو اللي قفل.
  STREAM_STATE.DROPPED,
]);

/** سبب القفل اللي بيتسجّل على الجلسة، من الحالة اللي وصلت ومن مسار المكالمة. */
export function closeReasonFor(state, wasLive = false) {
  if (state === STREAM_STATE.CLOSED) return "caller_hangup";
  return wasLive ? "call_failed" : "setup_failed";
}

export function createCallController({
  openSession,
  startCall,
  resetSession = null,
  endSession = null,
  onChange = () => {},
  onEnd = () => {},
  onSession = () => {},
}) {
  let handle = null;
  // الجلسة اللي المكالمة دي ماشية عليها، وهل اتقفلت على السيرفر خلاص. السوكت لما بيتقفل
  // بيسيب سجل الجلسة مفتوح، فالمكالمة اللي خلصت لازم تتقفل من عندنا مرة واحدة بس.
  let liveSessionId = null;
  let sessionClosed = false;
  let calling = false;
  let lastError = null;
  let lastState = STREAM_STATE.IDLE;
  // هل الصوت اشتغل في المحاولة دي؟ الفرق بين فشل إعداد وفشل وسط مكالمة: الاتنين بيسيبوا
  // جلسة مفتوحة على السيرفر، لكن واحد معناه «ما بدأتش» والتاني «بدأت ووقعت في النص».
  let wasLive = false;
  // كل محاولة مكالمة ليها رقم. الرسائل اللي بترجع من محاولة قديمة بتتجاهل، والخطأ
  // بيتصفّر مع كل محاولة جديدة: رسالة فشل واحدة مكانتش تفضل معروضة على مكالمة شغالة.
  let attempt = 0;
  // Visual screen state set before the handle exists (or between
  // attempts) is kept and flushed the moment a live handle lands.
  // undefined = never said; null = said explicitly («مفيش كروت معروضة»)
  // and must still flush, or a fresh call's assistant never hears it.
  let pendingVisualContext;

  const endSessionOnce = (reason) => {
    if (!liveSessionId || sessionClosed) return;
    sessionClosed = true;
    try {
      const pending = endSession?.({ sessionId: liveSessionId, reason });
      if (pending && typeof pending.catch === "function") pending.catch(() => {});
    } catch {
      /* المكالمة خلصت خلاص: تسجيل النهاية مش بيفشّل الواجهة */
    }
  };

  const publish = (next, error = null) => {
    calling = next;
    if (error) lastError = error;
    onChange({ calling, error: error ?? lastError, state: lastState });
  };

  async function toggle() {
    // دوسة تانية ولسه بنتصل: محاولة تانية معناها مكالمة تانية مدفوعة ومايك مفتوح،
    // فبنرفضها هنا بدل ما نعتمد على handle اللي لسه null لحظة الاتصال.
    if (calling && !handle) return;
    if (handle) {
      handle.stop();
      handle = null;
      pendingVisualContext = undefined;
      endSessionOnce("caller_hangup");
      publish(false);
      onEnd();
      return;
    }
    const mine = ++attempt;
    lastError = null;
    lastState = STREAM_STATE.IDLE;
    wasLive = false;
    liveSessionId = null;
    sessionClosed = false;
    publish(true);
    const onState = (state, message) => {
      // حالة متأخرة من محاولة سابقة: مش من حقها تحكي عن المكالمة الشغالة.
      if (mine !== attempt) return;
      lastState = state;
      if (state === STREAM_STATE.LIVE) {
        // نجحت: رسالة فشل قديمة مش من حقها تفضل على الشاشة.
        wasLive = true;
        lastError = null;
        publish(true);
        return;
      }
      if (ENDED.has(state)) {
        handle = null;
        pendingVisualContext = undefined;
        // سبب القفل بيقول للسيرفر إيه اللي حصل بالظبط: المتصل قفل (caller_hangup)، أو
        // المكالمة وقعت بعد ما الصوت كان شغال (call_failed)، أو ما بدأتش أصلاً
        // (setup_failed). التلاتة بيسيبوا جلسة مفتوحة لو محدش قال للسيرفر إنها خلصت،
        // وتسمية الفشل setup_failed كانت بتخلي انقطاع وسط المكالمة يبان زي مايك مرفوض.
        // جلسة مش موجودة أصلاً مفيش حاجة تتقفل فيها.
        if (state !== STREAM_STATE.NOT_FOUND) {
          endSessionOnce(closeReasonFor(state, wasLive));
        }
        publish(false, state === STREAM_STATE.CLOSED ? null : message);
        onEnd();
      }
    };
    const begin = async () => {
      const opened = await openSession();
      // الجلسة بترجّع المحادثة اللي بتملكها. الشاشة الفاضية بتبنّاها عشان الترانسكريبت
      // اللي بيتكتب أثناء الكلام يظهر في نفس الشاشة مش في محادثة مخفية.
      const sessionId = opened?.sessionId ?? opened;
      liveSessionId = sessionId ?? null;
      if (opened?.threadId) onSession({ threadId: opened.threadId });
      return startCall({ sessionId, onState });
    };
    let call;
    try {
      call = await begin();
      if (mine !== attempt) {
        // محاولة تانية بدأت وده رد المحاولة القديمة: بنقفلها بدل ما نعلّقها.
        call?.stop?.();
        return;
      }
      // الجلسة المحفوظة بقت مش موجودة (متجر تاني، أو جلسة اتقفلت من زمان): بنرميها
      // وبنفتح جلسة جديدة مرة واحدة بدل ما نعرض رسالة والزر مايشتغلش خالص.
      if (call?.state === STREAM_STATE.NOT_FOUND && resetSession) {
        await resetSession();
        call = await begin();
      }
    } catch {
      publish(false, "تعذّر بدء المكالمة، يرجى المحاولة مرة أخرى.");
      return;
    }
    if (call?.state === STREAM_STATE.LIVE) {
      handle = call;
      if (pendingVisualContext !== undefined) handle.sendVisualContext?.(pendingVisualContext);
      return;
    }
    // السيرفر رفض قبل ما الصوت يبدأ: مفيش handle يتقفل، بس الزر مش شغّال.
    call?.stop?.();
    handle = null;
    if (!lastError) publish(false);
  }

  return {
    toggle,
    /** بارج-إن: العميل بيتكلم فوق المساعد. المكالمة بتفضل مفتوحة. */
    interrupt() {
      if (!handle?.interrupt) return false;
      handle.interrupt();
      return true;
    },
    /** كتم المايك من غير ما المكالمة تقع. */
    mute(next) {
      handle?.mute?.(next);
    },
    /** اللي المالك شايفه دلوقتي (المساعد البصري)، أو null لما مفيش كروت معروضة. */
    sendVisualContext(context) {
      pendingVisualContext = context ?? null;
      handle?.sendVisualContext?.(pendingVisualContext);
    },
    stop() {
      handle?.stop();
      handle = null;
      pendingVisualContext = undefined;
      calling = false;
      // قفل الشاشة أو الخروج من الصفحة: الجلسة بتتقفل على السيرفر كمان، مش السوكت بس.
      endSessionOnce("caller_hangup");
    },
    /** المايك اللي المتصفح علّقه: أول دوسة بترجّعه، وبترجّع هل نجح. */
    async resumeMic() {
      if (!handle?.resumeMic) return false;
      return handle.resumeMic();
    },
    /** حزم صوت المساعد اللي وصلت فعلاً — صفر معناها مفيش صوت راجع. */
    get audio() {
      return handle?.audio ?? { frames: 0, bytes: 0 };
    },
    get calling() {
      return calling;
    },
  };
}
