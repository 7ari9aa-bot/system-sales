import React, { useEffect, useState } from "react";
import { Search, X } from "lucide-react";
import { cn } from "@/lib/utils";

export const EMOJI_CATEGORIES = [
  {
    id: "smileys",
    name: "Smileys",
    icon: "😀",
    emojis: [
      "😀", "😃", "😄", "😁", "😆", "😅", "😂", "🤣", "😊", "😇", "🙂", "🙃", "😉", "😌", "😍", "🥰",
      "😘", "😗", "😙", "😚", "😋", "😛", "😜", "🤪", "😝", "🤑", "🤗", "🤭", "🤫", "🤔", "🤐", "🤨",
      "😐", "😑", "😶", "😏", "😒", "🙄", "😬", "🤥", "😔", "😪", "🤤", "😴", "😷", "🤒", "🤕", "🤢",
      "🤮", "🤧", "🥵", "🥶", "🥴", "😵", "🤯", "🤠", "🥳",  "😎", "🤓", "🧐", "😕", "😟", "🙁",
    ],
  },
  {
    id: "gestures",
    name: "Gestures",
    icon: "👍",
    emojis: [
      "👍", "👎", "👌", "✌️", "🤞", "🤟", "🤘", "🤙", "👈", "👉", "👆", "👇", "☝️", "✋", "🤚", "🖐️",
      "🖖", "👋", "👏", "🙌", "👐", "🤲", "🤝", "🙏", "✍️", "💅", "🤳", "💪", "🦾", "🦵", "🦶", "👂",
      "👀", "👁️", "👅", "👄", "💋", "❤️", "🧡", "💛", "💚", "💙", "💜", "🖤", "🤍", "🤎", "💔", "❣️",
    ],
  },
  {
    id: "shopping",
    name: "Shopping & Store",
    icon: "🛍️",
    emojis: [
      "🛍️", "🛒", "🏷️", "📦", "💰", "💵", "💳", "🧾", "🎁", "🏪", "🏬", "🚚", "🚛", "🛵", "📱", "💻",
      "✉️", "📞", "⏰", "⏳", "🔑", "🔒", "⭐", "🌟", "✨", "🔥", "💥", "🎉", "🎊", "👗", "👕", "👖",
      "👔", "👠", "👟", "👜", "🎒", "💼", "🕶️", "⌚", "💍", "💎", "💯", "✅", "❌", "⚡", "📢", "💬",
    ],
  },
  {
    id: "animals", name: "Animals & Nature", icon: "🐶",
    emojis: ["🐶","🐱","🐭","🐹","🐰","🦊","🐻","🐼","🐨","🐯","🦁","🐮","🐷","🐸","🐵","🐔","🐧","🐦","🦆","🦅","🦉","🐴","🦄","🐝","🐛","🦋","🐌","🐞","🐢","🐍","🦎","🐙","🦑","🦐","🐠","🐟","🐬","🐳","🦈","🌸","🌹","🌻","🌷","🌱","🌲","🌳","🌴","🍀","🍁","🍂","🌍","🌙","⭐","☀️","🌈","☁️","❄️","🔥","💧","🌊"],
  },
  {
    id: "food", name: "Food & Drink", icon: "🍎",
    emojis: ["🍎","🍐","🍊","🍋","🍌","🍉","🍇","🍓","🍒","🍑","🥭","🍍","🥥","🥝","🍅","🥑","🍆","🥔","🥕","🌽","🌶️","🥒","🥬","🧄","🧅","🍄","🥜","🍞","🥐","🥖","🧀","🥚","🍳","🥞","🧇","🥓","🍔","🍟","🍕","🌭","🥪","🌮","🌯","🥗","🍿","🧈","🧂","🍱","🍜","🍝","🍣","🍦","🍩","🍪","🎂","🍰","🧁","🍫","🍬","☕","🍵","🧃","🥤","🍺","🍷"],
  },
  {
    id: "activities", name: "Activities", icon: "⚽",
    emojis: ["⚽","🏀","🏈","⚾","🎾","🏐","🏉","🎱","🏓","🏸","🥅","🏒","🏑","🥍","🏏","⛳","🏹","🎣","🤿","🥊","🥋","🎽","🛹","🛼","🛷","⛸️","🥌","🎿","⛷️","🏂","🏋️","🤼","🤸","⛹️","🤾","🏌️","🏇","🧘","🏄","🏊","🤽","🚣","🧗","🚵","🚴","🏆","🥇","🥈","🥉","🏅","🎖️","🎗️","🎫","🎟️","🎭","🎨","🎬","🎤","🎧","🎼","🎹","🥁","🎷","🎺","🎸","🎻","🎲","♟️","🎯","🎳","🎮","🎰","🧩"],
  },
  {
    id: "travel", name: "Travel & Places", icon: "🚗",
    emojis: ["🚗","🚕","🚙","🚌","🚎","🏎️","🚓","🚑","🚒","🚐","🚚","🚛","🚜","🏍️","🛵","🚲","🛴","🚨","🚔","🚍","🚘","🚖","🚡","🚠","🚟","🚃","🚋","🚞","🚝","🚄","🚅","🚈","🚂","🚆","🚇","🚊","🚉","✈️","🛫","🛬","🛩️","💺","🚀","🛸","🚁","🛶","⛵","🚤","🛥️","🛳️","⛴️","🚢","⚓","⛽","🚧","🚦","🚥","🗺️","🗿","🗽","🗼","🏰","🏯","🏟️","🎡","🎢","🎠","⛲","⛱️","🏖️","🏝️","🏜️","🌋","⛰️","🏔️","🗻","🏕️","⛺","🏠","🏡","🏘️","🏚️","🏗️","🏭","🏢","🏬","🏣","🏤","🏥","🏦","🏨","🏪","🏫","🏩","💒","🏛️","⛪","🕌","🕍","🛕","🕋","⛩️"],
  },
  {
    id: "objects", name: "Objects", icon: "💡",
    emojis: ["⌚","📱","📲","💻","⌨️","🖥️","🖨️","🖱️","🖲️","🕹️","🗜️","💽","💾","💿","📀","📼","📷","📸","📹","🎥","📽️","🎞️","📞","☎️","📟","📠","📺","📻","🎙️","🎚️","🎛️","🧭","⏱️","⏲️","⏰","🕰️","⌛","⏳","📡","🔋","🔌","💡","🔦","🕯️","🪔","🧯","🛢️","💸","💵","💴","💶","💷","💰","💳","💎","⚖️","🧰","🔧","🔨","⚒️","🛠️","⛏️","🔩","⚙️","🧱","⛓️","🧲","🔫","💣","🧨","🪓","🔪","🗡️","⚔️","🛡️","🚬","⚰️","⚱️","🏺","🔮","📿","🧿","💈","⚗️","🔭","🔬","🕳️","🩹","🩺","💊","💉","🩸","🧬","🦠","🧫","🧪","🌡️","🧹","🧺","🧻","🚽","🚰","🚿","🛁","🧼","🧽","🧴","🛎️","🔑","🗝️","🚪","🛏️","🛋️","🧸","🖼️","🛍️","🛒","🎁","🎈","🎏","🎀","🎊","🎉","🎎","🏮","🎐","🧧","✉️","📩","📨","📧","💌","📥","📤","📦","🏷️","📪","📫","📬","📭","📮","📯","📜","📃","📄","📑","🧾","📊","📈","📉","🗒️","🗓️","📆","📅","🗑️","📇","🗃️","🗳️","🗄️","📋","📁","📂","🗂️","🗞️","📰","📓","📔","📒","📕","📗","📘","📙","📚","📖","🔖","🧷","🔗","📎","🖇️","📐","📏","🧮","📌","📍","✂️","🖊️","🖋️","✒️","🖌️","🖍️","📝","✏️","🔍","🔎","🔏","🔐","🔒","🔓"],
  },
  {
    id: "symbols", name: "Symbols", icon: "❤️",
    emojis: ["❤️","🧡","💛","💚","💙","💜","🖤","🤍","🤎","💔","❣️","💕","💞","💓","💗","💖","💘","💝","💟","☮️","✝️","☪️","🕉️","☸️","✡️","🔯","🕎","☯️","☦️","🛐","⛎","♈","♉","♊","♋","♌","♍","♎","♏","♐","♑","♒","♓","🆔","⚛️","🉑","☢️","☣️","📴","📳","🈶","🈚","🈸","🈺","🈷️","✴️","🆚","💮","🉐","㊙️","㊗️","🈴","🈵","🈹","🈲","🅰️","🅱️","🆎","🆑","🅾️","🆘","❌","⭕","🛑","⛔","📛","🚫","💯","💢","♨️","🚷","🚯","🚳","🚱","🔞","📵","🚭","❗","❕","❓","❔","‼️","⁉️","🔅","🔆","〽️","⚠️","🚸","🔱","⚜️","🔰","♻️","✅","🈯","💹","❇️","✳️","❎","🌐","💠","Ⓜ️","🌀","💤","🏧","🚾","♿","🅿️","🈳","🈂️","🛂","🛃","🛄","🛅","🚹","🚺","🚼","🚻","🚮","🎦","📶","🈁","🔣","ℹ️","🔤","🔡","🔠","🆖","🆗","🆙","🆒","🆕","🆓","0️⃣","1️⃣","2️⃣","3️⃣","4️⃣","5️⃣","6️⃣","7️⃣","8️⃣","9️⃣","🔟","🔢","#️⃣","*️⃣","⏏️","▶️","⏸️","⏯️","⏹️","⏺️","⏭️","⏮️","⏩","⏪","⏫","⏬","◀️","🔼","🔽","➡️","⬅️","⬆️","⬇️","↗️","↘️","↙️","↖️","↕️","↔️","↪️","↩️","⤴️","⤵️","🔀","🔁","🔂","🔄","🔃","🎵","🎶","➕","➖","➗","✖️","♾️","💲","💱","™️","©️","®️","〰️","➰","➿","🔚","🔙","🔛","🔝","🔜","✔️","☑️","🔘","🔴","🟠","🟡","🟢","🔵","🟣","⚫","⚪","🟤","🔺","🔻","🔸","🔹","🔶","🔷","🔳","🔲","▪️","▫️","◾","◽","◼️","◻️","🟥","🟧","🟨","🟩","🟦","🟪","⬛","⬜","🟫","🔈","🔇","🔉","🔊","🔔","🔕","📣","📢","💬","💭","🗯️","♠️","♣️","♥️","♦️","🃏","🎴","🀄","🕐","🕑","🕒","🕓","🕔","🕕","🕖","🕗","🕘","🕙","🕚","🕛"],
  },
];

// B-18: search matches NAMES (Arabic + English), not the emoji character
// itself — searching «قلب» or "heart" used to find nothing.
const EMOJI_KEYWORDS = {
  "❤️": "heart love قلب حب", "🧡": "heart orange قلب برتقالي", "💛": "heart yellow قلب أصفر",
  "💚": "heart green قلب أخضر", "💙": "heart blue قلب أزرق", "💜": "heart purple قلب بنفسجي",
  "🖤": "heart black قلب أسود", "🤍": "heart white قلب أبيض", "💔": "broken heart قلب مكسور",
  "😀": "smile happy ابتسامة سعيد", "😂": "laugh joy ضحك", "😍": "love eyes حب عيون",
  "😘": "kiss قبلة", "😴": "sleep نوم", "😷": "mask sick كمامة مريض", "🤔": "think تفكير",
  "👍": "thumbs up like ok إعجاب تمام", "👎": "thumbs down dislike لا يعجبني",
  "👌": "ok perfect تمام ممتاز", "🙏": "please thanks pray شكرا دعاء",
  "👏": "clap تصفيق", "💪": "strong muscle قوي عضلات", "👀": "eyes look عيون نظر",
  "🛍️": "shopping bag تسوق شنطة", "🛒": "cart سلة تسوق", "🏷️": "tag price سعر خصم",
  "📦": "box package صندوق طرد", "💰": "money bag فلوس مال", "💵": "money cash كاش نقدي",
  "💳": "card payment بطاقة دفع", "🧾": "receipt invoice فاتورة إيصال",
  "🎁": "gift هدية", "🏪": "store shop محل متجر", "🚚": "delivery truck توصيل شحن",
  "📱": "phone mobile هاتف موبايل", "💻": "laptop computer كمبيوتر",
  "✉️": "mail email بريد", "📞": "call phone اتصال هاتف", "⏰": "clock time ساعة وقت",
  "🔑": "key مفتاح", "🔒": "lock قفل", "⭐": "star نجمة", "🔥": "fire نار حماس",
  "🎉": "party celebrate احتفال", "👗": "dress فستان", "👕": "shirt قميص تيشيرت",
  "👖": "jeans pants بنطلون جينز", "👠": "heels shoes حذاء كعب", "👟": "sneakers shoes حذاء رياضي",
  "👜": "handbag bag شنطة يد", "🎒": "backpack شنطة ظهر", "🕶️": "sunglasses نظارة شمس",
  "⌚": "watch ساعة يد", "💍": "ring خاتم", "💎": "diamond ألماس",
  "💯": "hundred perfect مية ممتاز", "✅": "check done صح تم", "❌": "cross no خطأ لا",
  "⚡": "fast lightning سريع برق", "📢": "announce megaphone إعلان", "💬": "chat message محادثة رسالة",
};

export function emojiMatchesSearch(emoji, query) {
  const needle = String(query || "").trim().toLowerCase();
  if (!needle) return true;
  if (emoji.includes(needle)) return true;
  return (EMOJI_KEYWORDS[emoji] || "").toLowerCase().includes(needle);
}

export default function ChannelEmojiStickerPicker({
  isOpen,
  onClose,
  onSelectEmoji,
  onPickSticker,
  lang = "ar",
  isWhatsApp = false,
  closeOnSelect = false,
}) {
  const [activeTab, setActiveTab] = useState("emoji");
  const [activeCategory, setActiveCategory] = useState("smileys");
  const [search, setSearch] = useState("");

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (event) => { if (event.key === "Escape") onClose?.(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [isOpen, onClose]);

  if (!isOpen) return null;
  const isAr = lang === "ar";

  const currentCategoryEmojis = EMOJI_CATEGORIES.find((c) => c.id === activeCategory)?.emojis || [];
  // WhatsApp's large panel scrolls through every category; a single
  // category left most of the 560px panel empty.
  const filteredEmojis = search.trim()
    ? EMOJI_CATEGORIES.flatMap((c) => c.emojis).filter((e) => emojiMatchesSearch(e, search))
    : isWhatsApp
      ? EMOJI_CATEGORIES.flatMap((c) => c.emojis)
      : currentCategoryEmojis;

  return (
    <div
      role="dialog"
      aria-label={isAr ? "لوحة الرموز" : "Emoji picker"}
      className={cn(
        "inbox-menu-in absolute bottom-14 start-3 z-40 rounded-2xl shadow-2xl border flex flex-col overflow-hidden origin-bottom-start",
        isWhatsApp ? "w-[min(500px,calc(100%-1.5rem))]" : "w-[min(320px,calc(100%-1.5rem))]",
        isWhatsApp ? "bg-[var(--wa-bg-panel)] border-[color:var(--wa-divider)] text-[color:var(--wa-text)]" : "bg-card border-border"
      )}
      style={{ height: isWhatsApp ? "min(380px, 58dvh)" : "min(300px, 52dvh)" }} data-testid="emoji-panel"
    >
      {/* Top Header Tabs */}
      <div className={cn("flex items-center justify-between border-b px-2 py-1.5", isWhatsApp ? "border-[color:var(--wa-divider)] bg-[var(--wa-bg-panel)]" : "border-border/80 bg-surface/50")}>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setActiveTab("emoji")}
            className={cn(
              "px-3 py-1 rounded-lg text-[12px] font-semibold transition-colors",
              activeTab === "emoji" ? (isWhatsApp ? "bg-[var(--wa-pill-active)] text-[color:var(--wa-green-text)]" : "bg-primary/10 text-primary") : isWhatsApp ? "text-[color:var(--wa-text-secondary)] hover:text-[color:var(--wa-text)]" : "text-muted-foreground hover:text-foreground"
            )}
          >
            😀 {isAr ? "الرموز" : "Emoji"}
          </button>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={isAr ? "إغلاق" : "Close"}
          className={cn("h-11 w-11 rounded-full grid place-items-center", isWhatsApp ? "text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)] hover:text-[color:var(--wa-text)]" : "text-muted-foreground hover:bg-surface hover:text-foreground")}
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Search Input */}
      {activeTab === "emoji" && (
        <div className={cn("p-2 border-b", isWhatsApp ? "border-[color:var(--wa-divider)]" : "border-border/60")}>
          <div className="relative">
            <Search className={cn("absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5", isWhatsApp ? "text-[color:var(--wa-text-secondary)]" : "text-muted-foreground")} />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={isAr ? "ابحث في الرموز…" : "Search emoji…"}
              className={cn("w-full h-7 pl-8 pr-2 rounded-lg text-[12px] outline-none border", isWhatsApp ? "bg-[var(--wa-bg-input)] text-[color:var(--wa-text)] border-[color:var(--wa-divider)] placeholder:text-[color:var(--wa-text-faint)]" : "bg-surface border-border/70")}
            />
          </div>
        </div>
      )}

      {/* Content */}
      <div className="flex-1 overflow-y-auto scrollbar-thin p-3">
        {activeTab === "emoji" && (
          <div className={cn("grid gap-1 text-[22px] select-none", isWhatsApp ? "grid-cols-12" : "grid-cols-8 gap-3")} data-testid="emoji-grid">
            {filteredEmojis.map((emoji, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => { onSelectEmoji(emoji); if (closeOnSelect) onClose?.(); }}
                className={cn("h-9 w-9 rounded-lg flex items-center justify-center transition-transform hover:scale-125", isWhatsApp ? "hover:bg-[var(--wa-bg-hover)]" : "hover:bg-surface")}
              >
                {emoji}
              </button>
            ))}
            {filteredEmojis.length === 0 && (
              <p className={cn("col-span-full py-6 text-center text-[12.5px]", isWhatsApp ? "text-[color:var(--wa-text-secondary)]" : "text-muted-foreground")}>
                {isAr ? "لا رموز مطابقة — جرّب كلمة مثل «قلب» أو «هدية»" : "No matching emoji — try “heart” or “gift”"}
              </p>
            )}
          </div>
        )}

        {isWhatsApp && activeTab === "gif" && (
          <p data-testid="gif-unavailable" className="py-10 text-center text-[13px] text-[color:var(--wa-text-secondary)]">
            {isAr ? "صور GIF غير متاحة للإرسال عبر واجهة واتساب للأعمال." : "GIFs cannot be sent through the WhatsApp Business API."}
          </p>
        )}
        {isWhatsApp && activeTab === "stickers" && (
          <div data-testid="sticker-tab" className="py-8 text-center">
            <p className="mb-4 text-[13px] text-[color:var(--wa-text-secondary)]">
              {isAr ? "لا توجد حزم ملصقات عبر الواجهة — ارفع ملصق WebP من جهازك." : "No sticker packs via the API — upload a WebP sticker from your device."}
            </p>
            {onPickSticker && (
              <label className="inline-block cursor-pointer rounded-full bg-[var(--wa-green)] px-5 py-2 text-[13.5px] font-medium text-white">
                {isAr ? "رفع ملصق WebP" : "Upload WebP sticker"}
                <input type="file" accept="image/webp" className="hidden" data-testid="sticker-upload" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onPickSticker(f); }} />
              </label>
            )}
          </div>
        )}
      </div>

      {isWhatsApp && (
        <div role="tablist" aria-label={isAr ? "لوحة الرموز" : "Emoji panel"} className="flex items-center justify-center gap-2 border-t border-[color:var(--wa-divider)] bg-[var(--wa-bg-panel)] p-1.5" data-testid="emoji-panel-tabs">
          {[["emoji", isAr ? "الرموز" : "Emoji"], ["gif", "GIF"], ["stickers", isAr ? "الملصقات" : "Stickers"]].map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={activeTab === id} data-testid={`emoji-tab-${id}`} onClick={() => setActiveTab(id)}
              className={cn("rounded-full px-4 py-1.5 text-[13px] font-medium", activeTab === id ? "bg-[var(--wa-pill-active)] text-[color:var(--wa-green-text)]" : "text-[color:var(--wa-text-secondary)] hover:text-[color:var(--wa-text)]")}>
              {label}
            </button>
          ))}
        </div>
      )}

      {/* Category Icons Bottom Bar (WhatsApp style) */}
      {activeTab === "emoji" && (
        <div className={cn("flex items-center justify-around border-t p-1.5", isWhatsApp ? "border-[color:var(--wa-divider)] bg-[var(--wa-bg-panel)]" : "border-border/80 bg-surface/30")}>
          {EMOJI_CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => { setActiveCategory(cat.id); setSearch(""); }}
              className={cn(
                "h-7 w-7 rounded-md text-[16px] grid place-items-center transition-colors",
                activeCategory === cat.id ? (isWhatsApp ? "bg-[var(--wa-pill-active)] scale-110" : "bg-primary/15 text-primary scale-110") : "opacity-60 hover:opacity-100"
              )}
              title={cat.name}
            >
              {cat.icon}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
