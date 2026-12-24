// @vitest-environment jsdom
/**
 * Close / reopen a conversation from the inbox: closing asks first (it
 * stops staff replies), reopening does not, and the label follows the
 * server status the row carries.
 */
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { CloseConversationButton } from "./ChannelChat";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("CloseConversationButton", () => {
  test("closing needs the confirmation, then toggles once", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const onToggle = vi.fn();
    const conversation = { id: "c1", backendStatus: "open" };
    render(<CloseConversationButton conversation={conversation} lang="ar" onToggle={onToggle} />);
    const button = screen.getByTestId("conversation-close-toggle");
    expect(button.textContent).toContain("إغلاق المحادثة");
    expect(button.dataset.action).toBe("close");

    fireEvent.click(button);
    expect(confirm).toHaveBeenCalled();
    expect(onToggle).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(button);
    expect(onToggle).toHaveBeenCalledTimes(1);
    expect(onToggle).toHaveBeenCalledWith(conversation);
  });

  test("a closed conversation offers reopen, with no confirmation", () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const onToggle = vi.fn();
    render(
      <CloseConversationButton
        conversation={{ id: "c1", backendStatus: "closed" }}
        lang="en"
        onToggle={onToggle}
      />,
    );
    const button = screen.getByTestId("conversation-close-toggle");
    expect(button.textContent).toContain("Reopen conversation");
    expect(button.dataset.action).toBe("reopen");
    fireEvent.click(button);
    expect(confirm).not.toHaveBeenCalled();
    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  test("busy disables the button", () => {
    render(
      <CloseConversationButton
        conversation={{ id: "c1", backendStatus: "open" }}
        lang="ar"
        busy
        onToggle={vi.fn()}
      />,
    );
    expect(screen.getByTestId("conversation-close-toggle").disabled).toBe(true);
  });
});
