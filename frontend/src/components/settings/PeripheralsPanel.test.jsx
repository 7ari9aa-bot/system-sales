/** Section 08's Peripherals page.
 *
 * The page decides one thing the till then acts on: where a receipt's paper comes from. So what
 * is worth pinning is that answer — a default active printer wins, a switched-off default does
 * not count, a drawer alone is still a device, and nothing configured reads as the browser
 * dialog rather than as a blank. The vocabularies are pinned too, because the picker must never
 * offer a kind or connection the service would refuse.
 */
import { describe, expect, test } from "vitest";
import { CONNECTIONS, KINDS, printSource } from "./PeripheralsPanel";

const t = (key, vars) =>
  vars ? `${key}|${Object.values(vars).join("|")}` : key;

describe("printSource", () => {
  test("a default active printer is the source, with its address", () => {
    const out = printSource(
      [
        {
          id: "p1",
          kind: "receipt_printer",
          name: "Counter 1",
          connection: "network",
          address: "10.0.0.5:9100",
          is_default: true,
          is_active: true,
        },
      ],
      t
    );
    expect(out).toBe("settings.pos.peripherals.sourceDevice|Counter 1|10.0.0.5:9100");
  });

  test("a switched-off default printer is not the source", () => {
    const out = printSource(
      [
        {
          id: "p1",
          kind: "receipt_printer",
          name: "Counter 1",
          address: "10.0.0.5:9100",
          is_default: true,
          is_active: false,
        },
      ],
      t
    );
    expect(out).toBe("settings.pos.peripherals.sourceBrowser");
  });

  test("a printer that is active but not the default is not the source", () => {
    const out = printSource(
      [{ id: "p1", kind: "receipt_printer", name: "Spare", is_default: false, is_active: true }],
      t
    );
    expect(out).toBe("settings.pos.peripherals.sourceBrowser");
  });

  test("a drawer alone still prints through the browser and says which drawer opens", () => {
    const out = printSource(
      [
        {
          id: "d1",
          kind: "cash_drawer",
          name: "Drawer",
          address: "/dev/ttyS0",
          is_default: true,
          is_active: true,
        },
      ],
      t
    );
    expect(out).toBe("settings.pos.peripherals.sourceDrawer|Drawer");
  });

  test("no hardware at all is the browser dialog, stated not implied", () => {
    expect(printSource([], t)).toBe("settings.pos.peripherals.sourceBrowser");
  });

  test("a printer with no address still names the device", () => {
    const out = printSource(
      [
        {
          id: "p1",
          kind: "receipt_printer",
          name: "Browser",
          connection: "browser",
          address: null,
          is_default: true,
          is_active: true,
        },
      ],
      t
    );
    expect(out).toBe("settings.pos.peripherals.sourceDevice|Browser|");
  });
});

describe("the vocabularies the picker offers", () => {
  test("every kind the service accepts is offered, and no other", () => {
    expect(KINDS).toEqual([
      "receipt_printer",
      "cash_drawer",
      "barcode_scanner",
      "customer_display",
      "scale",
      "card_terminal",
    ]);
  });

  test("browser is the connection that stores no address, and it is offered", () => {
    expect(CONNECTIONS).toContain("browser");
    expect(CONNECTIONS).toEqual(["browser", "network", "usb", "serial", "bluetooth"]);
  });
});
