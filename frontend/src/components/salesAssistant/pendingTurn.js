/** مين شغال دلوقتي، وسطر مين بيتشال.
 *
 *  الطلب المعلّق بيخص ثريد واحد، لكن الحالة كانت global: أي سؤال في أي محادثة كان بيقفل
 *  الكومبوزر ويوري مؤشر التفكير في المحادثة المفتوحة — حتى لو هي مش اللي بتسأل. القواعد هنا
 *  من غير React عشان تتست لوحدها.
 */

/** هل الثريد المفتوح دلوقتي هو اللي مستني رد؟ */
export function busyThread({ activeId = null, creating = false, sending = false, pendingId = null } = {}) {
  // إنشاء ثريد أول مرة بيحصل على الشاشة الفاضية، فالتجميد هناك بس.
  if (creating) return (activeId ?? null) === null;
  if (!sending) return false;
  return (pendingId ?? null) === (activeId ?? null);
}

/** سطر السؤال المتفائل بيتشال من ثريده هو، مش من أي ثريد تاني. */
export function clearOutgoingFor(current, threadId) {
  if (!current) return current;
  return (current.threadId ?? null) === (threadId ?? null) ? null : current;
}
