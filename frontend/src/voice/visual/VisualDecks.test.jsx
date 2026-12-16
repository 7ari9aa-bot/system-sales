// @vitest-environment jsdom
/** Visual assistant decks: rail toggles, three glass cards, arrows,
 *  search-to-first-match, honest states, and the focus protocol both ways. */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import VisualDecks, { DECK_ACCENTS } from "./VisualDecks";

afterEach(cleanup);

const PRODUCTS = [
  { id: "p1", title: "فستان أحمر", images: [], variants: [{ id: "v1", price: "450.00", is_active: true }] },
  { id: "p2", title: "بلوزة بيضاء", images: [], variants: [{ id: "v2", price: "250.00", is_active: true }] },
  { id: "p3", title: "بنطلون جينز", images: [], variants: [{ id: "v3", price: "600.00", is_active: true }] },
  { id: "p4", title: "جاكيت شتوي", images: [], variants: [{ id: "v4", price: "900.00", is_active: true }] },
];

const CUSTOMER_PHOTOS = [
  {
    id: "ph1",
    image_url: "https://img.example/model.jpg",
    customer_name: "منى",
    channel: "whatsapp",
    body: "الموديل ده عندكم؟",
    created_at: "2026-12-07T18:30:00Z",
    conversation_id: "conv1",
  },
  {
    id: "ph2",
    image_url: "https://img.example/shoe.jpg",
    customer_name: "سارة",
    channel: "instagram",
    body: "",
    created_at: "2026-12-06T10:00:00Z",
    conversation_id: "conv2",
  },
];

function apiFor(products = PRODUCTS) {
  return vi.fn(async (path, opts) => {
    if (path.startsWith("/products")) return products;
    if (path.startsWith("/inventory/balances")) return [];
    if (path.startsWith("/suppliers")) return [];
    if (path.startsWith("/voice/visual/customer-photos")) return CUSTOMER_PHOTOS;
    if (path === "/voice/visual/photo" && opts?.method === "POST") {
      return { id: "up1", image_url: "https://img.example/mine.jpg" };
    }
    return [];
  });
}

const focusedCard = () =>
  screen.getAllByTestId("voice-visual-card").find((el) => el.dataset.focused === "true");

describe("VisualDecks", () => {
  it("rail is visual-first: products, customer photos, my photo; numbers collapsed under «أرقام»", async () => {
    const onOpenChange = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onOpenChange={onOpenChange} />);
    for (const deck of ["products", "customer_photos", "photo"]) {
      expect(screen.getByTestId(`voice-visual-${deck}`)).toBeTruthy();
    }
    // Reports/expenses/suppliers are secondary: hidden until «أرقام» opens.
    for (const deck of ["reports", "expenses", "suppliers"]) {
      expect(screen.queryByTestId(`voice-visual-${deck}`)).toBeNull();
    }
    fireEvent.click(screen.getByTestId("voice-visual-numbers"));
    for (const deck of ["reports", "expenses", "suppliers"]) {
      expect(screen.getByTestId(`voice-visual-${deck}`)).toBeTruthy();
    }
    expect(screen.queryByTestId("voice-visual-deck")).toBeNull();

    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    // Exactly three cards float: focused centre + two peeks.
    expect(screen.getAllByTestId("voice-visual-card")).toHaveLength(3);
    expect(focusedCard().dataset.cardId).toBe("p1");
    expect(onOpenChange).toHaveBeenLastCalledWith(true);

    fireEvent.click(screen.getByTestId("voice-visual-products"));
    expect(screen.queryByTestId("voice-visual-deck")).toBeNull();
    expect(onOpenChange).toHaveBeenLastCalledWith(false);
  });

  it("arrows and side-card clicks move focus; keyboard arrows too", async () => {
    render(<VisualDecks apiFn={apiFor()} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");

    // RTL: the left physical arrow advances to the next card.
    fireEvent.click(screen.getByTestId("voice-visual-left"));
    expect(focusedCard().dataset.cardId).toBe("p2");
    fireEvent.click(screen.getByTestId("voice-visual-right"));
    expect(focusedCard().dataset.cardId).toBe("p1");

    const peek = screen
      .getAllByTestId("voice-visual-card")
      .find((el) => el.dataset.cardId === "p2" && !el.dataset.focused);
    fireEvent.click(peek);
    expect(focusedCard().dataset.cardId).toBe("p2");

    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(focusedCard().dataset.cardId).toBe("p3");
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(focusedCard().dataset.cardId).toBe("p2");
  });

  it("search filters the deck and focuses the first match", async () => {
    render(<VisualDecks apiFn={apiFor()} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");

    fireEvent.change(screen.getByTestId("voice-visual-search"), {
      target: { value: "جينز" },
    });
    expect(focusedCard().dataset.cardId).toBe("p3");
    expect(screen.getAllByTestId("voice-visual-card")).toHaveLength(1);

    fireEvent.change(screen.getByTestId("voice-visual-search"), {
      target: { value: "مش موجود خالص" },
    });
    expect(screen.getByTestId("voice-visual-empty")).toBeTruthy();
  });

  it("empty and error decks are honest glass cards, never fake data", async () => {
    const { unmount } = render(<VisualDecks apiFn={apiFor([])} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByTestId("voice-visual-empty");
    unmount();

    render(
      <VisualDecks
        apiFn={vi.fn(async () => {
          throw new Error("down");
        })}
      />,
    );
    fireEvent.click(screen.getByTestId("voice-visual-numbers"));
    fireEvent.click(screen.getByTestId("voice-visual-suppliers"));
    await screen.findByTestId("voice-visual-error");
  });

  it("error deck recovers: retry refetches instead of caching the failure (E-05)", async () => {
    let calls = 0;
    const apiFn = vi.fn(async () => {
      calls += 1;
      if (calls === 1) throw new Error("down");
      return [];
    });
    render(<VisualDecks apiFn={apiFn} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByTestId("voice-visual-error");
    fireEvent.click(screen.getByTestId("voice-visual-retry"));
    await screen.findByTestId("voice-visual-empty");
    expect(calls).toBeGreaterThan(1);
  });

  it("empty deck is a small card with a per-deck hint, not a blank slab", async () => {
    render(<VisualDecks apiFn={apiFor([])} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    const empty = await screen.findByTestId("voice-visual-empty");
    expect(empty.textContent).toContain("لا توجد منتجات بعد");
    expect(empty.textContent).toContain("أضف أول منتج");
    // Proportionate: capped width, no fixed tall slab height.
    expect(empty.className).toContain("w-[min(280px,72vw)]");
    expect(empty.className).not.toContain("h-44");
    expect(empty.className).not.toContain("h-52");
  });

  it("scene cue tints the ambient layer per deck and pulses per focus", async () => {
    const onSceneCue = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onSceneCue={onSceneCue} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    await waitFor(() =>
      expect(onSceneCue).toHaveBeenLastCalledWith(
        expect.objectContaining({ accent: DECK_ACCENTS.products }),
      ),
    );
    const firstNonce = onSceneCue.mock.calls.at(-1)[0].focusNonce;
    fireEvent.click(screen.getByTestId("voice-visual-left"));
    await waitFor(() =>
      expect(onSceneCue.mock.calls.at(-1)[0].focusNonce).toBeGreaterThan(firstNonce),
    );
    // Focused card carries the deck-colour glow.
    expect(focusedCard().style.boxShadow).toContain("rgba(79, 185, 170");
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await waitFor(() =>
      expect(onSceneCue).toHaveBeenLastCalledWith(
        expect.objectContaining({ accent: null }),
      ),
    );
  });


  it("the whole screen state dispatches upstream; closing clears it", async () => {
    const onVisualFocus = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} />);
    // Before any deck opens the assistant already hears «no cards» —
    // «ايه اللي قدامي؟» has an honest answer from the first second.
    await waitFor(() => expect(onVisualFocus).toHaveBeenCalledWith(null));

    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    // RTL: p2 (next) peeks on the physical left, p4 (previous) on the right.
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith({
        deck: "products",
        itemId: "p1",
        leftId: "p2",
        rightId: "p4",
        query: "",
        count: 4,
        position: 1,
        state: "ready",
      }),
    );

    // Focus change mid-conversation: the next answer sees the new card
    // and its new neighbours.
    fireEvent.click(screen.getByTestId("voice-visual-left"));
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith({
        deck: "products",
        itemId: "p2",
        leftId: "p3",
        rightId: "p1",
        query: "",
        count: 4,
        position: 2,
        state: "ready",
      }),
    );

    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await waitFor(() => expect(onVisualFocus).toHaveBeenLastCalledWith(null));
  });

  it("search state reaches the assistant: query, filtered count, no-match", async () => {
    const onVisualFocus = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");

    fireEvent.change(screen.getByTestId("voice-visual-search"), {
      target: { value: "جينز" },
    });
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith({
        deck: "products",
        itemId: "p3",
        leftId: null,
        rightId: null,
        query: "جينز",
        count: 1,
        position: 1,
        state: "ready",
      }),
    );
    expect(screen.getByTestId("voice-visual-search-count").textContent).toBe("1/4");

    fireEvent.change(screen.getByTestId("voice-visual-search"), {
      target: { value: "مش موجود خالص" },
    });
    // Deck still open, nothing focused — sent as itself, not as a clear.
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith({
        deck: "products",
        itemId: null,
        leftId: null,
        rightId: null,
        query: "مش موجود خالص",
        count: 0,
        position: null,
        state: "empty",
      }),
    );

    fireEvent.click(screen.getByTestId("voice-visual-search-clear"));
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith(
        expect.objectContaining({ itemId: "p1", query: "", count: 4 }),
      ),
    );
  });

  it("an empty deck is reported open-and-empty, never as closed", async () => {
    const onVisualFocus = vi.fn();
    render(<VisualDecks apiFn={apiFor([])} onVisualFocus={onVisualFocus} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByTestId("voice-visual-empty");
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith({
        deck: "products",
        itemId: null,
        leftId: null,
        rightId: null,
        query: "",
        count: 0,
        position: null,
        state: "empty",
      }),
    );
  });

  it("stock badge says comfortable, nearly gone, and gone in colour", async () => {
    const products = [
      { id: "p1", title: "فستان أحمر", images: [], variants: [{ id: "v1", price: "450.00", is_active: true }] },
      { id: "p2", title: "بلوزة بيضاء", images: [], variants: [{ id: "v2", price: "250.00", is_active: true }] },
      { id: "p3", title: "بنطلون جينز", images: [], variants: [{ id: "v3", price: "600.00", is_active: true }] },
    ];
    const balances = [
      { variant_id: "v1", on_hand: 18, reserved: 0 },
      { variant_id: "v2", on_hand: 4, reserved: 0 },
      { variant_id: "v3", on_hand: 0, reserved: 0 },
    ];
    const apiFn = vi.fn(async (path) =>
      path.startsWith("/products") ? products : balances,
    );
    render(<VisualDecks apiFn={apiFn} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    const badges = () => screen.getAllByTestId("voice-visual-stock");
    expect(badges().map((b) => b.dataset.stockState)).toEqual(
      expect.arrayContaining(["ok", "low", "out"]),
    );
    expect(focusedCard().querySelector('[data-testid="voice-visual-stock"]').textContent)
      .toContain("المتبقي 18");
    fireEvent.click(screen.getByTestId("voice-visual-left"));
    expect(focusedCard().querySelector('[data-testid="voice-visual-stock"]').textContent)
      .toContain("المتبقي 4 فقط");
    fireEvent.click(screen.getByTestId("voice-visual-left"));
    expect(focusedCard().querySelector('[data-testid="voice-visual-stock"]').textContent)
      .toContain("خلص من المخزون");
    expect(screen.getByTestId("voice-visual-position").textContent).toContain("3 / 3");
  });

  it("a server focus request opens the deck on that item, fetching if needed", async () => {
    const onVisualFocus = vi.fn();
    const { rerender } = render(
      <VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} visualFocusRequest={null} />,
    );
    rerender(
      <VisualDecks
        apiFn={apiFor()}
        onVisualFocus={onVisualFocus}
        visualFocusRequest={{ deck: "products", itemId: "p3", nonce: 1 }}
      />,
    );
    await screen.findByText("بنطلون جينز");
    await waitFor(() => expect(focusedCard().dataset.cardId).toBe("p3"));
    // The same focus is reported once — no echo loop.
    const p3Calls = onVisualFocus.mock.calls.filter(
      ([arg]) => arg?.deck === "products" && arg?.itemId === "p3",
    );
    expect(p3Calls).toHaveLength(1);
  });

  it("a focus request for a missing item opens the deck and ignores the item", async () => {
    render(
      <VisualDecks
        apiFn={apiFor()}
        visualFocusRequest={{ deck: "products", itemId: "nope", nonce: 1 }}
      />,
    );
    await screen.findByText("فستان أحمر");
    expect(focusedCard().dataset.cardId).toBe("p1");
  });

  it("Escape in search clears the search first, then closes the deck", async () => {
    render(<VisualDecks apiFn={apiFor()} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    const search = screen.getByTestId("voice-visual-search");
    fireEvent.change(search, { target: { value: "جينز" } });

    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.getByTestId("voice-visual-search").value).toBe("");
    expect(screen.getByTestId("voice-visual-deck")).toBeTruthy();

    fireEvent.keyDown(screen.getByTestId("voice-visual-search"), { key: "Escape" });
    expect(screen.queryByTestId("voice-visual-deck")).toBeNull();
  });

  it("hidden rail renders nothing and clears any sent focus", async () => {
    const onVisualFocus = vi.fn();
    const { rerender } = render(
      <VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} visible />,
    );
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    await waitFor(() => expect(onVisualFocus).toHaveBeenCalled());

    rerender(<VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} visible={false} />);
    expect(screen.queryByTestId("voice-visual-rail")).toBeNull();
    await waitFor(() => expect(onVisualFocus).toHaveBeenLastCalledWith(null));
  });

  it("a deck is fetched once and cached across reopen", async () => {
    const apiFn = apiFor();
    render(<VisualDecks apiFn={apiFn} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    expect(apiFn.mock.calls.filter(([path]) => path.startsWith("/products"))).toHaveLength(1);
  });

  it("customer photos deck: image cards, search by name, focus frame carries the deck", async () => {
    const onVisualFocus = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} />);
    fireEvent.click(screen.getByTestId("voice-visual-customer_photos"));
    await screen.findByText("منى");
    expect(focusedCard().dataset.cardId).toBe("ph1");
    expect(focusedCard().textContent).toContain("واتساب • 2026-12-07");
    expect(screen.getByTestId("voice-visual-card-body").textContent).toContain("الموديل ده عندكم؟");
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith(
        expect.objectContaining({ deck: "customer_photos", itemId: "ph1", count: 2 }),
      ),
    );
    fireEvent.change(screen.getByTestId("voice-visual-search"), { target: { value: "سارة" } });
    expect(focusedCard().dataset.cardId).toBe("ph2");
  });

  it("uploading my photo posts raw bytes and focuses it as deck=photo", async () => {
    const apiFn = apiFor();
    const onVisualFocus = vi.fn();
    render(<VisualDecks apiFn={apiFn} onVisualFocus={onVisualFocus} />);
    const input = screen.getByTestId("voice-visual-upload-input");
    expect(input.getAttribute("accept")).toBe("image/*");
    expect(input.getAttribute("capture")).toBe("environment");
    const file = new File(["fake-jpeg"], "model.jpg", { type: "image/jpeg" });
    fireEvent.change(input, { target: { files: [file] } });
    await screen.findByText("صورة من عندي", { selector: "article *" });
    expect(focusedCard().dataset.cardId).toBe("up1");
    expect(apiFn).toHaveBeenCalledWith("/voice/visual/photo", {
      method: "POST",
      body: file,
      rawBody: true,
      contentType: "image/jpeg",
    });
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith(
        expect.objectContaining({ deck: "photo", itemId: "up1", count: 1, state: "ready" }),
      ),
    );
    // Pressing the rail button again closes the photo instead of re-picking.
    fireEvent.click(screen.getByTestId("voice-visual-photo"));
    expect(screen.queryByTestId("voice-visual-deck")).toBeNull();
  });

  it("a failed upload is an honest alert and opens no fake card", async () => {
    const apiFn = vi.fn(async (path) => {
      if (path === "/voice/visual/photo") throw new Error("down");
      return [];
    });
    render(<VisualDecks apiFn={apiFn} />);
    const file = new File(["x"], "m.jpg", { type: "image/jpeg" });
    fireEvent.change(screen.getByTestId("voice-visual-upload-input"), {
      target: { files: [file] },
    });
    const alert = await screen.findByTestId("voice-visual-upload-error");
    expect(alert.textContent).toContain("تعذّر رفع الصورة");
    expect(screen.queryByTestId("voice-visual-deck")).toBeNull();
  });

  it("a non-image file never leaves the browser", async () => {
    const apiFn = apiFor();
    render(<VisualDecks apiFn={apiFn} />);
    const file = new File(["x"], "notes.txt", { type: "text/plain" });
    fireEvent.change(screen.getByTestId("voice-visual-upload-input"), {
      target: { files: [file] },
    });
    await screen.findByTestId("voice-visual-upload-error");
    expect(apiFn).not.toHaveBeenCalledWith("/voice/visual/photo", expect.anything());
  });

  it("product card shows colour dots and size chips, capped with overflow", async () => {
    const colors = ["أحمر", "كحلي", "أبيض", "أسود", "بيج", "وردي", "بني", "رمادي"];
    const sizes = ["S", "M", "L", "XL", "XXL", "3XL"];
    const products = [
      {
        id: "p1",
        title: "قميص",
        images: [{ url: "https://img.example/shirt.jpg" }],
        variants: colors.flatMap((color, i) =>
          sizes.map((size, j) => ({
            id: `v${i}-${j}`,
            price: "100.00",
            is_active: true,
            option_values: { color, size },
          })),
        ),
      },
    ];
    render(<VisualDecks apiFn={apiFor(products)} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("قميص");
    const dots = screen.getByTestId("voice-visual-colors");
    expect(dots.children).toHaveLength(7); // 6 dots + "+2"
    expect(dots.textContent).toContain("+2");
    expect(dots.querySelector('[title="أحمر"]')).toBeTruthy();
    const chips = screen.getByTestId("voice-visual-sizes");
    expect(chips.children).toHaveLength(6); // 5 chips + "+1"
    expect(chips.textContent).toContain("XXL");
    expect(chips.textContent).toContain("+1");
  });

  it("a server focus request for a numbers deck expands «أرقام»", async () => {
    render(
      <VisualDecks
        apiFn={apiFor()}
        visualFocusRequest={{ deck: "suppliers", itemId: null, nonce: 1 }}
      />,
    );
    await screen.findByTestId("voice-visual-deck");
    expect(screen.getByTestId("voice-visual-suppliers")).toBeTruthy();
    expect(screen.getByTestId("voice-visual-deck").dataset.deck).toBe("suppliers");
  });

  it("cards are tall and narrow; the product photo shows whole, never cropped", async () => {
    const withPhotos = PRODUCTS.map((product, i) => ({
      ...product,
      images: [{ url: `https://example.test/p${i + 1}.webp` }],
    }));
    render(<VisualDecks apiFn={apiFor(withPhotos)} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");

    // Portrait, not the old wide slab: 240 wide, up to 380 tall on desktop.
    const focused = focusedCard();
    expect(focused.className).toContain("sm:w-60");
    expect(focused.className).toContain("sm:h-[min(380px,38dvh)]");
    expect(focused.className).not.toContain("sm:w-80");
    const peek = screen
      .getAllByTestId("voice-visual-card")
      .find((el) => !el.dataset.focused);
    expect(peek.className).toContain("sm:w-[168px]");
    expect(peek.className).toContain("sm:h-[min(316px,34dvh)]");

    // Every photo is contained whole on its stage — no cover crop anywhere.
    const images = screen.getAllByTestId("voice-visual-card-image");
    expect(screen.getByTestId("voice-visual-position").textContent).toContain("1 / 4");
    expect(images).toHaveLength(3);
    for (const img of images) {
      expect(img.className).toContain("object-contain");
      expect(img.className).not.toContain("object-cover");
    }
  });

  it("1- and 2-card decks keep the focused card centred with side-width spacers", async () => {
    // Two products: one peek + one spacer holding the missing peek's place.
    render(<VisualDecks apiFn={apiFor(PRODUCTS.slice(0, 2))} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    expect(screen.getAllByTestId("voice-visual-card")).toHaveLength(2);
    const spacers = screen.getAllByTestId("voice-visual-spacer");
    expect(spacers).toHaveLength(1);
    expect(spacers[0].className).toContain("sm:w-[168px]");
    cleanup();

    // One product: spacers both sides, focused card alone in the centre.
    render(<VisualDecks apiFn={apiFor(PRODUCTS.slice(0, 1))} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    expect(screen.getAllByTestId("voice-visual-card")).toHaveLength(1);
    expect(screen.getAllByTestId("voice-visual-spacer")).toHaveLength(2);
    cleanup();

    // Three or more: no spacers, the peeks themselves hold the places.
    render(<VisualDecks apiFn={apiFor()} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    expect(screen.queryAllByTestId("voice-visual-spacer")).toHaveLength(0);
  });

  it("dragging the row settles on the neighbouring card; a short pull snaps back", async () => {
    const onVisualFocus = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onVisualFocus={onVisualFocus} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    const row = screen.getByTestId("voice-visual-row");
    const drag = (from, to) => {
      fireEvent.pointerDown(row, { pointerId: 1, pointerType: "mouse", button: 0, clientX: from });
      fireEvent.pointerMove(row, { pointerId: 1, clientX: to });
      fireEvent.pointerUp(row, { pointerId: 1, clientX: to });
    };
    // Short pull: springs back, focus and assistant context untouched.
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith(expect.objectContaining({ itemId: "p1" })),
    );
    const callsBefore = onVisualFocus.mock.calls.length;
    drag(400, 430);
    expect(focusedCard().dataset.cardId).toBe("p1");
    expect(onVisualFocus.mock.calls.length).toBe(callsBefore);
    // Pull right past the threshold: content follows the finger, the left
    // peek (next in RTL) settles into centre, one context frame for it.
    drag(400, 540);
    expect(focusedCard().dataset.cardId).toBe("p2");
    await waitFor(() =>
      expect(onVisualFocus).toHaveBeenLastCalledWith(
        expect.objectContaining({ itemId: "p2", position: 2 }),
      ),
    );
    // Pull left: back to p1.
    drag(540, 400);
    expect(focusedCard().dataset.cardId).toBe("p1");
  });
});
