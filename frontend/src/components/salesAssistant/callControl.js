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
]);

export function createCallController({
  openSession,
  startCall,
  resetSession = null,
  onChange = () => {},
  onEnd = () => {},
  onSession = () => {},
}) {
  let handle = null;
  let calling = false;
  let lastError = null;
  let lastState = STREAM_STATE.IDLE;
  // كل محاولة مكالمة ليها رقم. الرسائل اللي بترجع من محاولة قديمة بتتجاهل، والخطأ
  // بيتصفّر مع كل محاولة جديدة: رسالة فشل واحدة مكانتش تفضل معروضة على مكالمة شغالة.
  let attempt = 0;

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
      publish(false);
      onEnd();
      return;
    }
    const mine = ++attempt;
    lastError = null;
    lastState = STREAM_STATE.IDLE;
    publish(true);
    const onState = (state, message) => {
      // حالة متأخرة من محاولة سابقة: مش من حقها تحكي عن المكالمة الشغالة.
      if (mine !== attempt) return;
      lastState = state;
      if (state === STREAM_STATE.LIVE) {
        // نجحت: رسالة فشل قديمة مش من حقها تفضل على الشاشة.
        lastError = null;
        publish(true);
        return;
      }
      if (ENDED.has(state)) {
        handle = null;
        publish(false, state === STREAM_STATE.CLOSED ? null : message);
        onEnd();
      }
    };
    const begin = async () => {
      const opened = await openSession();
      // الجلسة بترجّع المحادثة اللي بتملكها. الشاشة الفاضية بتبنّاها عشان الترانسكريبت
      // اللي بيتكتب أثناء الكلام يظهر في نفس الشاشة مش في محادثة مخفية.
      const sessionId = opened?.sessionId ?? opened;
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
    stop() {
      handle?.stop();
      handle = null;
      calling = false;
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
