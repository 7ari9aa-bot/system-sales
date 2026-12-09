/** مفتاح واحد لكل سؤال، بيفضل هو هو لو السؤال اتبعت تاني — عشان السيرفر يعرف إنه نفس
 *  السؤال مش سؤال جديد.
 *
 *  المفتاح كان بيتولّد من `Date.now()` مع كل إرسال، فأي إعادة محاولة بعد timeout كانت
 *  بتوصل للسيرفر بمفتاح جديد: يتحسب turn تاني، ويتخصم مرتين، والمستخدم يشوف إجابتين
 *  لنفس السؤال. المفتاح هنا مربوط بالسؤال نفسه وبيفضل محفوظ لحد ما ينجح، وبعد النجاح
 *  بيتشال — فسؤالين متطابقين في وقتين مختلفين يفضلوا turnين عاديين.
 */
export function createTurnKeys({ now = () => Date.now() } = {}) {
  const held = new Map();
  // رقم متسلسل: الوقت لوحده بيكرّر المفتاح لو سؤالين اتبعتوا في نفس المللي ثانية.
  let sequence = 0;
  const idOf = (threadId, content) => `${threadId ?? "new"}|${content}`;

  return {
    keyFor({ threadId, content }) {
      const id = idOf(threadId, content);
      const existing = held.get(id);
      if (existing) return existing;
      sequence += 1;
      const key = `${threadId ?? "new"}:${now()}:${sequence}`;
      held.set(id, key);
      return key;
    },
    /** السؤال اترد عليه: مفتاحه بيتشال عشان نفس السؤال بعد كده يبقى turn جديد. */
    /** الثريد اتعمل: المفتاح يتنقل من "new" لرقم الثريد عشان release يلاقيه. */
    move({ fromThreadId, toThreadId, content }) {
      const from = idOf(fromThreadId, content);
      const key = held.get(from);
      if (!key) return;
      held.delete(from);
      held.set(idOf(toThreadId, content), key);
    },
    release({ threadId, content }) {
      held.delete(idOf(threadId, content));
    },
    get size() {
      return held.size;
    },
  };
}
