// @vitest-environment jsdom
/**
 * WhatsApp templates manager: drafts are saved without sending anything,
 * submitting to Meta is a separate confirmed step, and without WhatsApp
 * connected the Meta-spending actions are disabled rather than failing.
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import WhatsAppTemplatesManager, {
  friendlyTemplateError,
  templateActions,
} from "./WhatsAppTemplatesManager";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));

const DRAFT = {
  id: "tpl-1",
  name: "order_update",
  status: "draft",
  language: "ar",
  category: "UTILITY",
  body_text: "طلبك {{1}} وصل",
  components: [{ type: "BODY", text: "طلبك {{1}} وصل", example: { body_text: [["1042"]] } }],
  meta_managed: true,
};
const APPROVED = { ...DRAFT, id: "tpl-2", name: "welcome_back", status: "approved" };
const ARCHIVED = { ...DRAFT, id: "tpl-3", name: "old_one", status: "archived" };

function renderManager(connected) {
  return render(
    <I18nProvider forceLang="ar">
      <WhatsAppTemplatesManager whatsappConnected={connected} />
    </I18nProvider>,
  );
}

beforeEach(() => {
  apiMock.mockReset();
  apiMock.mockImplementation((path, opts) => {
    if (path === "/message-templates?provider=whatsapp") {
      return Promise.resolve({ items: [DRAFT, APPROVED, ARCHIVED] });
    }
    if (path === "/message-templates" && opts?.method === "POST") {
      return Promise.resolve({ ...DRAFT, id: "tpl-new", name: opts.body.name });
    }
    if (path.endsWith("/submit")) return Promise.resolve({ ...DRAFT, status: "submitted" });
    return Promise.resolve({});
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("templateActions", () => {
  test("by status, with Meta-spending actions gated on the connection", () => {
    const ids = (tpl, connected) => templateActions(tpl, connected).map((a) => a.id);
    expect(ids(DRAFT, true)).toEqual(["edit", "submit", "archive"]);
    expect(ids({ ...DRAFT, status: "rejected" }, true)).toEqual(["edit", "submit", "archive"]);
    expect(ids({ ...DRAFT, status: "submitted" }, true)).toEqual(["archive"]);
    expect(ids(APPROVED, true)).toEqual(["pause", "archive"]);
    expect(ids({ ...DRAFT, status: "paused" }, true)).toEqual(["archive"]);
    expect(ids(ARCHIVED, true)).toEqual([]);

    const offline = templateActions(DRAFT, false);
    expect(offline.find((a) => a.id === "submit").disabled).toBe(true);
    // Archiving a draft is local; archiving a Meta template deletes it there.
    expect(offline.find((a) => a.id === "archive").disabled).toBe(false);
    expect(templateActions(APPROVED, false).find((a) => a.id === "archive").disabled).toBe(true);
  });

  test("a duplicate name reads as a sentence, not backend English", () => {
    const t = (key) => key;
    expect(
      friendlyTemplateError(new Error("a template with this name and language already exists"), t, true),
    ).toBe("rd.channels.whatsapp.templates.duplicate");
  });
});

describe("WhatsAppTemplatesManager", () => {
  test("lists templates; submit is disabled while WhatsApp is not connected", async () => {
    renderManager(false);
    expect(await screen.findByTestId("rd-wa-template-tpl-1")).toBeTruthy();
    expect(screen.getByTestId("rd-wa-template-submit-tpl-1").disabled).toBe(true);
    expect(screen.getByTestId("rd-wa-template-edit-tpl-1").disabled).toBe(false);
    expect(screen.getByTestId("rd-wa-template-pause-tpl-2")).toBeTruthy();
    expect(screen.queryByTestId("rd-wa-template-archive-tpl-3")).toBeNull();
    expect(screen.getByTestId("rd-wa-template-sync").disabled).toBe(true);
  });

  test("saving a new template creates a draft and submits nothing", async () => {
    renderManager(true);
    await screen.findByTestId("rd-wa-template-tpl-1");
    fireEvent.click(screen.getByTestId("rd-wa-template-new"));
    fireEvent.change(screen.getByTestId("wa-tpl-name"), { target: { value: "shipping_note" } });
    fireEvent.change(screen.getByTestId("wa-tpl-body"), {
      target: { value: "طلبك خرج للتوصيل" },
    });
    fireEvent.click(screen.getByTestId("wa-tpl-save"));

    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/message-templates",
        expect.objectContaining({
          method: "POST",
          body: expect.objectContaining({
            name: "shipping_note",
            category: "UTILITY",
            provider: "whatsapp",
            body_text: "طلبك خرج للتوصيل",
          }),
        }),
      ),
    );
    expect(apiMock.mock.calls.some(([path]) => String(path).endsWith("/submit"))).toBe(false);
    expect(await screen.findByText(/تم حفظ المسودة/)).toBeTruthy();
  });

  test("an invalid draft is refused under its field, before any request", async () => {
    renderManager(true);
    await screen.findByTestId("rd-wa-template-tpl-1");
    fireEvent.click(screen.getByTestId("rd-wa-template-new"));
    fireEvent.change(screen.getByTestId("wa-tpl-name"), { target: { value: "Bad Name" } });
    fireEvent.change(screen.getByTestId("wa-tpl-body"), { target: { value: "مرحبا" } });
    fireEvent.click(screen.getByTestId("wa-tpl-save"));
    expect(await screen.findByText(/حروف إنجليزية صغيرة/)).toBeTruthy();
    expect(
      apiMock.mock.calls.some(
        ([path, opts]) => path === "/message-templates" && opts?.method === "POST",
      ),
    ).toBe(false);
  });

  test("submitting to Meta needs the confirmation, then posts once", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderManager(true);
    await screen.findByTestId("rd-wa-template-tpl-1");
    fireEvent.click(screen.getByTestId("rd-wa-template-submit-tpl-1"));
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining("order_update"));
    expect(apiMock.mock.calls.some(([path]) => String(path).endsWith("/submit"))).toBe(false);

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByTestId("rd-wa-template-submit-tpl-1"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/message-templates/tpl-1/submit", { method: "POST" }),
    );
    expect(await screen.findByText(/تم إرسال القالب إلى Meta/)).toBeTruthy();
  });

  test("editing a draft loads its stored parts and saves with PUT", async () => {
    apiMock.mockImplementation((path, opts) => {
      if (path === "/message-templates?provider=whatsapp") {
        return Promise.resolve({ items: [DRAFT] });
      }
      if (path === "/message-templates/tpl-1" && opts?.method === "PUT") {
        return Promise.resolve({ ...DRAFT, body_text: opts.body.body_text });
      }
      return Promise.resolve({});
    });
    renderManager(true);
    await screen.findByTestId("rd-wa-template-tpl-1");
    fireEvent.click(screen.getByTestId("rd-wa-template-edit-tpl-1"));
    expect(screen.getByTestId("wa-tpl-name").value).toBe("order_update");
    expect(screen.getByTestId("wa-tpl-body").value).toBe("طلبك {{1}} وصل");
    fireEvent.change(screen.getByTestId("wa-tpl-body"), {
      target: { value: "طلبك {{1}} في الطريق" },
    });
    fireEvent.click(screen.getByTestId("wa-tpl-save"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/message-templates/tpl-1",
        expect.objectContaining({
          method: "PUT",
          body: expect.objectContaining({
            body_text: "طلبك {{1}} في الطريق",
            body_examples: ["1042"],
          }),
        }),
      ),
    );
  });
});
