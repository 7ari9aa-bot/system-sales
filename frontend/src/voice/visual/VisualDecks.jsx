/** المساعد البصري: أزرار زجاجية على الشمال وكروت شفافة عايمة فوق المشهد.
 *
 *  الشكل المعتمد من حامد بالحرف: الكرة بتتقلّص وتطلع لفوق (VoiceStage
 *  compact)، وثلاثة كروت زجاجية بس بيظهروا — اللي في النص أكبر واتنين
 *  بيطلّوا من الجناب — مع سهمين دائريين شفافين وبحث صغير فوق الكروت.
 *  مفيش صندوق ولا قائمة ولا تفاصيل ولا سكرول.
 *
 *  البيانات حقيقية وكسولة: كل deck بيتحمّل أول مرة يتفتح وبيتخزّن،
 *  وحالات التحميل والخطأ والفراغ كارت زجاجي صادق، مش أرقام متخيّلة.
 *
 *  حالة الشاشة كلها بتتبعت للمساعد (onVisualFocus) عشان يشوف اللي
 *  المالك شايفه بالظبط: الـdeck المفتوح، الكارت المركّز، اللي بيطلّوا
 *  على شماله ويمينه، البحث ومكانه — وحتى «مفيش كروت معروضة» لما
 *  تتقفل، عشان ما يفضلش يتكلم عن كروت اتقفلت. والسيرفر يقدر يطلب
 *  تركيز (visualFocusRequest) فيفتح الـdeck ويركّز على العنصر — من
 *  غير ما ده يعمل حلقة: نفس الحالة ما بتتبعتش مرتين.
 */
import React from "react";
import {
  BarChart3,
  Camera,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Hash,
  Image as ImageIcon,
  Images,
  Loader2,
  Package,
  ReceiptText,
  Search,
  TriangleAlert,
  X,
  Truck,
} from "lucide-react";

import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import {
  DECKS,
  NUMBER_DECKS,
  PRIMARY_DECKS,
  filterCards,
  loadDeck,
  uploadPhoto,
} from "./decks";

const DECK_ICONS = {
  products: Package,
  customer_photos: Images,
  photo: Camera,
  reports: BarChart3,
  expenses: ReceiptText,
  suppliers: Truck,
};

/** Decks whose card is a photo first: a missing image gets the picture
 *  placeholder, not the deck glyph. */
const IMAGE_DECKS = new Set(["products", "customer_photos", "photo"]);

/** Client-side upload guard: the server has the final say, but a 40MB
 *  video renamed .jpg should fail here with honest words, not hang. */
const MAX_PHOTO_BYTES = 10 * 1024 * 1024;

/** لون كل deck في المحيط: المحيط بيتلوّن بلون الكارت المركّز بهدوء. */
export const DECK_ACCENTS = {
  products: [79, 185, 170],
  customer_photos: [244, 114, 182],
  photo: [251, 191, 36],
  reports: [101, 210, 210],
  expenses: [235, 144, 112],
  suppliers: [158, 148, 235],
};

const GLASS =
  "border border-white/20 bg-gradient-to-b from-white/[0.16] to-white/[0.07] shadow-[0_18px_45px_-18px_rgba(0,0,0,0.65)] backdrop-blur-xl";
const GLASS_HOVER =
  "transition duration-300 hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/60 motion-reduce:transition-none";

function RailButton({ deck, label, active, small = false, onClick }) {
  const Icon = DECK_ICONS[deck];
  return (
    <button
      type="button"
      data-testid={`voice-visual-${deck}`}
      aria-pressed={active}
      aria-label={label}
      onClick={onClick}
      className={`flex items-center justify-center gap-2 text-white/90 sm:justify-start ${GLASS} ${GLASS_HOVER} ${
        small
          ? "rounded-xl px-2 py-1.5 text-[11px] font-medium sm:px-3 sm:text-xs"
          : "rounded-2xl px-2.5 py-2.5 text-xs font-medium sm:px-3.5 sm:text-sm"
      } ${active ? "border-white/45 bg-white/25 text-white" : ""}`}
      style={
        active
          ? {
              boxShadow: `0 10px 30px -10px rgba(${DECK_ACCENTS[deck].join(",")},0.55), inset 0 0 0 1px rgba(${DECK_ACCENTS[deck].join(",")},0.4)`,
            }
          : undefined
      }
    >
      <Icon className={`${small ? "h-3.5 w-3.5" : "h-4 w-4"} shrink-0`} aria-hidden />
      <span className="hidden sm:inline">{label}</span>
    </button>
  );
}

export default function VisualDecks({
  visible = true,
  onVisualFocus = null,
  visualFocusRequest = null,
  onOpenChange = null,
  onSceneCue = null,
  apiFn = undefined,
}) {
  const t = useOptionalT();
  const isRtl = useOptionalLang() === "ar";
  const [openDeck, setOpenDeck] = React.useState(null);
  const [numbersOpen, setNumbersOpen] = React.useState(false);
  const [uploading, setUploading] = React.useState(false);
  const [uploadError, setUploadError] = React.useState(false);
  const uploadInputRef = React.useRef(null);
  const [query, setQuery] = React.useState("");
  const [focusIndex, setFocusIndex] = React.useState(0);
  // Per-deck cache: { status: "loading"|"ready"|"error", cards }
  const [cache, setCache] = React.useState({});
  const cacheRef = React.useRef(cache);
  cacheRef.current = cache;
  const pendingFocusRef = React.useRef(null); // itemId the server asked for
  const lastSentRef = React.useRef(undefined); // last focus sent upstream
  const requestNonceRef = React.useRef(null);

  const labels = React.useMemo(
    () => ({
      stockLeft: t("voice.visual.stockLeft", "فاضل {count}"),
      stockLow: t("voice.visual.stockLow", "فاضل {count} بس"),
      stockOut: t("voice.visual.stockOut", "خلص من المخزون"),
      salesToday: t("voice.visual.salesToday", "مبيعات النهاردة"),
      today: t("voice.visual.today", "النهاردة"),
      sales30: t("voice.visual.sales30", "المبيعات"),
      invoices30: t("voice.visual.invoices30", "الفواتير"),
      returns30: t("voice.visual.returns30", "المرتجعات"),
      pieces30: t("voice.visual.pieces30", "القطع المباعة"),
      last30: t("voice.visual.last30", "آخر ٣٠ يوم"),
      owed: t("voice.visual.owed", "المستحق"),
      creditForShop: t("voice.visual.creditForShop", "رصيد لصالح المحل"),
      customerPhoto: t("voice.visual.customerPhoto", "صورة عميل"),
      myPhoto: t("voice.visual.photo", "صورة من عندي"),
      channels: {
        whatsapp: t("voice.visual.channelWhatsapp", "واتساب"),
        messenger: t("voice.visual.channelMessenger", "ماسنجر"),
        instagram: t("voice.visual.channelInstagram", "إنستجرام"),
        telegram: t("voice.visual.channelTelegram", "تيليجرام"),
        facebook: t("voice.visual.channelFacebook", "فيسبوك"),
        webchat: t("voice.visual.channelWebchat", "ويب شات"),
        web_chat: t("voice.visual.channelWebchat", "ويب شات"),
      },
    }),
    [t],
  );

  const ensureDeck = React.useCallback(
    (deck) => {
      // "photo" is the owner's upload, held in cache by the upload flow;
      // there is no endpoint to load it from.
      if (deck === "photo" || cacheRef.current[deck]) return;
      setCache((current) =>
        current[deck] ? current : { ...current, [deck]: { status: "loading", cards: [] } },
      );
      loadDeck(deck, { apiFn, labels })
        .then((cards) =>
          setCache((current) => ({ ...current, [deck]: { status: "ready", cards } })),
        )
        .catch(() =>
          setCache((current) => ({ ...current, [deck]: { status: "error", cards: [] } })),
        );
    },
    [apiFn, labels],
  );

  const open = React.useCallback(
    (deck, itemId = null) => {
      if (NUMBER_DECKS.includes(deck)) setNumbersOpen(true);
      pendingFocusRef.current = itemId;
      setQuery("");
      setFocusIndex(0);
      setOpenDeck(deck);
      ensureDeck(deck);
    },
    [ensureDeck],
  );

  const close = React.useCallback(() => {
    pendingFocusRef.current = null;
    setQuery("");
    setOpenDeck(null);
  }, []);

  const toggle = React.useCallback(
    (deck) => {
      if (openDeck === deck) close();
      else open(deck);
    },
    [openDeck, close, open],
  );

  // «صورة من عندي»: pick (or shoot) a photo, upload the raw bytes, and
  // show it as the focused card of the "photo" deck — the visual-focus
  // effect below then tells the assistant deck="photo" + its id, and the
  // server resolves the image itself. Any failure is an honest alert;
  // no card appears for a photo the server never confirmed.
  const onPhotoPicked = React.useCallback(
    async (event) => {
      const file = event.target.files?.[0];
      event.target.value = ""; // same file can be picked again after a failure
      if (!file) return;
      if (!file.type?.startsWith("image/") || file.size > MAX_PHOTO_BYTES) {
        setUploadError(true);
        return;
      }
      setUploadError(false);
      setUploading(true);
      try {
        const card = await uploadPhoto(file, { apiFn, labels });
        setCache((current) => ({ ...current, photo: { status: "ready", cards: [card] } }));
        pendingFocusRef.current = null;
        setQuery("");
        setFocusIndex(0);
        setOpenDeck("photo");
      } catch {
        setUploadError(true);
      } finally {
        setUploading(false);
      }
    },
    [apiFn, labels],
  );

  // The orb shrinks while a deck is open; VoiceScreen owns the stage.
  React.useEffect(() => {
    onOpenChange?.(Boolean(visible && openDeck));
  }, [visible, openDeck, onOpenChange]);

  // Server asked to show something: open that deck and focus that item,
  // fetching the deck first if needed. An item that is not there after
  // load is ignored gracefully (pending focus just never matches).
  React.useEffect(() => {
    if (!visualFocusRequest || !DECKS.includes(visualFocusRequest.deck)) return;
    // A "photo" focus can only land on a photo the owner actually
    // uploaded this call; without one there is nothing honest to show.
    if (visualFocusRequest.deck === "photo" && !cacheRef.current.photo) return;
    const nonce = visualFocusRequest.nonce ?? null;
    if (nonce != null && nonce === requestNonceRef.current) return;
    requestNonceRef.current = nonce;
    open(visualFocusRequest.deck, visualFocusRequest.itemId ?? null);
  }, [visualFocusRequest, open]);

  const entry = openDeck ? cache[openDeck] : null;
  const cards = React.useMemo(
    () => (entry?.status === "ready" ? filterCards(entry.cards, query) : []),
    [entry, query],
  );

  // A server-requested focus applies the moment its deck is ready — derived
  // here, not in an effect, so neither the screen nor the assistant ever
  // sees the wrong card focused for a frame while the request lands.
  const pendingIndex =
    pendingFocusRef.current && entry?.status === "ready"
      ? cards.findIndex((card) => card.id === String(pendingFocusRef.current))
      : -1;
  const effectiveIndex =
    cards.length === 0
      ? 0
      : pendingIndex >= 0
        ? pendingIndex
        : Math.min(focusIndex, cards.length - 1);
  const focused = cards.length > 0 ? cards[effectiveIndex] : null;

  // Persist a landed server focus into state (and drop a missing one).
  React.useEffect(() => {
    const wanted = pendingFocusRef.current;
    if (!wanted || !openDeck || entry?.status !== "ready") return;
    if (pendingIndex >= 0) setFocusIndex(pendingIndex);
    pendingFocusRef.current = null;
  }, [pendingIndex, entry?.status, openDeck]);

  const at = (offset) =>
    cards.length ? cards[(effectiveIndex + offset + cards.length) % cards.length] : null;
  // Exactly three cards float: previous peek, focused centre, next peek.
  // With fewer items the peeks that would duplicate a card are dropped.
  const windowCards =
    cards.length >= 3
      ? [
          { card: at(-1), role: "side", offset: -1 },
          { card: at(0), role: "focus", offset: 0 },
          { card: at(1), role: "side", offset: 1 },
        ]
      : cards.length === 2
        ? [
            { card: at(0), role: "focus", offset: 0 },
            { card: at(1), role: "side", offset: 1 },
          ]
        : cards.length === 1
          ? [{ card: at(0), role: "focus", offset: 0 }]
          : [];

  // Scene cue: the ambient layer tints toward the open deck's colour and
  // the orb pulses once per focus change, so the room reacts to the card.
  const cueNonceRef = React.useRef(0);
  const lastCueRef = React.useRef(undefined);
  React.useEffect(() => {
    const key = visible && openDeck ? `${openDeck}:${focused?.id ?? ""}` : null;
    if (key === lastCueRef.current) return;
    lastCueRef.current = key;
    cueNonceRef.current += 1;
    onSceneCue?.({
      accent: key ? DECK_ACCENTS[openDeck] : null,
      focusNonce: cueNonceRef.current,
    });
  }, [visible, openDeck, focused, onSceneCue]);

  // Tell the assistant exactly what the owner is looking at — once per
  // change: the open deck, the focused card, the peeks on its physical
  // left/right (RTL flips which neighbour sits where), the search, and
  // the position among the visible cards. An open deck with no focused
  // card (loading/empty/no-match/error) is sent as itself, and closing
  // the deck — or the rail going away — sends an explicit null, so the
  // assistant never claims cards are open after they shut. The first
  // live moment sends that null too: «ايه اللي قدامي؟» before any deck
  // opens has an honest answer. Focusing via a server request sends the
  // same state once; the dedupe stops any loop.
  React.useEffect(() => {
    let next = null;
    if (visible && openDeck) {
      const previous = windowCards.find((w) => w.offset === -1)?.card ?? null;
      const following = windowCards.find((w) => w.offset === 1)?.card ?? null;
      next = {
        deck: openDeck,
        itemId: focused?.id ?? null,
        leftId: (isRtl ? following : previous)?.id ?? null,
        rightId: (isRtl ? previous : following)?.id ?? null,
        query: query.trim(),
        count: entry?.status === "ready" ? cards.length : null,
        position: focused ? effectiveIndex + 1 : null,
        state:
          entry?.status === "loading" || !entry
            ? "loading"
            : entry.status === "error"
              ? "error"
              : focused
                ? "ready"
                : "empty",
      };
    }
    const key = JSON.stringify(next);
    if (key === lastSentRef.current) return;
    // Before the call is live there is nobody to tell; the state goes out
    // the moment the rail appears.
    if (!visible && lastSentRef.current === undefined) return;
    lastSentRef.current = key;
    onVisualFocus?.(next);
  });

  // Unmount (call ended / minimised): clear the context if a deck was
  // the last thing sent. A closed state already said everything.
  React.useEffect(
    () => () => {
      if (lastSentRef.current && lastSentRef.current !== "null") onVisualFocus?.(null);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  const step = React.useCallback(
    (delta) => {
      if (!cards.length) return;
      pendingFocusRef.current = null;
      setFocusIndex((effectiveIndex + delta + cards.length) % cards.length);
    },
    [cards.length, effectiveIndex],
  );
  // Physical arrows: the left button moves toward the card peeking on the
  // left — "next" in RTL, "previous" in LTR. Keyboard mirrors the buttons.
  const goLeft = React.useCallback(() => step(isRtl ? 1 : -1), [step, isRtl]);
  const goRight = React.useCallback(() => step(isRtl ? -1 : 1), [step, isRtl]);

  // Escape closes the deck (clearing a search first) instead of minimising
  // the call; arrows switch cards. Capture phase, so this runs before
  // VoiceScreen's window keydown and can stop it. Typing in the search
  // keeps its arrows for the caret.
  React.useEffect(() => {
    if (!openDeck) return undefined;
    const onKey = (event) => {
      const inSearch = event.target?.dataset?.testid === "voice-visual-search";
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        if (inSearch && query) setQuery("");
        else close();
        return;
      }
      if (inSearch || event.target?.tagName === "INPUT") return;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        goLeft();
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        goRight();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [openDeck, query, close, goLeft, goRight]);

  // Focused card leans a few degrees toward the pointer (direct style
  // writes, no re-render); reduced-motion users get a still card.
  const focusCardRef = React.useRef(null);
  const tiltCard = React.useCallback((event) => {
    const el = focusCardRef.current;
    if (!el || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) return;
    const rect = el.getBoundingClientRect();
    const x = (event.clientX - rect.left) / Math.max(1, rect.width) - 0.5;
    const y = (event.clientY - rect.top) / Math.max(1, rect.height) - 0.5;
    el.style.transform = `perspective(700px) rotateY(${x * 7}deg) rotateX(${-y * 7}deg)`;
  }, []);
  const untiltCard = React.useCallback(() => {
    if (focusCardRef.current) focusCardRef.current.style.transform = "";
  }, []);

  if (!visible) return null;

  const deckLabel = (deck) =>
    t(
      `voice.visual.${deck}`,
      {
        products: "منتجات",
        customer_photos: "صور العملاء",
        photo: "صورة من عندي",
        reports: "تقارير",
        expenses: "مصروفات",
        suppliers: "موردين",
      }[deck],
    );

  // Empty/loading/error: a small elegant glass card, not a blank slab —
  // icon, one honest line, and a hint that says what happens next.
  const emptyCopy = {
    products: [
      t("voice.visual.emptyProducts", "لسه مفيش منتجات"),
      t("voice.visual.emptyProductsHint", "ضيف أول منتج وهتلاقيه هنا على طول."),
    ],
    reports: [
      t("voice.visual.emptyReports", "لسه مفيش مبيعات"),
      t("voice.visual.emptyReportsHint", "أول ما تبيع، أرقامك هتظهر هنا."),
    ],
    expenses: [
      t("voice.visual.emptyExpenses", "لسه مفيش مصروفات"),
      t("voice.visual.emptyExpensesHint", "سجّل أول مصروف وهتلاقيه هنا."),
    ],
    suppliers: [
      t("voice.visual.emptySuppliers", "لسه مفيش موردين"),
      t("voice.visual.emptySuppliersHint", "ضيف أول مورد وهتلاقيه هنا."),
    ],
    customer_photos: [
      t("voice.visual.emptyCustomerPhotos", "لسه مفيش صور من العملاء"),
      t("voice.visual.emptyCustomerPhotosHint", "أول ما عميل يبعت صورة موديل، هتلاقيها هنا."),
    ],
    photo: [
      t("voice.visual.emptyPhoto", "لسه ما رفعتش صورة"),
      t("voice.visual.emptyPhotoHint", "دوس «صورة من عندي» وورّي المساعد الصورة."),
    ],
  };
  const stateCard = (testid, icon, title, hint) => (
    <div
      data-testid={testid}
      role="status"
      className={`voice-card-in mx-auto flex w-[min(280px,72vw)] flex-col items-center gap-1.5 rounded-3xl px-5 py-4 text-center ${GLASS}`}
    >
      <span
        aria-hidden
        className="mb-1 grid h-11 w-11 place-items-center rounded-full bg-white/10 text-white/85 ring-1 ring-white/25"
      >
        {icon}
      </span>
      <span className="text-sm font-semibold text-white">{title}</span>
      {hint ? <span className="text-xs leading-relaxed text-white/60">{hint}</span> : null}
    </div>
  );

  return (
    <>
      {/* Rail: physical left, always — HAMED's approved form. Visual-first:
          products + customer photos + the owner's own photo lead; the
          numbers decks (easy by voice) sit smaller under «أرقام». */}
      <nav
        data-testid="voice-visual-rail"
        aria-label={t("voice.visual.rail", "عرض بصري")}
        className="absolute left-3 top-1/2 z-20 flex -translate-y-1/2 flex-col gap-2 sm:left-5"
      >
        {PRIMARY_DECKS.map((deck) => (
          <RailButton
            key={deck}
            deck={deck}
            label={deckLabel(deck)}
            active={openDeck === deck}
            onClick={() => toggle(deck)}
          />
        ))}
        <button
          type="button"
          data-testid="voice-visual-photo"
          aria-pressed={openDeck === "photo"}
          aria-label={deckLabel("photo")}
          disabled={uploading}
          onClick={() => {
            if (openDeck === "photo") close();
            else uploadInputRef.current?.click();
          }}
          className={`flex items-center justify-center gap-2 rounded-2xl px-2.5 py-2.5 text-xs font-medium text-white/90 disabled:opacity-60 sm:justify-start sm:px-3.5 sm:text-sm ${GLASS} ${GLASS_HOVER} ${
            openDeck === "photo" ? "border-white/45 bg-white/25 text-white" : ""
          }`}
          style={
            openDeck === "photo"
              ? {
                  boxShadow: `0 10px 30px -10px rgba(${DECK_ACCENTS.photo.join(",")},0.55), inset 0 0 0 1px rgba(${DECK_ACCENTS.photo.join(",")},0.4)`,
                }
              : undefined
          }
        >
          {uploading ? (
            <Loader2 className="h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden />
          ) : (
            <Camera className="h-4 w-4 shrink-0" aria-hidden />
          )}
          <span className="hidden sm:inline">
            {uploading ? t("voice.visual.uploading", "بنرفع الصورة…") : deckLabel("photo")}
          </span>
        </button>
        <input
          ref={uploadInputRef}
          type="file"
          accept="image/*"
          capture="environment"
          data-testid="voice-visual-upload-input"
          aria-label={deckLabel("photo")}
          className="hidden"
          onChange={onPhotoPicked}
        />
        {uploadError ? (
          <div
            data-testid="voice-visual-upload-error"
            role="alert"
            className={`w-44 rounded-2xl px-3 py-2.5 text-xs leading-relaxed text-white/90 ${GLASS}`}
          >
            <span className="font-semibold text-white">
              {t("voice.visual.uploadError", "معرفناش نرفع الصورة.")}
            </span>{" "}
            {t("voice.visual.uploadErrorHint", "جرّب صورة أصغر، أو دوس «صورة من عندي» تاني.")}
          </div>
        ) : null}
        <button
          type="button"
          data-testid="voice-visual-numbers"
          aria-expanded={numbersOpen || NUMBER_DECKS.includes(openDeck)}
          aria-label={t("voice.visual.numbers", "أرقام")}
          onClick={() => setNumbersOpen((v) => !v)}
          className={`mt-1 flex items-center justify-center gap-1.5 rounded-xl px-2 py-1.5 text-[11px] font-medium text-white/70 sm:justify-start sm:px-3 sm:text-xs ${GLASS} ${GLASS_HOVER}`}
        >
          <Hash className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="hidden sm:inline">{t("voice.visual.numbers", "أرقام")}</span>
          <ChevronDown
            className={`hidden h-3.5 w-3.5 shrink-0 transition motion-reduce:transition-none sm:block ${
              numbersOpen || NUMBER_DECKS.includes(openDeck) ? "rotate-180" : ""
            }`}
            aria-hidden
          />
        </button>
        {numbersOpen || NUMBER_DECKS.includes(openDeck)
          ? NUMBER_DECKS.map((deck) => (
              <RailButton
                key={deck}
                deck={deck}
                label={deckLabel(deck)}
                active={openDeck === deck}
                small
                onClick={() => toggle(deck)}
              />
            ))
          : null}
      </nav>

      {openDeck ? (
        <div
          data-testid="voice-visual-deck"
          data-deck={openDeck}
          // 36%, not 41%: search pill + card (~256px) must clear the
          // status/timer/controls stack anchored to the bottom, even on
          // short viewports — at 41% the loading card overlapped it.
          className="absolute inset-x-0 top-[36%] z-10 pl-[64px] pr-2 sm:px-24"
        >
          <div className="mx-auto w-full max-w-3xl">
            {/* One small transparent search pill above the cards. */}
            <div
              className={`mx-auto mb-3 flex w-64 max-w-full items-center gap-2 rounded-full py-1.5 pe-1.5 ps-3.5 transition focus-within:ring-2 focus-within:ring-white/50 motion-reduce:transition-none ${GLASS}`}
            >
              <Search className="h-4 w-4 shrink-0 text-white/60" aria-hidden />
              <input
                type="search"
                data-testid="voice-visual-search"
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setFocusIndex(0); // first match takes focus
                }}
                placeholder={t("voice.visual.search", "دوّر…")}
                aria-label={t("voice.visual.searchLabel", "بحث في الكروت")}
                className="w-full min-w-0 bg-transparent text-sm text-white outline-none placeholder:text-white/50 [&::-webkit-search-cancel-button]:hidden"
              />
              {query && entry?.status === "ready" ? (
                <span
                  data-testid="voice-visual-search-count"
                  dir="ltr"
                  className="shrink-0 rounded-full bg-white/15 px-2 py-0.5 text-[11px] font-medium tabular-nums text-white/85"
                >
                  {cards.length}/{entry.cards.length}
                </span>
              ) : null}
              {query ? (
                <button
                  type="button"
                  data-testid="voice-visual-search-clear"
                  aria-label={t("voice.visual.clearSearch", "امسح البحث")}
                  onClick={() => {
                    setQuery("");
                    setFocusIndex(0);
                  }}
                  className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-white/10 text-white/80 transition hover:bg-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/60 motion-reduce:transition-none"
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                </button>
              ) : null}
            </div>

            <div className="relative">
              {entry?.status === "loading" || !entry
                ? stateCard(
                    "voice-visual-loading",
                    <Loader2 className="h-5 w-5 animate-spin motion-reduce:animate-none" aria-hidden />,
                    t("voice.visual.loading", "بنجيب البيانات…"),
                    null,
                  )
                : entry.status === "error"
                  ? stateCard(
                      "voice-visual-error",
                      <TriangleAlert className="h-5 w-5" aria-hidden />,
                      t("voice.visual.error", "معرفناش نجيب البيانات."),
                      t("voice.visual.errorHint", "اقفل الكروت وافتحها تاني، أو اسأل المساعد بصوتك."),
                    )
                  : cards.length === 0
                    ? (() => {
                        const Icon = DECK_ICONS[openDeck];
                        const [title, hint] = query
                          ? [
                              t("voice.visual.noMatch", "مفيش حاجة مطابقة لبحثك."),
                              t("voice.visual.noMatchHint", "جرّب كلمة تانية أو امسح البحث."),
                            ]
                          : (emptyCopy[openDeck] ?? [
                              t("voice.visual.empty", "مفيش حاجة هنا لسه."),
                              null,
                            ]);
                        return stateCard(
                          "voice-visual-empty",
                          <Icon className="h-5 w-5" aria-hidden />,
                          title,
                          hint,
                        );
                      })()
                    : (
                        <div className="flex items-center justify-center gap-2 sm:gap-3">
                          {windowCards.map(({ card, role, offset }) => {
                            const isFocus = role === "focus";
                            const DeckIcon = DECK_ICONS[openDeck];
                            const accentRgb = DECK_ACCENTS[openDeck].join(",");
                            const stockBadge =
                              openDeck === "products" && card.stockState
                                ? {
                                    ok: [
                                      "border-emerald-300/35 bg-emerald-400/15 text-emerald-100",
                                      "bg-emerald-300",
                                      labels.stockLeft.replace("{count}", String(card.stock)),
                                    ],
                                    low: [
                                      "border-amber-300/40 bg-amber-400/20 text-amber-100",
                                      "bg-amber-300",
                                      labels.stockLow.replace("{count}", String(card.stock)),
                                    ],
                                    out: [
                                      "border-rose-300/40 bg-rose-400/20 text-rose-100",
                                      "bg-rose-300",
                                      labels.stockOut,
                                    ],
                                  }[card.stockState]
                                : null;
                            const body = (
                              <>
                                {card.imageUrl || IMAGE_DECKS.has(openDeck) ? (
                                  <span className="relative block w-full overflow-hidden rounded-[20px] ring-1 ring-white/25">
                                    {card.imageUrl ? (
                                      <img
                                        src={card.imageUrl}
                                        alt=""
                                        className={`w-full object-cover object-center ${
                                          isFocus ? "h-20 sm:h-24" : "h-14 sm:h-[72px]"
                                        }`}
                                      />
                                    ) : (
                                      <span
                                        aria-hidden
                                        className={`grid w-full place-items-center bg-white/10 text-white/45 ${
                                          isFocus ? "h-20 sm:h-24" : "h-14 sm:h-[72px]"
                                        }`}
                                      >
                                        <ImageIcon className={isFocus ? "h-8 w-8" : "h-6 w-6"} />
                                      </span>
                                    )}
                                    <span
                                      aria-hidden
                                      className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/25 via-transparent to-transparent"
                                    />
                                    {/* Colour dots + size chips ride the photo's
                                        lower edge — the card's size is the
                                        motion team's, not ours to grow. */}
                                    {isFocus &&
                                    (card.colors?.length || card.sizes?.length) ? (
                                      <span className="absolute inset-x-0 bottom-0 flex items-end justify-between gap-2 px-2 pb-1.5">
                                        <span
                                          data-testid="voice-visual-colors"
                                          className="flex items-center gap-1"
                                        >
                                          {card.colors.slice(0, 6).map((color) => (
                                            <span
                                              key={color.name}
                                              title={color.name}
                                              aria-label={color.name}
                                              className="h-3.5 w-3.5 rounded-full ring-1 ring-white/70"
                                              style={{ backgroundColor: color.hex }}
                                            />
                                          ))}
                                          {card.colors.length > 6 ? (
                                            <span className="rounded-full bg-black/40 px-1.5 py-px text-[10px] font-semibold text-white backdrop-blur">
                                              +{card.colors.length - 6}
                                            </span>
                                          ) : null}
                                        </span>
                                        <span
                                          data-testid="voice-visual-sizes"
                                          className="flex items-center gap-1"
                                        >
                                          {card.sizes.slice(0, 5).map((size) => (
                                            <span
                                              key={size}
                                              className="rounded-full bg-black/40 px-1.5 py-px text-[10px] font-semibold text-white backdrop-blur"
                                            >
                                              {size}
                                            </span>
                                          ))}
                                          {card.sizes.length > 5 ? (
                                            <span className="rounded-full bg-black/40 px-1.5 py-px text-[10px] font-semibold text-white backdrop-blur">
                                              +{card.sizes.length - 5}
                                            </span>
                                          ) : null}
                                        </span>
                                      </span>
                                    ) : null}
                                  </span>
                                ) : (
                                  <span
                                    aria-hidden
                                    className={`mx-auto grid place-items-center rounded-full ring-1 ${
                                      isFocus ? "h-12 w-12" : "hidden h-10 w-10 sm:grid"
                                    }`}
                                    style={{
                                      backgroundColor: `rgba(${accentRgb},0.18)`,
                                      color: `rgb(${accentRgb})`,
                                      boxShadow: `inset 0 0 0 1px rgba(${accentRgb},0.45)`,
                                    }}
                                  >
                                    <DeckIcon className={isFocus ? "h-6 w-6" : "h-5 w-5"} />
                                  </span>
                                )}
                                <span
                                  className={`font-semibold leading-snug text-white ${
                                    isFocus
                                      ? "line-clamp-2 block text-base sm:text-lg"
                                      : "hidden truncate text-xs sm:block sm:text-sm"
                                  }`}
                                >
                                  {card.title}
                                </span>
                                {card.valueLabel ? (
                                  <span
                                    className={`mx-auto w-fit rounded-full bg-white/12 px-2.5 py-0.5 text-[11px] font-medium text-white/75 ring-1 ring-white/15 ${
                                      isFocus ? "block" : "hidden sm:block"
                                    }`}
                                  >
                                    {card.valueLabel}
                                  </span>
                                ) : null}
                                {card.value ? (
                                  <span
                                    dir="auto"
                                    className={`truncate font-bold tabular-nums tracking-tight text-white ${
                                      isFocus
                                        ? "block text-2xl sm:text-[28px] sm:leading-8"
                                        : "hidden text-sm sm:block sm:text-base"
                                    }`}
                                  >
                                    {card.value}
                                  </span>
                                ) : null}
                                {card.body ? (
                                  <span
                                    data-testid="voice-visual-card-body"
                                    className={`text-xs leading-relaxed text-white/75 ${
                                      isFocus ? "line-clamp-2 block" : "hidden"
                                    }`}
                                  >
                                    {card.body}
                                  </span>
                                ) : null}
                                {stockBadge ? (
                                  <span
                                    data-testid="voice-visual-stock"
                                    data-stock-state={card.stockState}
                                    className={`mx-auto w-fit items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                                      isFocus ? "flex" : "hidden sm:flex"
                                    } ${stockBadge[0]}`}
                                  >
                                    <span
                                      aria-hidden
                                      className={`h-1.5 w-1.5 shrink-0 rounded-full ${stockBadge[1]}`}
                                    />
                                    {stockBadge[2]}
                                  </span>
                                ) : card.sub ? (
                                  <span
                                    className={`truncate text-xs text-white/65 ${
                                      isFocus ? "block" : "hidden sm:block"
                                    }`}
                                  >
                                    {card.sub}
                                  </span>
                                ) : null}
                              </>
                            );
                            const accent = DECK_ACCENTS[openDeck];
                            const classes = `voice-card-in flex min-w-0 flex-col justify-center gap-1.5 overflow-hidden rounded-[26px] py-3.5 text-center sm:px-4 ${isFocus ? "px-3" : "px-1.5"} ${GLASS} ${
                              isFocus
                                ? "h-48 w-[min(320px,54vw)] shrink-0 sm:h-56 sm:w-80"
                                : "h-40 flex-1 scale-[0.96] opacity-85 saturate-[0.85] sm:h-48"
                            } transition duration-300 motion-reduce:transition-none`;
                            const cardStyle = {
                              animationDelay: `${Math.abs(offset) * 70}ms`,
                              ...(isFocus
                                ? {
                                    boxShadow: `0 24px 60px -14px rgba(${accent.join(",")},0.55), 0 18px 45px -18px rgba(0,0,0,0.65), inset 0 0 0 1px rgba(${accent.join(",")},0.45)`,
                                  }
                                : null),
                            };
                            return isFocus ? (
                              <article
                                key={`${card.id}-focus`}
                                data-testid="voice-visual-card"
                                data-card-id={card.id}
                                data-focused="true"
                                aria-current="true"
                                className={classes}
                                style={cardStyle}
                                ref={focusCardRef}
                                onPointerMove={tiltCard}
                                onPointerLeave={untiltCard}
                              >
                                {body}
                              </article>
                            ) : (
                              <button
                                key={`${card.id}-side-${offset}`}
                                type="button"
                                data-testid="voice-visual-card"
                                data-card-id={card.id}
                                aria-label={card.title}
                                onClick={() => step(offset)}
                                className={`${classes} ${GLASS_HOVER}`}
                                style={cardStyle}
                              >
                                {body}
                              </button>
                            );
                          })}
                        </div>
                      )}

              {cards.length > 1 ? (
                <>
                  <button
                    type="button"
                    data-testid="voice-visual-left"
                    aria-label={t("voice.visual.previous", "اللي قبله")}
                    onClick={goLeft}
                    className={`absolute left-0 top-1/2 grid h-11 w-11 -translate-y-1/2 place-items-center rounded-full text-white/90 active:scale-95 sm:-translate-x-[calc(100%+8px)] ${GLASS} ${GLASS_HOVER}`}
                  >
                    <ChevronLeft className="h-5 w-5" aria-hidden />
                  </button>
                  <button
                    type="button"
                    data-testid="voice-visual-right"
                    aria-label={t("voice.visual.next", "اللي بعده")}
                    onClick={goRight}
                    className={`absolute right-0 top-1/2 grid h-11 w-11 -translate-y-1/2 place-items-center rounded-full text-white/90 active:scale-95 sm:translate-x-[calc(100%+8px)] ${GLASS} ${GLASS_HOVER}`}
                  >
                    <ChevronRight className="h-5 w-5" aria-hidden />
                  </button>
                </>
              ) : null}
            </div>

            {cards.length > 1 && focused ? (
              <p
                data-testid="voice-visual-position"
                dir="ltr"
                className="mx-auto mt-3 hidden w-fit rounded-full bg-white/10 px-2.5 py-0.5 text-[11px] font-medium tabular-nums text-white/70 ring-1 ring-white/15 backdrop-blur sm:block"
              >
                {effectiveIndex + 1} / {cards.length}
              </p>
            ) : null}
            <p
              data-testid="voice-visual-hint"
              className="mt-2 hidden text-center text-[11px] text-white/45 sm:block"
            >
              {t(
                "voice.visual.hint",
                "اسأل المساعد عن الكارت اللي قدامك، أو بدّل بالأسهم",
              )}
            </p>
          </div>
        </div>
      ) : null}
    </>
  );
}
