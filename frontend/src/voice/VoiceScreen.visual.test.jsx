// @vitest-environment jsdom
/** Visual assistant inside the full-screen call: rail only while live,
 *  orb compacts when a deck opens, Escape closes the deck before it
 *  minimises, and voice controls stay reachable throughout. */
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./agent/VoiceStage", () => ({
  default: ({ compact }) => (
    <div data-testid="voice-stage" data-compact={compact ? "true" : "false"} />
  ),
}));

vi.mock("../lib/api", () => ({
  api: vi.fn(async (path) => {
    if (path.startsWith("/products")) {
      return [
        { id: "p1", title: "فستان", images: [], variants: [{ id: "v1", price: "450.00", is_active: true }] },
        { id: "p2", title: "بلوزة", images: [], variants: [{ id: "v2", price: "250.00", is_active: true }] },
        { id: "p3", title: "بنطلون", images: [], variants: [{ id: "v3", price: "600.00", is_active: true }] },
      ];
    }
    return [];
  }),
  apiUrl: (path) => path,
}));

import VoiceScreen from "./VoiceScreen";

afterEach(cleanup);

describe("VoiceScreen visual assistant", () => {
  it("shows the rail only while live, never on a failed call", async () => {
    const { rerender } = render(<VoiceScreen open state="live" />);
    expect(await screen.findByTestId("voice-visual-rail", {}, { timeout: 8000 })).toBeTruthy();
    rerender(<VoiceScreen open state="failed" />);
    expect(screen.queryByTestId("voice-visual-rail")).toBeNull();
    rerender(<VoiceScreen open state="opening" />);
    expect(screen.queryByTestId("voice-visual-rail")).toBeNull();
  });

  it("opening a deck compacts the orb; voice controls keep working", async () => {
    const onEndCall = vi.fn();
    const onInterrupt = vi.fn();
    render(<VoiceScreen open state="live" onEndCall={onEndCall} onInterrupt={onInterrupt} />);
    expect(screen.getByTestId("voice-stage").dataset.compact).toBe("false");

    fireEvent.click(await screen.findByTestId("voice-visual-products", {}, { timeout: 8000 }));
    await screen.findByText("فستان", {}, { timeout: 8000 });
    expect(screen.getByTestId("voice-stage").dataset.compact).toBe("true");
    expect(screen.getAllByTestId("voice-visual-card")).toHaveLength(3);

    fireEvent.click(screen.getByTestId("voice-screen-interrupt"));
    expect(onInterrupt).toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("voice-screen-close"));
    expect(onEndCall).toHaveBeenCalled();
  });

  it("Escape closes the deck first; only the next Escape minimises", async () => {
    const onClose = vi.fn();
    render(<VoiceScreen open state="live" onClose={onClose} />);
    fireEvent.click(await screen.findByTestId("voice-visual-products", {}, { timeout: 8000 }));
    await screen.findByText("فستان", {}, { timeout: 8000 });

    fireEvent.keyDown(screen.getByTestId("voice-visual-search"), { key: "Escape" });
    expect(screen.queryByTestId("voice-visual-deck")).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByTestId("voice-stage").dataset.compact).toBe("false");

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("transcript shrinks to one line while a tall-card deck is open", async () => {
    const transcript = [1, 2, 3, 4].map((n) => ({ role: "assistant", text: `سطر ${n}` }));
    render(<VoiceScreen open state="live" transcript={transcript} />);
    expect(screen.getByTestId("voice-screen-transcript").children).toHaveLength(4);

    fireEvent.click(await screen.findByTestId("voice-visual-products", {}, { timeout: 8000 }));
    await screen.findByText("فستان", {}, { timeout: 8000 });
    expect(screen.getByTestId("voice-screen-transcript").children).toHaveLength(1);
  });
});
