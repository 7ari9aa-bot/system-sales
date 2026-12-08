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
 *  التركيز بيتبعت للمساعد (onVisualFocus) عشان يشوف اللي المالك شايفه،
 *  والسيرفر يقدر يطلب تركيز (visualFocusRequest) فيفتح الـdeck ويركّز
 *  على العنصر — من غير ما ده يعمل حلقة: نفس العنصر ما بيتبعتش مرتين.
 */
import React from "react";
import {
  BarChart3,
  ChevronLeft,
  ChevronRight,
  Image as ImageIcon,
  Package,
  ReceiptText,
  Search,
  Truck,
} from "lucide-react";

import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { DECKS, filterCards, loadDeck } from "./decks";

const DECK_ICONS = {
  products: Package,
  reports: BarChart3,
  expenses: ReceiptText,
  suppliers: Truck,
};

const GLASS = "border border-white/15 bg-white/10 backdrop-blur";
const GLASS_HOVER = "transition hover:bg-white/20 motion-reduce:transition-none";

export default function VisualDecks({
  visible = true,
  onVisualFocus = null,
  visualFocusRequest = null,
  onOpenChange = null,
  apiFn = undefined,
}) {
  const t = useOptionalT();
  const isRtl = useOptionalLang() === "ar";
  const [openDeck, setOpenDeck] = React.useState(null);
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
      salesToday: t("voice.visual.salesToday", "مبيعات النهاردة"),
      today: t("voice.visual.today", "النهاردة"),
      sales30: t("voice.visual.sales30", "المبيعات"),
      invoices30: t("voice.visual.invoices30", "الفواتير"),
      returns30: t("voice.visual.returns30", "المرتجعات"),
      pieces30: t("voice.visual.pieces30", "القطع المباعة"),
      last30: t("voice.visual.last30", "آخر ٣٠ يوم"),
      owed: t("voice.visual.owed", "المستحق"),
      creditForShop: t("voice.visual.creditForShop", "رصيد لصالح المحل"),
    }),
    [t],
  );

  const ensureDeck = React.useCallback(
    (deck) => {
      if (cacheRef.current[deck]) return;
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

  // The orb shrinks while a deck is open; VoiceScreen owns the stage.
  React.useEffect(() => {
    onOpenChange?.(Boolean(visible && openDeck));
  }, [visible, openDeck, onOpenChange]);

  // Server asked to show something: open that deck and focus that item,
  // fetching the deck first if needed. An item that is not there after
  // load is ignored gracefully (pending focus just never matches).
  React.useEffect(() => {
    if (!visualFocusRequest || !DECKS.includes(visualFocusRequest.deck)) return;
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

  // Apply a server-requested focus once its deck has loaded.
  React.useEffect(() => {
    const wanted = pendingFocusRef.current;
    if (!wanted || !openDeck || entry?.status !== "ready") return;
    const index = cards.findIndex((card) => card.id === String(wanted));
    if (index >= 0) setFocusIndex(index);
    pendingFocusRef.current = null;
  }, [cards, entry?.status, openDeck]);

  const focused =
    cards.length > 0 ? cards[Math.min(focusIndex, cards.length - 1)] : null;

  // Tell the assistant what the owner is looking at — once per change,
  // and null when the deck closes or the rail goes away. Focusing via a
  // server request sends the same item once; the dedupe stops any loop.
  React.useEffect(() => {
    const next =
      visible && openDeck && focused ? { deck: openDeck, itemId: focused.id } : null;
    const key = next ? `${next.deck}:${next.itemId}` : null;
    if (key === lastSentRef.current) return;
    if (key == null && lastSentRef.current === undefined) return;
    lastSentRef.current = key;
    onVisualFocus?.(next);
  }, [visible, openDeck, focused, onVisualFocus]);

  // Unmount (call ended): clear the context if we ever sent one.
  React.useEffect(
    () => () => {
      if (lastSentRef.current != null) onVisualFocus?.(null);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  const step = React.useCallback(
    (delta) => {
      setFocusIndex((current) => {
        if (!cards.length) return 0;
        return (current + delta + cards.length) % cards.length;
      });
    },
    [cards.length],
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

  if (!visible) return null;

  const deckLabel = (deck) =>
    t(
      `voice.visual.${deck}`,
      { products: "منتجات", reports: "تقارير", expenses: "مصروفات", suppliers: "موردين" }[deck],
    );

  const at = (offset) =>
    cards.length
      ? cards[(Math.min(focusIndex, cards.length - 1) + offset + cards.length) % cards.length]
      : null;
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

  const stateCard = (testid, text) => (
    <div
      data-testid={testid}
      role="status"
      className={`mx-auto grid h-44 w-[min(320px,62vw)] place-items-center rounded-3xl px-5 text-center text-sm text-white/85 sm:h-52 ${GLASS}`}
    >
      {text}
    </div>
  );

  return (
    <>
      {/* Rail: physical left, always — HAMED's approved form. */}
      <nav
        data-testid="voice-visual-rail"
        aria-label={t("voice.visual.rail", "عرض بصري")}
        className="absolute left-3 top-1/2 z-20 flex -translate-y-1/2 flex-col gap-2 sm:left-5"
      >
        {DECKS.map((deck) => {
          const Icon = DECK_ICONS[deck];
          const active = openDeck === deck;
          return (
            <button
              key={deck}
              type="button"
              data-testid={`voice-visual-${deck}`}
              aria-pressed={active}
              aria-label={deckLabel(deck)}
              onClick={() => toggle(deck)}
              className={`flex items-center justify-center gap-2 rounded-2xl px-2.5 py-2.5 text-xs font-medium text-white/90 sm:justify-start sm:px-3.5 sm:text-sm ${GLASS} ${GLASS_HOVER} ${
                active ? "border-white/40 bg-white/25 text-white" : ""
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden />
              <span className="hidden sm:inline">{deckLabel(deck)}</span>
            </button>
          );
        })}
      </nav>

      {openDeck ? (
        <div
          data-testid="voice-visual-deck"
          data-deck={openDeck}
          className="absolute inset-x-0 top-[41%] z-10 pl-[64px] pr-2 sm:px-24"
        >
          <div className="mx-auto w-full max-w-3xl">
            {/* One small transparent search pill above the cards. */}
            <label
              className={`mx-auto mb-3 flex w-56 max-w-full items-center gap-2 rounded-full px-3.5 py-2 ${GLASS}`}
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
                className="w-full min-w-0 bg-transparent text-sm text-white outline-none placeholder:text-white/50"
              />
            </label>

            <div className="relative">
              {entry?.status === "loading" || !entry
                ? stateCard("voice-visual-loading", t("voice.visual.loading", "بنجيب البيانات…"))
                : entry.status === "error"
                  ? stateCard(
                      "voice-visual-error",
                      t("voice.visual.error", "معرفناش نجيب البيانات. جرّب تاني."),
                    )
                  : cards.length === 0
                    ? stateCard(
                        "voice-visual-empty",
                        query
                          ? t("voice.visual.noMatch", "مفيش حاجة مطابقة لبحثك.")
                          : t("voice.visual.empty", "مفيش حاجة هنا لسه."),
                      )
                    : (
                        <div className="flex items-stretch justify-center gap-2 sm:gap-3">
                          {windowCards.map(({ card, role, offset }) => {
                            const isFocus = role === "focus";
                            const body = (
                              <>
                                {card.imageUrl ? (
                                  <img
                                    src={card.imageUrl}
                                    alt=""
                                    className={`w-full rounded-2xl object-cover ${
                                      isFocus ? "h-16 sm:h-20" : "h-12 sm:h-16"
                                    }`}
                                  />
                                ) : openDeck === "products" ? (
                                  <span
                                    aria-hidden
                                    className={`grid w-full place-items-center rounded-2xl bg-white/10 text-white/50 ${
                                      isFocus ? "h-16 sm:h-20" : "h-12 sm:h-16"
                                    }`}
                                  >
                                    <ImageIcon className="h-6 w-6" />
                                  </span>
                                ) : null}
                                <span
                                  className={`truncate font-semibold text-white ${
                                    isFocus
                                      ? "block text-base sm:text-lg"
                                      : "hidden text-xs sm:block sm:text-sm"
                                  }`}
                                >
                                  {card.title}
                                </span>
                                {card.valueLabel ? (
                                  <span
                                    className={`text-[11px] text-white/60 ${
                                      isFocus ? "block" : "hidden sm:block"
                                    }`}
                                  >
                                    {card.valueLabel}
                                  </span>
                                ) : null}
                                <span
                                  className={`truncate font-bold text-white ${
                                    isFocus
                                      ? "block text-xl sm:text-2xl"
                                      : "hidden text-sm sm:block sm:text-base"
                                  }`}
                                >
                                  {card.value}
                                </span>
                                {card.sub ? (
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
                            const classes = `flex min-w-0 flex-col justify-center gap-1 overflow-hidden rounded-3xl px-3 py-3 text-center sm:px-4 ${GLASS} ${
                              isFocus
                                ? "h-44 w-[min(320px,52vw)] shrink-0 sm:h-52 sm:w-80"
                                : "h-44 flex-1 scale-[0.94] opacity-70 sm:h-52"
                            } transition motion-reduce:transition-none`;
                            return isFocus ? (
                              <article
                                key={`${card.id}-focus`}
                                data-testid="voice-visual-card"
                                data-card-id={card.id}
                                data-focused="true"
                                aria-current="true"
                                className={classes}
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
                    className={`absolute left-0 top-1/2 grid h-11 w-11 -translate-y-1/2 place-items-center rounded-full text-white/90 sm:-translate-x-[calc(100%+8px)] ${GLASS} ${GLASS_HOVER}`}
                  >
                    <ChevronLeft className="h-5 w-5" aria-hidden />
                  </button>
                  <button
                    type="button"
                    data-testid="voice-visual-right"
                    aria-label={t("voice.visual.next", "اللي بعده")}
                    onClick={goRight}
                    className={`absolute right-0 top-1/2 grid h-11 w-11 -translate-y-1/2 place-items-center rounded-full text-white/90 sm:translate-x-[calc(100%+8px)] ${GLASS} ${GLASS_HOVER}`}
                  >
                    <ChevronRight className="h-5 w-5" aria-hidden />
                  </button>
                </>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
