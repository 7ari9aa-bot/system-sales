// @vitest-environment jsdom
/**
 * Per-language dictionary loading (site-speed round): the provider serves
 * real strings for both languages (test setup preloads both, production
 * preloads only the active one), and switching language keeps working.
 */
import React from "react";
import { cleanup, render, screen, act } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { I18nProvider, loadedLanguages, useI18n } from "./index.jsx";
import ar from "./ar.js";
import en from "./en.js";

afterEach(() => cleanup());

function Probe() {
  const { lang, setLang, t } = useI18n();
  return (
    <div>
      <span data-testid="lang">{lang}</span>
      <span data-testid="text">{t("nav.home")}</span>
      <button onClick={() => setLang(lang === "ar" ? "en" : "ar")}>switch</button>
    </div>
  );
}

describe("lazy dictionaries", () => {
  it("both dictionaries are loadable and in parity", () => {
    expect(loadedLanguages()).toEqual(["ar", "en"]);
    expect(Object.keys(ar).sort()).toEqual(Object.keys(en).sort());
  });

  it("forceLang ar renders Arabic synchronously", () => {
    render(
      <I18nProvider forceLang="ar">
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("text").textContent).toBe(ar["nav.home"]);
  });

  it("switching language swaps the strings", async () => {
    window.localStorage.setItem("salesos.lang", "en");
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("text").textContent).toBe(en["nav.home"]);
    await act(async () => {
      screen.getByText("switch").click();
    });
    expect(screen.getByTestId("lang").textContent).toBe("ar");
    expect(screen.getByTestId("text").textContent).toBe(ar["nav.home"]);
  });
});
