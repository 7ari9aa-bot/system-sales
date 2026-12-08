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

function apiFor(products = PRODUCTS) {
  return vi.fn(async (path) => {
    if (path.startsWith("/products")) return products;
    if (path.startsWith("/inventory/balances")) return [];
    if (path.startsWith("/suppliers")) return [];
    return [];
  });
}

const focusedCard = () =>
  screen.getAllByTestId("voice-visual-card").find((el) => el.dataset.focused === "true");

describe("VisualDecks", () => {
  it("rail shows the four decks; pressing one opens three cards, pressing again closes", async () => {
    const onOpenChange = vi.fn();
    render(<VisualDecks apiFn={apiFor()} onOpenChange={onOpenChange} />);
    for (const deck of ["products", "reports", "expenses", "suppliers"]) {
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
    fireEvent.click(screen.getByTestId("voice-visual-suppliers"));
    await screen.findByTestId("voice-visual-error");
  });

  it("empty deck is a small card with a per-deck hint, not a blank slab", async () => {
    render(<VisualDecks apiFn={apiFor([])} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    const empty = await screen.findByTestId("voice-visual-empty");
    expect(empty.textContent).toContain("لسه مفيش منتجات");
    expect(empty.textContent).toContain("ضيف أول منتج");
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

  it("deck shows the ask-the-assistant hint microcopy", async () => {
    render(<VisualDecks apiFn={apiFor()} />);
    fireEvent.click(screen.getByTestId("voice-visual-products"));
    await screen.findByText("فستان أحمر");
    expect(screen.getByTestId("voice-visual-hint").textContent).toContain("اسأل المساعد");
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
      .toContain("فاضل 18");
    fireEvent.click(screen.getByTestId("voice-visual-left"));
    expect(focusedCard().querySelector('[data-testid="voice-visual-stock"]').textContent)
      .toContain("فاضل 4 بس");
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
});
