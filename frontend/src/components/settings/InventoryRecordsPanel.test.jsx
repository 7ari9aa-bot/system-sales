// @vitest-environment jsdom
/**
 * Page-sweep C (2026-12-07): /settings/customers/reply-templates showed raw
 * i18n keys — settings.customers.templates.desc, .empty and .whereToEdit —
 * because only .title existed in the dictionaries. The list panel reads all
 * five keys (desc, empty, loading, loadError, whereToEdit); every one of them
 * must resolve to real copy in both languages, never the key itself.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";

const apiMock = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", () => ({
  api: (...args) => apiMock(...args),
}));

import InventoryRecordsPanel from "./InventoryRecordsPanel";

afterEach(() => {
  cleanup();
  apiMock.mockReset();
});

const PANEL_PROPS = {
  endpoint: "/message-templates",
  titleKey: "settings.customers.templates.title",
  descKey: "settings.customers.templates.desc",
  emptyKey: "settings.customers.templates.empty",
  loadingKey: "settings.customers.templates.loading",
  loadErrorKey: "settings.customers.templates.loadError",
  footerKey: "settings.customers.templates.whereToEdit",
  columns: [
    { key: "name" },
    { key: "language", kind: "num" },
    { key: "status", kind: "badge" },
  ],
};

const renderPanel = (lang) =>
  render(
    <I18nProvider forceLang={lang}>
      <InventoryRecordsPanel {...PANEL_PROPS} />
    </I18nProvider>,
  );

describe("InventoryRecordsPanel reply-templates copy", () => {
  test("while loading it shows the translated loading line, not the raw key", () => {
    apiMock.mockReturnValue(new Promise(() => {}));
    renderPanel("en");
    expect(screen.getByText("Loading the templates…")).toBeTruthy();
    expect(document.body.textContent).not.toContain("settings.customers.templates.loading");
  });

  test("with no templates it shows translated desc, empty state and footer — never a raw key", async () => {
    apiMock.mockResolvedValue([]);
    renderPanel("en");
    await waitFor(() => expect(screen.getByText("No reply templates yet.")).toBeTruthy());
    expect(screen.getByText("Reply templates")).toBeTruthy();
    expect(
      screen.getByText("The WhatsApp message templates and each one's approval state."),
    ).toBeTruthy();
    expect(
      screen.getByText(
        "A template is created and submitted for review in the builder above; this list shows what exists and its state.",
      ),
    ).toBeTruthy();
    expect(document.body.textContent).not.toContain("settings.customers.templates.");
  });

  test("the same page reads in Arabic, with no English copy and no raw key", async () => {
    apiMock.mockResolvedValue([]);
    renderPanel("ar");
    await waitFor(() => expect(screen.getByText("لا توجد قوالب رد بعد.")).toBeTruthy());
    expect(screen.getByText("قوالب الرد")).toBeTruthy();
    expect(screen.getByText("قوالب رسائل واتساب وحالة اعتماد كل قالب.")).toBeTruthy();
    expect(
      screen.getByText(
        "يُنشأ القالب ويُرسل للمراجعة من الباني أعلاه، وهذه القائمة تعرض ما اعتُمد منها وحالته.",
      ),
    ).toBeTruthy();
    expect(document.body.textContent).not.toContain("settings.customers.templates.");
    expect(document.body.textContent).not.toContain("No reply templates yet.");
  });

  test("a failed load falls back to the translated load-error line, not the raw key", async () => {
    apiMock.mockRejectedValue(new Error());
    renderPanel("en");
    await waitFor(() => expect(screen.getByText("Could not load the templates.")).toBeTruthy());
    expect(document.body.textContent).not.toContain("settings.customers.templates.loadError");
  });
});
