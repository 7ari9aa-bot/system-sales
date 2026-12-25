// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import WebchatSettings, { widgetPayload } from "./WebchatSettings";

afterEach(() => cleanup());

describe("widgetPayload", () => {
  test("domains split lines/commas and delay is numeric", () => {
    const payload = widgetPayload({
      color: "#0f766e",
      proactive_delay_seconds: "30",
      allowed_domains_text: "shop.example.com\n*.example.com, other.example.com",
    });
    expect(payload.proactive_delay_seconds).toBe(30);
    expect(payload.allowed_domains).toEqual([
      "shop.example.com", "*.example.com", "other.example.com",
    ]);
  });
});

describe("WebchatSettings form", () => {
  test("loads real settings and saves through PUT /webchat/settings", async () => {
    const calls = [];
    const apiFn = vi.fn(async (path, options) => {
      calls.push([path, options]);
      if (!options) {
        return {
          connected: true,
          public_key: "pk1",
          widget: {
            color: "#112233", welcome_text: "أهلًا", position: "end",
            prechat_enabled: true, prechat_required: false,
            proactive_enabled: false, proactive_text: "", proactive_delay_seconds: 20,
            allowed_domains: ["shop.example.com"], csat_enabled: true,
          },
        };
      }
      return { connected: true, public_key: "pk1", widget: options.body.widget };
    });
    render(<WebchatSettings isAr apiFn={apiFn} />);
    const welcome = await screen.findByTestId("wc-welcome");
    expect(welcome.value).toBe("أهلًا");
    expect(screen.getByTestId("wc-domains").value).toBe("shop.example.com");
    fireEvent.change(welcome, { target: { value: "أهلًا بيك في محلنا" } });
    fireEvent.click(screen.getByTestId("wc-save"));
    await waitFor(() => expect(calls.length).toBe(2));
    expect(calls[1][0]).toBe("/webchat/settings");
    expect(calls[1][1].method).toBe("PUT");
    expect(calls[1][1].body.widget.welcome_text).toBe("أهلًا بيك في محلنا");
    expect(calls[1][1].body.widget.allowed_domains).toEqual(["shop.example.com"]);
    expect(await screen.findByText("اتحفظت إعدادات الويدجت")).toBeTruthy();
  });
});
