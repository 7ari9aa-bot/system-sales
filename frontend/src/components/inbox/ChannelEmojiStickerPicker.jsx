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
      "🤮", "🤧", "🥵", "🥶", "🥴", "😵", "🤯", "🤠", "🥳", "🥸", "😎", "🤓", "🧐", "😕", "😟", "🙁",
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
  },  {
    id: "animals",
    name: "Animals & Nature",
    icon: "🐶",
    emojis: ["🐶","🐱","🐭","🐹","🐰","🦊","🐻","🐼","🐨","🐯","🦁","🐮","🐷","🐸","🐵","🐔","🐧","🐦","🦆","🦅","🦉","🦇","🐺","🐗","🐴","🦄","🐝","🐛","🦋","🐌","🐞","🐜","🦟","🦗","🕷️","🦂","🐢","🐍","🦎","🐙","🦑","🦐","🦀","🐡","🐠","🐟","🐬","🐳","🐋","🦈","🌸","🌹","🌻","🌷","🌱","🌿","🍀","🍁","🍂","🌴","🌵","🌾"],
  },
  {
    id: "food",
    name: "Food & Drink",
    icon: "🍎",
    emojis: ["🍎","🍐","🍊","🍋","🍌","🍉","🍇","🍓","🫐","🍒","🍑","🥭","🍍","🥥","🥝","🍅","🥑","🥦","🥬","🥒","🌶️","🫑","🌽","🥕","🧄","🧅","🥔","🍠","🥐","🍞","🥖","🧀","🥚","🍳","🥞","🧇","🥓","🍔","🍟","🍕","🌭","🥪","🌮","🌯","🥗","🍿","🧈","🧂","🥫","🍱","🍣","🍤","🍙","🍚","🍜","🍝","🍦","🍩","🍪","🎂","🍰","🧁","🍫","🍬","☕","🍵","🥤","🧋","🍺","🍷"],
  },
  {
    id: "activities",
    name: "Activities",
    icon: "⚽",
    emojis: ["⚽","🏀","🏈","⚾","🥎","🎾","🏐","🏉","🥏","🎱","🏓","🏸","🏒","🥅","⛳","🏹","🎣","🤿","🥊","🥋","🎽","🛹","🛼","🛷","⛸️","🥌","🎿","⛷️","🏂","🏋️","🤼","🤸","⛹️","🤺","🏇","🧘","🏄","🏊","🤽","🚣","🧗","🚵","🚴","🏆","🥇","🥈","🥉","🏅","🎖️","🎗️","🎫","🎟️","🎭","🎨","🎬","🎤","🎧","🎼","🎹","🥁","🎷","🎺","🎸","🎻","🎲","♟️","🎯","🎳","🎮","🎰","🧩"],
  },
  {
    id: "travel",
    name: "Travel & Places",
    icon: "🚗",
    emojis: ["🚗","🚕","🚙","🚌","🚎","🏎️","🚓","🚑","🚒","🚐","🛻","🚚","🚛","🚜","🦽","🦼","🛴","🚲","🛵","🏍️","🛺","🚨","🚔","🚍","🚘","🚖","🚡","🚠","🚟","🚃","🚋","🚞","🚝","🚄","🚅","🚈","🚂","🚆","🚇","🚊","🚉","✈️","🛫","🛬","🛩️","💺","🛰️","🚀","🛸","🚁","🛶","⛵","🚤","🛥️","🛳️","⛴️","🚢","⚓","⛽","🚧","🚦","🚥","🗺️","🗿","🗽","🗼","🏰","🏯","🏟️","🎡","🎢","🎠","⛲","⛱️","🏖️","🏝️","🏜️","🌋","⛰️","🏔️","🗻","🏕️","🏠","🏡","🏢","🏥","🏦","🏨","🏪","🏫","🏩","💒","🏛️","⛪","🕌","🕍","🛕","🕋"],
  },
  {
    id: "objects",
    name: "Objects",
    icon: "💡",
    emojis: ["⌚","📱","📲","💻","⌨️","🖥️","🖨️","🖱️","🖲️","🕹️","🗜️","💽","💾","💿","📀","📼","📷","📸","📹","🎥","📽️","🎞️","📞","☎️","📟","📠","📺","📻","🎙️","🎚️","🎛️","🧭","⏱️","⏲️","⏰","🕰️","⌛","⏳","📡","🔋","🔌","💡","🔦","🕯️","🪔","🧯","🛢️","💸","💵","💴","💶","💷","🪙","💰","💳","💎","⚖️","🧰","🔧","🔨","⚒️","🛠️","⛏️","🔩","⚙️","🧱","⛓️","🧲","🔫","💣","🧨","🪓","🔪","🗡️","⚔️","🛡️","🚬","⚰️","⚱️","🏺","🔮","📿","🧿","💈","⚗️","🔭","🔬","🕳️","🩹","🩺","💊","💉","🩸","🧬","🦠","🧫","🧪","🌡️","🧹","🧺","🧻","🚽","🚰","🚿","🛁","🧴","🧷","🧽","🧯","🛒","🚪","🛏️","🛋️","🪑","🚿","🪞","🪟","🛍️","🎁","🎈","🎉","🎊","🧧","✉️","📩","📨","📧","💌","📥","📤","📦","🏷️","📪","📫","📬","📭","📮","📯","📜","📃","📄","📑","🧾","📊","📈","📉","🗒️","🗓️","📆","📅","🗑️","📇","🗃️","🗳️","🗄️","📋","📁","📂","🗂️","🗞️","📰","📓","📔","📒","📕","📗","📘","📙","📚","📖","🔖","🧷","🔗","📎","🖇️","📐","📏","🧮","📌","📍","✂️","🖊️","🖋️","✒️","🖌️","🖍️","📝","✏️","🔍","🔎","🔒","🔐","🔏","🔑","🗝️"],
  },
  {
    id: "symbols",
    name: "Symbols",
    icon: "❤️",
    emojis: ["❤️","🧡","💛","💚","💙","💜","🖤","🤍","🤎","💔","❣️","💕","💞","💓","💗","💖","💘","💝","💟","☮️","✝️","☪️","🕉️","☸️","✡️","🔯","🕎","☯️","☦️","🛐","⛎","♈","♉","♊","♋","♌","♍","♎","♏","♐","♑","♒","♓","🆔","⚛️","🉑","☢️","☣️","📴","📳","🈶","🈚","🈸","🈺","🈷️","✴️","🆚","💮","🉐","㊙️","㊗️","🈴","🈵","🈹","🈲","🅰️","🅱️","🆎","🆑","🅾️","🆘","❌","⭕","🛑","⛔","📛","🚫","💯","💢","♨️","🚷","🚯","🚳","🚱","🔞","📵","🚭","❗","❕","❓","❔","‼️","⁉️","🔅","🔆","〽️","⚠️","🚸","🔱","⚜️","🔰","♻️","✅","🈯","💹","❇️","✳️","❎","🌐","💠","Ⓜ️","🌀","💤","🏧","🚾","♿","🅿️","🈳","🈂️","🛂","🛃","🛄","🛅","🚹","🚺","🚼","⚧️","🚻","🚮","🎦","📶","🈁","🔣","ℹ️","🔤","🔡","🔠","🆖","🆗","🆙","🆒","🆕","🆓","0️⃣","1️⃣","2️⃣","3️⃣","4️⃣","5️⃣","6️⃣","7️⃣","8️⃣","9️⃣","🔟","🔢","#️⃣","*️⃣","⏏️","▶️","⏸️","⏯️","⏹️","⏺️","⏭️","⏮️","⏩","⏪","⏫","⏬","◀️","🔼","🔽","➡️","⬅️","⬆️","⬇️","↗️","↘️","↙️","↖️","↕️","↔️","↪️","↩️","⤴️","⤵️","🔀","🔁","🔂","🔄","🔃","🎵","🎶","➕","➖","➗","✖️","♾️","💲","💱","™️","©️","®️","〰️","➰","➿","🔚","🔙","🔛","🔝","🔜","✔️","☑️","🔘","🔴","🟠","🟡","🟢","🔵","🟣","⚫","⚪","🟤","🔺","🔻","🔸","🔹","🔶","🔷","🔳","🔲","▪️","▫️","◾","◽","◼️","◻️","🟥","🟧","🟨","🟩","🟦","🟪","⬛","⬜","🟫","🔈","🔇","🔉","🔊","🔔","🔕","📣","📢","💬","💭","🗯️","♠️","♣️","♥️","♦️","🃏","🎴","🀄","🕐","🕑","🕒","🕓","🕔","🕕","🕖","🕗","🕘","🕙","🕚","🕛"],
  },
  {
    id: "flags",
    name: "Flags",
    icon: "🏁",
    emojis: ["🏁","🚩","🎌","🏴","🏳️","🏳️‍🌈","🏳️‍⚧️","🏴‍☠️","🇪🇬","🇸🇦","🇦🇪","🇰🇼","🇶🇦","🇧🇭","🇴🇲","🇯🇴","🇱🇧","🇸🇾","🇮🇶","🇵🇸","🇾🇪","🇱🇾","🇹🇳","🇩🇿","🇲🇦","🇸🇩","🇺🇸","🇬🇧","🇫🇷","🇩🇪","🇮🇹","🇪🇸","🇹🇷","🇷🇺","🇨🇳","🇯🇵","🇰🇷","🇮🇳","🇵🇰","🇧🇩","🇮🇩","🇲🇾","🇧🇷","🇲🇽","🇨🇦","🇦🇺"],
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
  const filteredEmojis = search.trim()
    ? EMOJI_CATEGORIES.flatMap((c) => c.emojis).filter((e) => emojiMatchesSearch(e, search))
    : currentCategoryEmojis;

  const tabBtn = (id, label) => (
    <button
      type="button"
      role="tab"
      aria-selected={activeTab === id}
      data-testid={`picker-tab-${id}`}
      onClick={() => setActiveTab(id)}
      className={cn(
        "flex-1 py-2.5 text-[13px] font-medium transition-colors",
        activeTab === id
          ? (isWhatsApp ? "text-[color:var(--wa-green-link)] shadow-[inset_0_2px_0_var(--wa-green-link)]" : "text-primary shadow-[inset_0_2px_0_currentColor]")
          : isWhatsApp ? "text-[color:var(--wa-text-secondary)] hover:text-[color:var(--wa-text)]" : "text-muted-foreground hover:text-foreground"
      )}
    >
      {label}
    </button>
  );

  return (
    <div
      role="dialog"
      aria-label={isAr ? "لوحة الرموز" : "Emoji picker"}
      data-testid="emoji-picker"
      dir={isAr ? "rtl" : "ltr"}
      className={cn(
        "absolute bottom-16 start-3 z-40 flex flex-col overflow-hidden rounded-2xl border shadow-2xl animate-in fade-in-50 zoom-in-95",
        // Real WhatsApp Web panel: ~700x580. Other channels keep the small card.
        isWhatsApp ? "w-[min(700px,calc(100%-24px))] bg-[var(--wa-bg-panel)] border-[color:var(--wa-divider)] text-[color:var(--wa-text)]" : "w-[min(20rem,calc(100%-1.5rem))] sm:w-96 bg-card border-border"
      )}
      style={{ height: isWhatsApp ? "min(580px, calc(100dvh - 160px))" : 320 }}
    >
      {/* Category row + search, as in WhatsApp */}
      <div className={cn("flex items-center gap-1 border-b px-2 pt-1.5", isWhatsApp ? "border-[color:var(--wa-divider)]" : "border-border/80")}>
        <div className="flex min-w-0 flex-1 items-center justify-around overflow-x-auto scrollbar-thin" role="tablist" aria-label={isAr ? "فئات الرموز" : "Emoji categories"}>
          {EMOJI_CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              type="button"
              role="tab"
              aria-selected={activeCategory === cat.id && activeTab === "emoji"}
              data-testid={`emoji-category-${cat.id}`}
              onClick={() => { setActiveCategory(cat.id); setActiveTab("emoji"); setSearch(""); document.getElementById(`emoji-section-${cat.id}`)?.scrollIntoView({ block: "start" }); }}
              className={cn(
                "h-9 w-9 shrink-0 rounded-md text-[18px] grid place-items-center transition-colors",
                activeCategory === cat.id && activeTab === "emoji" ? (isWhatsApp ? "bg-[var(--wa-pill-active)]" : "bg-primary/15") : "opacity-60 hover:opacity-100"
              )}
              title={cat.name}
              aria-label={cat.name}
            >
              {cat.icon}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={isAr ? "إغلاق" : "Close"}
          className={cn("h-9 w-9 shrink-0 rounded-full grid place-items-center", isWhatsApp ? "text-[color:var(--wa-text-icon)] hover:bg-[var(--wa-bg-hover)]" : "text-muted-foreground hover:bg-surface")}
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {activeTab === "emoji" && (
        <div className={cn("border-b p-2", isWhatsApp ? "border-[color:var(--wa-divider)]" : "border-border/60")}>
          <div className="relative">
            <Search className={cn("absolute start-3 top-1/2 -translate-y-1/2 h-4 w-4", isWhatsApp ? "text-[color:var(--wa-text-secondary)]" : "text-muted-foreground")} />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={isAr ? "ابحث في الرموز…" : "Search emoji…"}
              aria-label={isAr ? "ابحث في الرموز" : "Search emoji"}
              data-testid="emoji-search"
              className={cn("h-9 w-full rounded-lg ps-9 pe-3 text-[13px] outline-none border", isWhatsApp ? "bg-[var(--wa-bg-input)] text-[color:var(--wa-text)] border-[color:var(--wa-divider)] placeholder:text-[color:var(--wa-text-faint)]" : "bg-surface border-border/70")}
            />
          </div>
        </div>
      )}

      <div className="flex-1 overflow-y-auto scrollbar-thin p-3">
        {activeTab === "emoji" && (search.trim() ? (
          <div className={cn("grid select-none", isWhatsApp ? "grid-cols-12 gap-1 text-[26px]" : "grid-cols-8 gap-3 text-[22px]")} data-testid="emoji-grid">
            {filteredEmojis.map((emoji, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => onSelectEmoji(emoji)}
                className={cn("rounded-lg flex items-center justify-center transition-transform hover:scale-125", isWhatsApp ? "h-12 w-full hover:bg-[var(--wa-bg-hover)]" : "h-9 w-9 hover:bg-surface")}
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
        ) : (
          // WhatsApp scrolls every category in one continuous panel; the
          // category row jumps to its section instead of swapping pages.
          <div data-testid="emoji-grid">
            {EMOJI_CATEGORIES.map((cat) => (
              <section key={cat.id} id={`emoji-section-${cat.id}`} aria-label={cat.name}>
                <h3 className={cn("pb-1 pt-3 text-[12px] font-medium", isWhatsApp ? "text-[color:var(--wa-text-secondary)]" : "text-muted-foreground")}>{cat.name}</h3>
                <div className={cn("grid select-none", isWhatsApp ? "grid-cols-12 gap-1 text-[26px]" : "grid-cols-8 gap-3 text-[22px]")}>
                  {cat.emojis.map((emoji, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => onSelectEmoji(emoji)}
                      className={cn("rounded-lg flex items-center justify-center transition-transform hover:scale-125", isWhatsApp ? "h-12 w-full hover:bg-[var(--wa-bg-hover)]" : "h-9 w-9 hover:bg-surface")}
                    >
                      {emoji}
                    </button>
                  ))}
                </div>
              </section>
            ))}
          </div>
        ))}
        {activeTab === "gif" && (
          <p data-testid="gif-gate" className={cn("py-10 text-center text-[13px]", isWhatsApp ? "text-[color:var(--wa-text-secondary)]" : "text-muted-foreground")}>
            {isAr ? "صور GIF غير متاحة عبر واتساب API حاليًا." : "GIFs are not available through the WhatsApp API yet."}
          </p>
        )}
        {activeTab === "sticker" && (
          <div data-testid="sticker-grid" className="grid grid-cols-5 gap-2">
            <label className={cn("grid aspect-square cursor-pointer place-items-center rounded-xl border border-dashed text-center text-[12px]", isWhatsApp ? "border-[color:var(--wa-divider)] text-[color:var(--wa-text-secondary)] hover:bg-[var(--wa-bg-hover)]" : "border-border text-muted-foreground")}>
              <span className="px-2">{isAr ? "ارفع ملصق WebP" : "Upload a WebP sticker"}</span>
              <input
                type="file"
                accept="image/webp"
                className="hidden"
                data-testid="sticker-upload"
                onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) { onPickSticker?.(f); onClose?.(); } }}
              />
            </label>
          </div>
        )}
      </div>

      {/* Bottom tabs: emoji / GIF / sticker, as in WhatsApp */}
      <div role="tablist" aria-label={isAr ? "نوع اللوحة" : "Picker type"} className={cn("flex border-t", isWhatsApp ? "border-[color:var(--wa-divider)] bg-[var(--wa-bg-panel)]" : "border-border/80")}>
        {tabBtn("emoji", isAr ? "الرموز" : "Emoji")}
        {tabBtn("gif", "GIF")}
        {tabBtn("sticker", isAr ? "الملصقات" : "Stickers")}
      </div>
    </div>
  );
}
