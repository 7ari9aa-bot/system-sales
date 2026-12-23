// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import useDrawerFocus from "./useDrawerFocus";

afterEach(cleanup);

function Harness({ onClose }) {
  const [open, setOpen] = React.useState(false);
  const drawerRef = useDrawerFocus({
    open,
    onClose: () => {
      setOpen(false);
      onClose?.();
    },
  });
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        open drawer
      </button>
      <button type="button">outside</button>
      {open ? (
        <div ref={drawerRef} role="dialog" aria-modal="true" aria-label="Threads">
          <button type="button" onClick={() => setOpen(false)}>
            close
          </button>
          <input aria-label="search" />
          <button type="button">last</button>
        </div>
      ) : null}
    </div>
  );
}

describe("useDrawerFocus", () => {
  it("moves focus in, traps Tab both ways, Escape closes and focus returns to the opener", () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    const opener = screen.getByRole("button", { name: "open drawer" });
    opener.focus();
    fireEvent.click(opener);

    const close = screen.getByRole("button", { name: "close" });
    const last = screen.getByRole("button", { name: "last" });
    expect(document.activeElement).toBe(close);

    last.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(close);

    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(last);

    // Focus somehow outside the modal drawer: Tab pulls it back in
    // instead of walking the page behind the backdrop.
    screen.getByRole("button", { name: "outside" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(close);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("closing via the close button also returns focus to the opener", () => {
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "open drawer" });
    opener.focus();
    fireEvent.click(opener);
    fireEvent.click(screen.getByRole("button", { name: "close" }));
    expect(document.activeElement).toBe(opener);
  });
});
