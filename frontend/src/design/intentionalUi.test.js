import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

/**
 * Intentional shadcn/Radix primitives (frontend/AGENTS.md): many
 * `src/components/ui/` files are unused on purpose — a ready kit for the
 * frontend mission, not dead code to tidy away. This list makes that
 * explicit (phase 2, 2026-12-23) so a knip run can tell them apart from
 * real orphans:
 *
 * - When a primitive gets adopted by a page, delete its line here; the
 *   guard fails while it is listed but imported, forcing the update.
 * - A NEW unused ui file is not on this list and must be justified by
 *   adding it here with its backing dependency, or deleted.
 * - The backing packages stay in package.json: kept primitives without
 *   their deps would break on first adoption. They cost zero bundle
 *   bytes while unreachable.
 */
export const INTENTIONAL_UI = {
  "accordion.jsx": ["@radix-ui/react-accordion"],
  "alert-dialog.jsx": ["@radix-ui/react-alert-dialog"],
  "alert.jsx": [],
  "aspect-ratio.jsx": ["@radix-ui/react-aspect-ratio"],
  "avatar.jsx": ["@radix-ui/react-avatar"],
  "badge.jsx": [],
  "breadcrumb.jsx": [],
  "calendar.jsx": ["react-day-picker"],
  "card.jsx": [],
  "carousel.jsx": ["embla-carousel-react"],
  "chart.jsx": ["recharts"],
  "collapsible.jsx": ["@radix-ui/react-collapsible"],
  "context-menu.jsx": ["@radix-ui/react-context-menu"],
  "drawer.jsx": ["vaul"],
  "form.jsx": ["react-hook-form"],
  "hover-card.jsx": ["@radix-ui/react-hover-card"],
  "image-helpers.js": [],
  "image.jsx": [],
  "input-otp.jsx": ["input-otp"],
  "menubar.jsx": ["@radix-ui/react-menubar"],
  "navigation-menu.jsx": ["@radix-ui/react-navigation-menu"],
  "pagination.jsx": [],
  "popover.jsx": ["@radix-ui/react-popover"],
  "progress.jsx": ["@radix-ui/react-progress"],
  "radio-group.jsx": ["@radix-ui/react-radio-group"],
  "resizable.jsx": ["react-resizable-panels"],
  "responsive-image.jsx": [],
  "scroll-area.jsx": ["@radix-ui/react-scroll-area"],
  "separator.jsx": ["@radix-ui/react-separator"],
  "sheet.jsx": ["@radix-ui/react-dialog"],
  "sidebar.jsx": [],
  "skeleton.jsx": [],
  "slider.jsx": ["@radix-ui/react-slider"],
  "sonner.jsx": ["sonner"],
  "table.jsx": [],
  "tabs.jsx": ["@radix-ui/react-tabs"],
  "toggle-group.jsx": ["@radix-ui/react-toggle-group"],
  "toggle.jsx": ["@radix-ui/react-toggle"],
  "tooltip.jsx": ["@radix-ui/react-tooltip"],
  "use-responsive-image.jsx": [],
};

const here = path.dirname(fileURLToPath(import.meta.url));
const srcRoot = path.resolve(here, "..");
const uiDir = path.join(srcRoot, "components/ui");
const pkg = JSON.parse(
  readFileSync(path.resolve(srcRoot, "../package.json"), "utf8"),
);

function sourceFiles(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) sourceFiles(full, out);
    else if (/\.(js|jsx)$/.test(name) && !name.includes(".test.")) out.push(full);
  }
  return out;
}

describe("intentional ui primitives stay explicit", () => {
  it("every listed primitive exists and its backing deps are installed", () => {
    for (const [file, deps] of Object.entries(INTENTIONAL_UI)) {
      expect(existsSync(path.join(uiDir, file)), file).toBe(true);
      for (const dep of deps) {
        expect(pkg.dependencies?.[dep], `${file} needs ${dep}`).toBeTruthy();
      }
    }
  });

  it("no listed primitive is imported outside components/ui yet", () => {
    const outside = sourceFiles(srcRoot).filter(
      (file) => !file.startsWith(uiDir + path.sep),
    );
    const adopted = [];
    for (const file of Object.keys(INTENTIONAL_UI)) {
      const stem = file.replace(/\.(js|jsx)$/, "");
      const pattern = new RegExp(
        `from\\s+["'](?:@/components/ui/|(?:\\.\\./)+components/ui/|\\./ui/)${stem}["']`,
      );
      if (outside.some((f) => pattern.test(readFileSync(f, "utf8")))) {
        adopted.push(file);
      }
    }
    // Adopted = good news: remove it from INTENTIONAL_UI in the same PR.
    expect(adopted).toEqual([]);
  });
});
