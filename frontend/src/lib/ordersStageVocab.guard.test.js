import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ORDER_STAGES, STAGE_IDS } from "./ordersAction";

// Stage vocabulary parity: the backend owns which orders sit in which
// stage (ORDER_STAGES in modules/orders/service.py); the frontend only
// names them. Nothing compared the two lists, so renaming a stage on one
// side would silently empty a queue on the other.
describe("order stage vocabulary", () => {
  it("frontend stage ids match the backend ORDER_STAGES tuple, in order", () => {
    const backend = readFileSync(
      path.join(process.cwd(), "..", "backend/app/modules/orders/service.py"),
      "utf8",
    );
    const match = backend.match(/^ORDER_STAGES = \(([^)]*)\)/m);
    expect(match, "backend ORDER_STAGES tuple not found").toBeTruthy();
    const backendIds = [...match[1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(STAGE_IDS).toEqual(backendIds);
  });

  it("every stage carries one label and one hint per language", () => {
    for (const stage of ORDER_STAGES) {
      for (const field of ["labelAr", "labelEn", "hintAr", "hintEn"]) {
        expect(stage[field], `${stage.id}.${field}`).toBeTruthy();
      }
    }
    // The page must not grow a second hint list with different wording.
    const page = readFileSync(path.join(process.cwd(), "src/pages/Orders.jsx"), "utf8");
    expect(page).not.toContain("STAGE_HINTS");
  });
});
