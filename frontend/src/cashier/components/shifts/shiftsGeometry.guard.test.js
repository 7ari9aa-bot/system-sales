import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

// FRONTEND-DEFECTS #6: giant zero cards, empty movements table full width,
// page scroll. These guards pin the geometry that fixed them.
describe("shifts page geometry", () => {
  const page = read("../../routes/_authed/shifts.jsx");
  const vault = read("./VaultPanel.jsx");

  it("summary cards are task-sized warm cards, not the giant stat strip", () => {
    expect(page).not.toContain("LedgerStats");
    expect(page).toContain('data-testid="shifts-summary"');
    expect(page).toContain("bg-[hsl(var(--surface))]");
  });

  it("table and vault sit side by side and fill the viewport height", () => {
    expect(page).toContain("xl:grid-cols-[minmax(0,1fr)_370px]");
    expect(page).toContain("min-h-0 flex-1");
    expect(page).not.toContain('className="mt-4"');
  });

  it("vault scrolls internally with a thin scrollbar; empty is one line", () => {
    expect(vault).toContain("overflow-y-auto");
    expect(vault).toContain("[&::-webkit-scrollbar]:w-1.5");
    expect(vault).not.toContain("TableFillerRows");
    expect(vault).toContain('data-testid="vault-balance"');
  });
});
