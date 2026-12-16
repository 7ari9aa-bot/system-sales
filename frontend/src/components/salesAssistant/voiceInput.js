/** Pure helpers for dictating a question. The browser does the listening (Web Speech API), so there
 *  is no server call, no key and no cost; this file only decides what is supported, which language
 *  to listen for, and how spoken text joins what the owner already typed. */

export function speechRecognitionCtor(win = typeof window !== "undefined" ? window : undefined) {
  if (!win) return null;
  return win.SpeechRecognition || win.webkitSpeechRecognition || null;
}

export const isVoiceSupported = (win) => speechRecognitionCtor(win) !== null;

/** The UI language picks the dictation language. Arabic dictation defaults to Egyptian Arabic. */
export function recognitionLang(uiLang) {
  return uiLang === "en" ? "en-US" : "ar-EG";
}

/** Append spoken text to the draft with one space between them; never drops what was typed. */
export function mergeDictation(base, spoken) {
  const b = (base ?? "").replace(/\s+$/, "");
  const s = (spoken ?? "").replace(/\s+/g, " ").trim();
  if (!s) return base ?? "";
  return b ? `${b} ${s}` : s;
}

/** حالة إملاء واحدة: اللي اتكتب بالإيد، والكلام اللي اتقال، والنص اللي في الصندوق دلوقتي.
 *
 *  الإملاء كان بيحتفظ بالنص اللي كان في الصندوق وقت الضغط بس، فكل نتيجة كلام كانت بترجّع
 *  الصندوق لـ"النص القديم + الكلام" — يعني أي كلمة يكتبها صاحب المحل وهو بيتكلم تتمسح.
 *  القاعدة هنا: المكتوب بالإيد هو الأصل، والكلام المنطوق كتلة واحدة بتتجمّع في الآخر.
 */
export function dictationState(base = "") {
  return { base: base ?? "", consumed: "", spoken: "", written: base ?? "" };
}

/** مسافات وسطر واحد: مكان الكتلة اللي اتشالت مايسيبش فراغ في نص الكلام. */
function tidy(text) {
  return (text ?? "").replace(/\s+/g, " ").trim();
}

/** الجزء الجديد من الكلام، لو اللي أقدم من ذلك اتقال فعلًا. */
function spokenSince(spoken, consumed) {
  if (!consumed) return spoken;
  return spoken.startsWith(consumed) ? spoken.slice(consumed.length) : spoken;
}

/** خطوة إملاء: بتاخد النص اللي في الصندوق والكلام المتراكم، وبترجّع النص الجديد والحالة الجديدة.
 *
 *  - لو الصندوق زي ما سايبينه: النص = اللي اتكتب + كل الكلام.
 *  - لو صاحب المحل كتب وهو بيتكلم: كلامه هو الأصل. بنشيل كتلة الكلام من مكانها ونرجّعها في
 *    الآخر، فما فيش كلمة بتتمسح وما فيش كلام بيتكرر.
 *  - لو عدّل جوه الكلام نفسه: نصه بيفضل زي ما هو، والكلام الجديد بس هو اللي بيتضاف.
 */
export function dictationStep(state, current, spoken) {
  const value = current ?? "";
  const said = (spoken ?? "").replace(/\s+/g, " ").trim();
  let base = state?.base ?? "";
  let consumed = state?.consumed ?? "";
  const shown = state?.spoken ?? "";

  if (value !== (state?.written ?? "")) {
    const at = shown ? value.lastIndexOf(shown) : -1;
    if (at >= 0) {
      base = tidy(`${value.slice(0, at)} ${value.slice(at + shown.length)}`);
      consumed = "";
    } else {
      base = value;
      consumed = shown;
    }
  }

  const text = mergeDictation(base, spokenSince(said, consumed));
  return { text, state: { base, consumed, spoken: said, written: text } };
}

/** Collapse a SpeechRecognition result list into { final, interim } text. */
export function readResults(results, fromIndex = 0) {
  let final = "";
  let interim = "";
  for (let i = fromIndex; i < results.length; i += 1) {
    const r = results[i];
    const text = r[0]?.transcript ?? "";
    if (r.isFinal) final += text;
    else interim += text;
  }
  return { final, interim };
}

/** Map a recognition error code to an i18n key, or null when it needs no message (user stopped). */
export function voiceErrorKey(code) {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "salesAssistant.voiceDenied";
    case "no-speech":
      return "salesAssistant.voiceNoSpeech";
    case "audio-capture":
      return "salesAssistant.voiceNoMic";
    case "aborted":
      return null;
    default:
      return "salesAssistant.voiceFailed";
  }
}
