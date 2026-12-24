import React, { useState } from "react";
import { BlockedIcon, FileIcon, LinkOutIcon, ListIcon, PhoneIcon, PinIcon, PlayIcon, UserIcon } from "./icons";
import { fileExtension, fileNameOf, parseContact, parseLocation } from "./messageKind";
import { cn } from "@/lib/utils";

const WORDS = {
  ar: { viewProduct: "عرض المنتج", viewItems: "عرض المنتجات", viewCatalog: "عرض الكتالوج", sendLocation: "إرسال الموقع", orderTitle: "طلب من الكتالوج", orderQty: "الكمية", orderUnreadable: "{n} سطر لم نستطع قراءته. راجع الطلب مع العميل.", orderNote: "ملاحظة العميل", choices: "الخيارات", location: "الموقع", contact: "جهة اتصال", document: "مستند", download: "تنزيل", open: "فتح", saveAs: "حفظ باسم...", video: "فيديو", play: "تشغيل الفيديو", sticker: "ملصق", buttonReply: "ردّ بزر", listReply: "اختيار من قائمة", unsupported: "رسالة غير مدعومة. افتحها من تطبيق واتساب على الهاتف.", photoFailed: "تعذّر تحميل الصورة", mediaFailed: "تعذّر تحميل الملف", photo: "صورة", noNumber: "بدون رقم", orderTotal: "الإجمالي بسعر المحل", orderUnknown: "صنف غير معروف في منتجاتك", orderStock: "المخزون", orderShown: "السعر الظاهر للعميل", voiceCall: "مكالمة صوتية", missedCall: "مكالمة صوتية فائتة", noAnswer: "لا رد", callRecording: "تسجيل المكالمة", callTranscript: "نص المكالمة", callAvailable: "متاح لدى Meta لفترة محدودة", callNotAnswerable: "الرد من FIHRIST غير متاح بعد", min: "دقيقة", mins: "دقائق", sec: "ثانية" },
  en: { viewProduct: "View product", viewItems: "View items", viewCatalog: "View catalog", sendLocation: "Send location", orderTitle: "Catalog order", orderQty: "Qty", orderUnreadable: "{n} line(s) could not be read. Check the order with the customer.", orderNote: "Customer note", choices: "Choices", location: "Location", contact: "Contact", document: "Document", download: "Download", open: "Open", saveAs: "Save as...", video: "Video", play: "Play video", sticker: "Sticker", buttonReply: "Button reply", listReply: "List choice", unsupported: "This message type is not supported. Open it in the WhatsApp app on your phone.", photoFailed: "Could not load the photo", mediaFailed: "Could not load the file", photo: "Photo", noNumber: "No number", orderTotal: "Total at shop price", orderUnknown: "Not in your products", orderStock: "Stock", orderShown: "Price shown to customer", voiceCall: "Voice call", missedCall: "Missed voice call", noAnswer: "No answer", callRecording: "Call recording", callTranscript: "Call transcript", callAvailable: "Available at Meta for a limited time", callNotAnswerable: "Answering in FIHRIST is not available yet", min: "min", mins: "min", sec: "sec" },
};
const t = (lang) => WORDS[lang] || WORDS.en;

// A media URL from the customer expires. The browser reports that as an error
// on the element; a broken-image icon tells the agent nothing, so say it.
export function PhotoBody({ src, caption, lang, onOpen, className }) {
  const w = t(lang);
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <div data-testid="media-failed" role="img" aria-label={w.photoFailed} className="flex h-32 w-56 max-w-full items-center justify-center gap-3 rounded-lg bg-[var(--wa-bg-hover)] text-[13px] text-[color:var(--wa-text-secondary)]">
        <BlockedIcon size={18} />{w.photoFailed}
      </div>
    );
  }
  const img = <img src={src} alt={caption || w.photo} loading="lazy" onError={() => setFailed(true)} className={cn("max-h-[330px] w-full rounded-[6px] object-cover", className)} />;
  return (
    <div className="w-[330px] max-w-full overflow-hidden rounded-[6px]">
      {onOpen ? (
        <button type="button" data-testid="open-image" onClick={onOpen} aria-label={w.photo} className="block w-full cursor-zoom-in rounded-[6px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">{img}</button>
      ) : img}
    </div>
  );
}

export function StickerBody({ src, lang }) {
  const w = t(lang);
  const [failed, setFailed] = useState(false);
  if (failed) return <div data-testid="media-failed" className="text-[13px] text-[color:var(--wa-text-secondary)]">{w.sticker}</div>;
  // A sticker has no bubble chrome and no caption: just the image.
  return <img data-testid="sticker" src={src} alt={w.sticker} loading="lazy" onError={() => setFailed(true)} className="h-36 w-36 object-contain" />;
}

export function VideoBody({ src, caption, lang }) {
  const w = t(lang);
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [duration, setDuration] = useState(0);
  if (failed) {
    return (
      <div data-testid="media-failed" className="flex h-24 w-56 max-w-full items-center justify-center gap-3 rounded-lg bg-[var(--wa-bg-hover)] text-[13px] text-[color:var(--wa-text-secondary)]"><BlockedIcon size={18} />{w.mediaFailed}</div>
    );
  }
  if (playing) {
    return (
      <div className="w-[330px] max-w-full overflow-hidden rounded-[6px] bg-black">
        <video data-testid="video" src={src} controls autoPlay preload="metadata" onError={() => setFailed(true)} className="max-h-[330px] w-full" aria-label={caption || w.video} />
      </div>
    );
  }
  // The real app shows the video's own first frame, its length at the
  // start corner, and one translucent play disc in the middle.
  return (
    <button type="button" data-testid="play-video" onClick={() => setPlaying(true)} aria-label={w.play} className="relative block w-[330px] max-w-full overflow-hidden rounded-[6px] bg-black focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]">
      <video src={src} muted playsInline preload="metadata" onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)} onError={() => setFailed(true)} className="max-h-[330px] w-full object-cover" aria-hidden="true" tabIndex={-1} />
      <span className="absolute inset-0 grid place-items-center">
        <span className="grid h-[54px] w-[54px] place-items-center rounded-full bg-black/45 text-white"><PlayIcon size={26} /></span>
      </span>
      {duration > 0 && (
        <span dir="ltr" className="absolute bottom-1.5 start-2 text-[11px] font-medium text-white [text-shadow:0_1px_2px_rgba(0,0,0,0.7)]">
          {Math.floor(duration / 60)}:{String(Math.round(duration % 60)).padStart(2, "0")}
        </span>
      )}
    </button>
  );
}

export function DocumentBody({ src, label, lang, out }) {
  const w = t(lang);
  const name = label || fileNameOf(src, w.document);
  const ext = fileExtension(name);
  // The real app: a card, then two plain text actions under it, split by a hairline.
  return (
    <div data-testid="document" className="w-[330px] max-w-full">
      <div className={cn("flex items-center gap-3 rounded-lg p-2.5", out ? "bg-[var(--wa-bubble-out-inner)]" : "bg-[var(--wa-bg-hover)]")}>
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[var(--wa-attach-doc)]/15 text-[var(--wa-attach-doc)]"><FileIcon size={22} /></span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-start text-[14px] font-medium"><bdi>{name}</bdi></span>
          {ext && <span dir="ltr" className="block text-start text-[11.5px] text-[color:var(--wa-text-secondary)]">{ext}</span>}
        </span>
      </div>
      {src && (
        <div className="mt-1 grid grid-cols-2 border-t border-[color:var(--wa-divider)] text-center text-[14px] font-medium text-[color:var(--wa-green-link)]">
          <a href={src} target="_blank" rel="noopener noreferrer" data-testid="document-open" className="py-2 hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[color:var(--wa-green)]">{w.open}</a>
          <a href={src} download={name} target="_blank" rel="noopener noreferrer" data-testid="document-download" aria-label={`${w.download} ${name}`} className="py-2 hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[color:var(--wa-green)]">{w.saveAs}</a>
        </div>
      )}
    </div>
  );
}

// The gateway keeps only the place's name and address (no coordinates), so this
// shows exactly that. No map is drawn: there is nothing true to draw it from.
export function LocationBody({ body, lang, structured }) {
  const w = t(lang);
  const parsed = parseLocation(body);
  const title = structured?.name || parsed.title;
  const address = structured?.address || parsed.address;
  const hasCoords = typeof structured?.latitude === "number" && typeof structured?.longitude === "number";
  const card = (
    <>
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-[#ea4335]/15 text-[#ea4335]"><PinIcon size={22} /></span>
      <span className="min-w-0 flex-1" dir="auto">
        <span className="block text-[11.5px] text-[color:var(--wa-text-secondary)]">{w.location}</span>
        <span className="block truncate text-[13.5px] font-medium">{title || w.location}</span>
        {address && <span className="block truncate text-[12.5px] text-[color:var(--wa-text-secondary)]">{address}</span>}
      </span>
    </>
  );
  const cls = "flex w-64 max-w-full items-center gap-3 rounded-lg bg-[var(--wa-bg-hover)] p-2";
  // With real coordinates the card opens the map, as in WhatsApp; without
  // them it is a plain card and claims no map.
  return hasCoords ? (
    <a data-testid="location" href={`https://www.google.com/maps?q=${structured.latitude},${structured.longitude}`} target="_blank" rel="noopener noreferrer" className={cn(cls, "hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)]")}>{card}</a>
  ) : (
    <div data-testid="location" className={cls}>{card}</div>
  );
}

export function ContactBody({ body, lang, structured }) {
  const w = t(lang);
  const parsed = parseContact(body);
  const first = structured?.contacts?.[0];
  const name = first?.name || parsed.name;
  const phone = first?.phones?.[0] || parsed.phone;
  return (
    <div data-testid="contact-card" className="flex w-64 max-w-full items-center gap-3 rounded-lg bg-[var(--wa-bg-hover)] p-2">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-[var(--wa-divider)] text-[color:var(--wa-text-icon)]"><UserIcon size={22} /></span>
      <span className="min-w-0 flex-1" dir="auto">
        <span className="block text-[11.5px] text-[color:var(--wa-text-secondary)]">{w.contact}</span>
        <span className="block truncate text-[13.5px] font-medium">{name || phone || w.contact}</span>
        {name && <span className="block truncate text-[12.5px] text-[color:var(--wa-text-secondary)]" dir="ltr">{phone || w.noNumber}</span>}
      </span>
    </div>
  );
}

// A tap on a quick-reply button or a list row: the customer's CHOICE, as text.
export function ChoiceBody({ body, kind, lang }) {
  const w = t(lang);
  const Icon = kind === "list" ? ListIcon : null;
  return (
    <div data-testid={kind === "list" ? "list-reply" : "button-reply"}>
      <div className="mb-0.5 flex items-center gap-1 text-[11.5px] text-[color:var(--wa-text-secondary)]">
        {Icon && <Icon size={13} />}{kind === "list" ? w.listReply : w.buttonReply}
      </div>
      <div dir="auto" className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{body}</div>
    </div>
  );
}

/**
 * A cart the customer sent from our catalog. Lines the server could resolve against
 * FIHRIST products show the product name, variant, OUR price and live stock; a line we
 * do not know stays a bare retailer id and says so. The price on the customer's phone
 * (`shown_price`) is labelled as theirs and never used as the charge. The total only
 * appears when every line resolved — no invented money.
 */
export function OrderBody({ order, lang }) {
  const w = t(lang);
  const items = Array.isArray(order?.items) ? order.items : [];
  const money = (value, currency) =>
    `${Number(value).toLocaleString(lang === "ar" ? "ar-EG" : "en-GB", { maximumFractionDigits: 2 })} ${currency || ""}`.trim();
  return (
    <div data-testid="order-card" className="w-72 max-w-full">
      <div className="mb-1 flex items-center gap-3 font-semibold"><ListIcon size={16} />{w.orderTitle}</div>
      <ul className="divide-y divide-[color:var(--wa-divider)] rounded-lg bg-black/5">
        {items.map((it, i) => {
          const product = it.product || null;
          return (
            <li key={`${it.retailer_id}-${i}`} data-testid="order-line" className="flex items-start gap-2.5 px-2 py-1.5 text-[13.5px]">
              {product?.image_url && (
                <img src={product.image_url} alt="" loading="lazy" className="h-10 w-10 shrink-0 rounded-md object-cover" />
              )}
              <span className="min-w-0 flex-1">
                <span dir="auto" className="block break-words font-medium [overflow-wrap:anywhere]">
                  {product ? product.name : it.retailer_id}
                </span>
                {product?.variant_label && (
                  <span dir="auto" className="block text-[12px] text-[color:var(--wa-text-secondary)]">{product.variant_label}</span>
                )}
                {product ? (
                  <span className="block text-[12px] text-[color:var(--wa-text-secondary)]">
                    {money(product.price, product.currency)} · {w.orderStock}: {product.stock}
                  </span>
                ) : (
                  <span className="block text-[12px] text-[color:var(--wa-warn)]">{w.orderUnknown}</span>
                )}
                {it.shown_price != null && product && Number(it.shown_price) !== Number(product.price) && (
                  <span className="block text-[11.5px] text-[color:var(--wa-text-secondary)]">
                    {w.orderShown}: {money(it.shown_price, it.currency)}
                  </span>
                )}
              </span>
              <span dir="ltr" aria-label={`${w.orderQty} ${it.quantity}`} className="shrink-0 font-semibold">x {it.quantity}</span>
            </li>
          );
        })}
      </ul>
      {order?.total != null && (
        <div data-testid="order-total" className="mt-2 flex items-center justify-between text-[13.5px] font-semibold">
          <span>{w.orderTotal}</span>
          <span>{money(order.total, order.currency)}</span>
        </div>
      )}
      {order?.note && (
        <div data-testid="order-note" dir="auto" className="mt-2 whitespace-pre-wrap break-words text-[13px] [overflow-wrap:anywhere]">
          <span className="text-[color:var(--wa-text-secondary)]">{w.orderNote}: </span>{order.note}
        </div>
      )}
      {order?.skipped > 0 && (
        <div role="alert" data-testid="order-skipped" dir="auto" className="mt-2 text-[12.5px] text-[color:var(--wa-warn)]">{w.orderUnreadable.replace("{n}", order.skipped)}</div>
      )}
    </div>
  );
}

export function UnsupportedBody({ lang }) {
  return (
    <div data-testid="unsupported" dir="auto" className="flex items-start gap-3 italic text-[color:var(--wa-text-secondary)]">
      <BlockedIcon size={16} className="mt-0.5 shrink-0" />
      <span>{t(lang).unsupported}</span>
    </div>
  );
}

// A message WE sent with choices under it (buttons, a list, or a link button), drawn like the
// customer sees it. The agent is not the customer, so reply buttons and the list button only SHOW
// the choices; the link button is a real link. `message` is what the server checked and rebuilt.
export function InteractiveBody({ message, lang }) {
  const w = t(lang);
  const action = message?.action || {};
  const rows = [];
  if (message?.type === "button") {
    for (const b of action.buttons || []) rows.push({ key: b.reply.id, label: b.reply.title, icon: null });
  } else if (message?.type === "list") {
    rows.push({ key: "list", label: action.button, icon: <ListIcon size={16} /> });
  } else if (message?.type === "cta_url") {
    rows.push({ key: "cta", label: action.parameters?.display_text, href: action.parameters?.url, icon: <LinkOutIcon size={16} /> });
  } else if (message?.type === "product") {
    rows.push({ key: "product", label: w.viewProduct, icon: null });
  } else if (message?.type === "product_list") {
    rows.push({ key: "product-list", label: w.viewItems, icon: <ListIcon size={16} /> });
  } else if (message?.type === "catalog_message") {
    rows.push({ key: "catalog", label: w.viewCatalog, icon: null });
  } else if (message?.type === "location_request_message") {
    rows.push({ key: "location", label: w.sendLocation, icon: <PinIcon size={16} /> });
  } else if (message?.type === "flow") {
    rows.push({ key: "flow", label: action.parameters?.flow_cta, icon: null });
  } else if (message?.type === "order_status") {
    const params = action.parameters || {};
    rows.push({
      key: "order-status",
      label: `${params.reference_id || ""} · ${params.order?.status || ""}`.trim(),
      icon: <ListIcon size={16} />,
    });
  }
  const header = message?.header?.type === "text" ? message.header.text : "";
  return (
    <div data-testid={`interactive-${message?.type || "unknown"}`} className="w-64 max-w-full">
      {header && <div dir="auto" className="mb-1 font-semibold">{header}</div>}
      <div dir="auto" className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{message?.body?.text}</div>
      {message?.footer?.text && (
        <div dir="auto" className="mt-1 text-[12.5px] text-[color:var(--wa-text-secondary)]">{message.footer.text}</div>
      )}
      {rows.length > 0 && (
        <div className="-mx-1 mt-2 border-t border-[color:var(--wa-divider)]" aria-label={w.choices}>
          {rows.map((r, i) => {
            const cls = cn(
              "flex items-center justify-center gap-3 px-2 py-2 text-center text-[14px] font-medium text-[color:var(--wa-green-link)]",
              i > 0 && "border-t border-[color:var(--wa-divider)]",
            );
            if (message?.type === "product_list") {
              return (
                <details key={r.key} data-testid="interactive-product-list" className="group">
                  <summary className={cn(cls, "cursor-pointer list-none [&::-webkit-details-marker]:hidden hover:bg-black/5")}>
                    {r.icon}<span dir="auto" className="truncate">{r.label}</span>
                  </summary>
                  <div className="space-y-4 pb-2 pt-1">
                    {(action.sections || []).map((sec, si) => (
                      <div key={si}>
                        {sec.title && <div dir="auto" className="px-2 text-[12px] font-semibold text-[color:var(--wa-text-secondary)]">{sec.title}</div>}
                        {(sec.product_items || []).map((item) => (
                          <div key={item.product_retailer_id} data-testid="interactive-product-item" dir="ltr" className="px-2 py-1 text-start text-[13.5px]">{item.product_retailer_id}</div>
                        ))}
                      </div>
                    ))}
                  </div>
                </details>
              );
            }
            if (message?.type === "list") {
              return (
                <details key={r.key} data-testid="interactive-list" className="group">
                  <summary className={cn(cls, "cursor-pointer list-none [&::-webkit-details-marker]:hidden hover:bg-black/5")}>
                    {r.icon}<span dir="auto" className="truncate">{r.label}</span>
                  </summary>
                  <div className="space-y-4 pb-2 pt-1">
                    {(action.sections || []).map((sec) => (
                      <div key={sec.title}>
                        <div dir="auto" className="px-2 text-[12px] font-semibold text-[color:var(--wa-text-secondary)]">{sec.title}</div>
                        {sec.rows.map((row) => (
                          <div key={row.id} data-testid="interactive-row" className="px-2 py-1">
                            <div dir="auto" className="text-[13.5px]">{row.title}</div>
                            {row.description && <div dir="auto" className="text-[12px] text-[color:var(--wa-text-secondary)]">{row.description}</div>}
                          </div>
                        ))}
                      </div>
                    ))}
                  </div>
                </details>
              );
            }
            return r.href ? (
              <a key={r.key} href={r.href} target="_blank" rel="noopener noreferrer" data-testid="interactive-link" className={cn(cls, "hover:bg-black/5")}>
                {r.icon}<span dir="auto" className="truncate">{r.label}</span>
              </a>
            ) : (
              <div key={r.key} data-testid="interactive-choice" className={cls}>
                {r.icon}<span dir="auto" className="truncate">{r.label}</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/**
 * A WhatsApp call, drawn as the real app draws it in the thread: a bubble on
 * the caller's side, phone disc, "Voice call" / "Missed voice call", and the
 * length or "No answer" under it. The one honest deviation: an incoming
 * connect says answering in FIHRIST is not available yet, where the real app
 * would offer tap-to-call-back — we cannot place that call.
 */
export function CallBody({ call, lang }) {
  const w = t(lang);
  const missed = call.event === "terminate" && call.direction === "inbound" && !call.duration;
  const title =
    call.event === "call_recording_available" ? w.callRecording
    : call.event === "call_transcription_available" ? w.callTranscript
    : missed ? w.missedCall : w.voiceCall;
  let sub = "";
  if (call.event === "connect" && call.direction === "inbound") sub = w.callNotAnswerable;
  else if (call.event === "terminate") {
    if (call.duration) {
      const mins = Math.round(call.duration / 60);
      sub = call.duration < 60 ? `${call.duration} ${w.sec}` : `${mins} ${mins === 1 ? w.min : w.mins}`;
    } else sub = w.noAnswer;
  } else if (call.event !== "connect") sub = w.callAvailable;
  return (
    <div data-testid="call-bubble" className="flex items-center gap-3 py-0.5 pe-2">
      <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-full", missed ? "bg-[var(--wa-danger-bg)] text-[var(--wa-danger)]" : "bg-[var(--wa-bg-hover)] text-[color:var(--wa-text-icon)]")}>
        <PhoneIcon size={20} />
      </span>
      <span className="min-w-0 flex-1">
        <span dir="auto" className="block truncate text-[14.2px] font-medium leading-[19px]">{title}</span>
        {sub && <span dir="auto" className="block truncate text-[12.5px] leading-[17px] text-[color:var(--wa-text-secondary)]">{sub}</span>}
      </span>
    </div>
  );
}
