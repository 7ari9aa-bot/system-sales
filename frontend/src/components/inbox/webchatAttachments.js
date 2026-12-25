// What staff may attach to a website-chat conversation, checked in the
// browser before upload. Mirrors backend webchat_media.py (the server
// re-checks the real bytes; this is a courtesy refusal, not the authority).

const MB = 1024 * 1024;

export const WEBCHAT_MAX_BYTES = {
  image: 10 * MB,
  video: 25 * MB,
  audio: 16 * MB,
  document: 25 * MB,
};

const KIND_BY_MIME = {
  "image/jpeg": "image", "image/png": "image", "image/gif": "image", "image/webp": "image",
  "video/mp4": "video", "video/webm": "video", "video/quicktime": "video",
  "audio/mpeg": "audio", "audio/mp4": "audio", "audio/ogg": "audio",
  "audio/wav": "audio", "audio/x-wav": "audio",
  "application/pdf": "document", "text/plain": "document",
  "application/msword": "document", "application/vnd.ms-excel": "document",
  "application/vnd.ms-powerpoint": "document",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "document",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "document",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation": "document",
};

export const WEBCHAT_ACCEPT = Object.keys(KIND_BY_MIME).join(",");

const MIME_BY_EXT = {
  jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", gif: "image/gif", webp: "image/webp",
  mp4: "video/mp4", webm: "video/webm", mov: "video/quicktime",
  mp3: "audio/mpeg", m4a: "audio/mp4", ogg: "audio/ogg", wav: "audio/wav",
  pdf: "application/pdf", txt: "text/plain", doc: "application/msword",
  xls: "application/vnd.ms-excel", ppt: "application/vnd.ms-powerpoint",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
};

export function mimeOfWebchatFile(file) {
  const declared = String(file?.type || "").split(";")[0].trim().toLowerCase();
  const normal = declared === "image/jpg" ? "image/jpeg" : declared;
  if (normal && normal !== "application/octet-stream") return normal;
  const ext = String(file?.name || "").split(".").pop().toLowerCase();
  return MIME_BY_EXT[ext] || normal;
}

const LABEL = {
  ar: { image: "الصورة", video: "الفيديو", audio: "الصوت", document: "الملف" },
  en: { image: "image", video: "video", audio: "audio file", document: "file" },
};

/** @returns {{ok: true, kind: string, mime: string} | {ok: false, error: string}} */
export function checkWebchatFile(file, { lang = "en" } = {}) {
  const ar = lang === "ar";
  const mime = mimeOfWebchatFile(file);
  const kind = KIND_BY_MIME[mime];
  if (!kind) {
    return {
      ok: false,
      error: ar
        ? "شات الموقع يستلم صور وفيديو وصوت وملفات PDF وأوفيس ونصوص بس."
        : "Website chat accepts images, video, audio, PDF, office and text files only.",
    };
  }
  if (!file.size) return { ok: false, error: ar ? "الملف فارغ." : "The file is empty." };
  if (file.size > WEBCHAT_MAX_BYTES[kind]) {
    const mb = WEBCHAT_MAX_BYTES[kind] / MB;
    return {
      ok: false,
      error: ar
        ? `الحد الأقصى لحجم ${LABEL.ar[kind]} في شات الموقع ${mb} ميجابايت.`
        : `A ${LABEL.en[kind]} can be at most ${mb} MB in website chat.`,
    };
  }
  return { ok: true, kind, mime };
}
