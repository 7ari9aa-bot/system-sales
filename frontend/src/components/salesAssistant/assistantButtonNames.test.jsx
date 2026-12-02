import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import MessageList from "./MessageList";
import ThreadListPanel from "./ThreadListPanel";

/** Every button an owner can reach with a screen reader must have a name.
 *
 *  WCAG 2.2 SC 4.1.2 (name, role, value) and the WAI-ARIA practice: an icon-only control carries
 *  `aria-label`. A `title` alone is not enough — touch screen readers do not announce it, and the
 *  measured audit found icon buttons in the thread list with no name at all.
 */
function namelessButtons(html) {
  const buttons = html.match(/<button[\s\S]*?<\/button>/g) || [];
  return buttons.filter((b) => {
    const open = b.slice(0, b.indexOf(">") + 1);
    if (/aria-label="[^"]+"/.test(open) || /aria-labelledby="/.test(open)) return false;
    if (/title="[^"]+"/.test(open)) return false;
    const inner = b.replace(/<[^>]+>/g, "").replace(/&nbsp;/g, " ").trim();
    return inner.length === 0;
  });
}

const thread = { id: "t1", title: "مبيعات الشهر", created_at: "2026-12-01T10:00:00Z", last_message_at: "2026-12-02T09:00:00Z" };

describe("no icon-only button in the assistant is left without a name", () => {
  it("thread list: new, rename, archive, delete and both cancels are named", () => {
    const html = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <ThreadListPanel
          threads={[thread]}
          activeId="t1"
          onSelect={() => {}}
          onNew={() => {}}
          onRename={() => {}}
          onArchive={() => {}}
          onRestore={() => {}}
          onDelete={() => {}}
          search=""
          onSearchChange={() => {}}
        />
      </I18nProvider>,
    );
    expect(namelessButtons(html)).toEqual([]);
  });

  it("the conversation itself: copy and retry are named by their text", () => {
    const html = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <MessageList
          messages={[
            { id: "m1", role: "user", status: "completed", sequence_no: 1, content: "كام مبيعات الشهر؟" },
            { id: "m2", role: "assistant", status: "completed", sequence_no: 2, content: "12,000" },
          ]}
        />
      </I18nProvider>,
    );
    expect(namelessButtons(html)).toEqual([]);
  });
});

/** The inline states (rename box, delete confirm) only exist after a click, so the rendered HTML
 *  cannot see them. This reads the source instead: every <button> in the assistant surface must
 *  carry aria-label, or a title, or words of its own. */
function sourceButtonsWithoutName(file) {
  const src = readFileSync(new URL(file, import.meta.url), "utf8");
  const blocks = src.split("<button").slice(1).map((b) => b.split("</button>")[0]);
  return blocks.filter((block) => {
    // "=>" inside onClick handlers is not the end of the opening tag
    const flat = block.replace(/=>/g, "=");
    const end = flat.indexOf(">");
    const open = block.slice(0, end + 1);
    if (/aria-label=/.test(open) || /title=/.test(open)) return false;
    const inner = block.slice(end + 1);
    return !/\{t\(|[A-Za-z\u0600-\u06FF]{2,}/.test(inner.replace(/<[^>]*>/g, " ").trim());
  });
}

describe("the source has no icon-only button without a name, in any state", () => {
  for (const file of ["./ThreadListPanel.jsx", "./MessageList.jsx", "./TracePanel.jsx", "./MemoryPanel.jsx", "./TimingPanel.jsx", "./Composer.jsx"]) {
    it(`${file} names every button`, () => {
      expect(sourceButtonsWithoutName(file)).toEqual([]);
    });
  }
});
