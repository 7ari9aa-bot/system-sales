/**
 * Settings search UI — the field at the top of settings on every screen.
 *
 * Research §4.5: results as you type, each showing the setting, a one-line "what this
 * does" and its breadcrumb, tapping jumps STRAIGHT to the control (route + controlId
 * anchor + highlight), not to a category page. "No results" is never a dead end: the 3
 * closest settings + a support link.
 *
 * Highlight plumbing: selecting a result navigates to its route and queues its
 * controlId in sessionStorage; the layout consumes the queued id on the next route
 * change and WAITS for the control to render (lazy chunk + page data) before
 * flashing it — a one-shot consume lost the highlight every time. Selecting a
 * result for the page already open highlights immediately. Entries come in as a
 * prop so the component is testable without the sibling fragments.
 */
import React from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Search } from "lucide-react";
import { useT } from "@/lib/i18n";
import {
  searchSettingsEntries,
  closestSettingsEntries,
  settingsSearchEntries,
  SETTINGS_SEARCH_SUPPORT,
} from "./settingsSearchIndex";
import { sectionByPath } from "@/components/settings/settingsManifest";
import { redesignSectionForPath } from "./settingsRedesignRoutes";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";

/**
 * Search must not offer a page the route guard will deny: a cashier
 * searching «سياسات الأمان» or «قنوات» used to land on a denied/blank
 * page. Unknown access (still loading / failed read) is not a denial —
 * entries stay, and the guard + server decide, as everywhere else.
 */
export function filterSearchEntriesByAccess(entries, canSee) {
  if (!Array.isArray(entries) || typeof canSee !== "function") return entries;
  return entries.filter((entry) => {
    const section = sectionByPath(entry.route) || redesignSectionForPath(entry.route);
    if (!section) return true;
    return canSee(section) !== false;
  });
}

export const SEARCH_HIGHLIGHT_KEY = "fihrist:settings-search-highlight";

/** How long a queued highlight waits for its control to render. The lazy
 * page chunk plus the page's own data fetch can take seconds on a slow
 * connection; the old one-shot consume deleted the queue on navigation,
 * before either finished, so results landed at the page top with no
 * scroll and no highlight (settings browse 2026-12-08). */
export const SEARCH_HIGHLIGHT_TIMEOUT_MS = 8000;
const SEARCH_HIGHLIGHT_INTERVAL_MS = 150;

/** Queue a control to flash once the target page has rendered it. */
export function queueSearchHighlight(controlId, storage) {
  if (!controlId) return false;
  const store =
    storage || (typeof sessionStorage !== "undefined" ? sessionStorage : null);
  if (!store) return false;
  try {
    store.setItem(SEARCH_HIGHLIGHT_KEY, controlId);
    return true;
  } catch {
    return false;
  }
}

function findControl(controlId, doc) {
  // A control inside a closed fold is hidden: open its fold first or the
  // highlight silently lands nowhere visible.
  const probe = doc?.getElementById?.(controlId) || doc?.querySelector?.(`[data-testid="${controlId}"]`);
  const fold = probe?.closest?.("[data-open='false']");
  if (fold) fold.querySelector?.("button[aria-expanded='false']")?.click();
  if (!controlId || !doc) return null;
  // Pages mark controls with data-testid="rd-..." as well as DOM ids, so
  // fall back to a testid match when no DOM id exists. Entries use the
  // testid value verbatim as controlId.
  return (
    doc.getElementById?.(controlId) ||
    doc.querySelector?.(`[data-testid="${controlId}"]`) ||
    null
  );
}

/** Flash a control in place: scroll it into view, amber flash, focus it. */
export function applySearchHighlight(controlId, doc) {
  const documentRef = doc || (typeof document !== "undefined" ? document : null);
  const el = findControl(controlId, documentRef);
  if (!el) return false;
  // Flash the whole row when the control sits in one: a lone input outline
  // is easy to miss, the row is what the owner is looking for.
  const target =
    el.closest?.("[data-search-highlight-target]") || el.closest?.(".rs-row") || el;
  const reduced = documentRef?.defaultView?.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  const behavior = reduced ? "auto" : "smooth";
  if (typeof target.scrollIntoView === "function") {
    target.scrollIntoView({ block: "center", behavior });
  } else if (typeof el.scrollIntoView === "function") {
    el.scrollIntoView({ block: "center", behavior });
  }
  target.classList.add("settings-search-flash");
  const view = documentRef?.defaultView || (typeof window !== "undefined" ? window : null);
  view?.setTimeout?.(() => target.classList.remove("settings-search-flash"), 2400);
  // Land keyboard/screen-reader focus on the control itself, without a
  // second scroll jump. Non-focusable targets (a stepper value) skip.
  try {
    el.focus?.({ preventScroll: true });
  } catch {
    /* focus is a courtesy, never a failure */
  }
  return true;
}

/**
 * Wait for a control to exist, then flash it. Resolves true when applied,
 * false on timeout. Polling (not only MutationObserver) because the
 * control can appear through a data fetch that mutates a subtree the
 * observer was not watching; 150ms for at most 8s is negligible.
 */
export function waitForSearchHighlight(
  controlId,
  { document: doc, timeoutMs = SEARCH_HIGHLIGHT_TIMEOUT_MS, intervalMs = SEARCH_HIGHLIGHT_INTERVAL_MS } = {},
) {
  const documentRef = doc || (typeof document !== "undefined" ? document : null);
  if (!controlId || !documentRef) return Promise.resolve(false);
  if (applySearchHighlight(controlId, documentRef)) return Promise.resolve(true);
  return new Promise((resolve) => {
    const started = Date.now();
    const timer = setInterval(() => {
      if (applySearchHighlight(controlId, documentRef)) {
        clearInterval(timer);
        resolve(true);
      } else if (Date.now() - started >= timeoutMs) {
        clearInterval(timer);
        resolve(false);
      }
    }, intervalMs);
  });
}

/**
 * Read a queued highlight (set by a search selection) and apply it when
 * the control renders. The key is cleared only after the highlight lands
 * or the wait times out — never up front. Returns a promise for whether
 * it landed; with no document (tests/SSR) it clears and resolves false.
 */
export function consumePendingSearchHighlight(storage, options = {}) {
  const store =
    storage || (typeof sessionStorage !== "undefined" ? sessionStorage : null);
  if (!store) return Promise.resolve(false);
  let controlId = null;
  try {
    controlId = store.getItem(SEARCH_HIGHLIGHT_KEY);
  } catch {
    return Promise.resolve(false);
  }
  if (!controlId) return Promise.resolve(false);
  const clear = () => {
    try {
      store.removeItem(SEARCH_HIGHLIGHT_KEY);
    } catch {
      /* a stuck key only re-flashes once; never crash the shell */
    }
  };
  const documentRef =
    options.document || (typeof document !== "undefined" ? document : null);
  if (!documentRef) {
    clear();
    return Promise.resolve(false);
  }
  return waitForSearchHighlight(controlId, { ...options, document: documentRef }).then(
    (applied) => {
      clear();
      return applied;
    },
  );
}

/**
 * What a search selection does: go to the entry's route (unless already
 * there) and land on its control. Already on the route, the highlight
 * starts immediately — queueing alone never fired, because the layout
 * consumes on pathname change and the pathname does not change.
 */
export function selectSearchEntry(
  entry,
  { navigate, pathname, sessionStorage: storage, document: doc } = {},
) {
  if (!entry) return;
  if (navigate && pathname !== entry.route) {
    queueSearchHighlight(entry.controlId, storage);
    navigate(entry.route);
    return;
  }
  if (entry.controlId) {
    void waitForSearchHighlight(entry.controlId, { document: doc });
  }
}

export default function SettingsSearch({
  entries = settingsSearchEntries,
  initialQuery = "",
  onSelect,
  supportLink = SETTINGS_SEARCH_SUPPORT,
  placeholder,
}) {
  const t = useT();
  const { canSee } = useSettingsAccess();
  const navigate = useNavigate();
  // Display + matching in the UI language; Arabic synonyms stay in the
  // entry for matching, the label/helper/breadcrumb resolve via t().
  const localizedEntries = React.useMemo(
    () =>
      filterSearchEntriesByAccess(entries, canSee).map((entry) => ({
        ...entry,
        label: entry.labelKey ? t(entry.labelKey, entry.label) : entry.label,
        helper: entry.helperKey ? t(entry.helperKey, entry.helper) : entry.helper,
        breadcrumb: entry.breadcrumbKey ? t(entry.breadcrumbKey, entry.breadcrumb) : entry.breadcrumb,
      })),
    [entries, t, canSee],
  );
  const { pathname } = useLocation();
  const [query, setQuery] = React.useState(initialQuery);
  const [open, setOpen] = React.useState(Boolean(initialQuery));
  const [active, setActive] = React.useState(0);
  const wrapRef = React.useRef(null);
  React.useEffect(() => { setQuery(""); setOpen(false); }, [pathname]);
  React.useEffect(() => {
    const onDoc = (e) => { if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);
  const trimmed = query.trim();
  const results = trimmed ? searchSettingsEntries(localizedEntries, trimmed) : [];
  const showResults = open && trimmed.length > 0;
  const flat = results.length > 0 ? results : closestSettingsEntries(localizedEntries, trimmed, 3);
  const closest = showResults && results.length === 0 ? flat : [];

  const handleSelect = (entry) => {
    if (onSelect) {
      onSelect(entry);
      return;
    }
    selectSearchEntry(entry, { navigate, pathname });
    setQuery("");
    setOpen(false);
  };

  const onKeyDown = (e) => {
    if (e.key === "Escape") { setOpen(false); return; }
    if (!showResults || flat.length === 0) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => (a + 1) % flat.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => (a - 1 + flat.length) % flat.length); }
    else if (e.key === "Enter") { e.preventDefault(); handleSelect(flat[Math.min(active, flat.length - 1)]); }
  };

  return (
    <div className="rs-search-wrap" role="search" ref={wrapRef}>
      <Search className="rs-search-icon" aria-hidden="true" />
      <input
        className="rs-search-input"
        type="search"
        autoComplete="off"
        aria-label={t("settings.redesign.search.label", "بحث في الإعدادات")}
        placeholder={placeholder ?? t("settings.redesign.search.placeholder", "ابحث في الإعدادات…")}
        value={query}
        role="combobox"
        aria-expanded={showResults}
        aria-controls="rs-search-listbox"
        aria-activedescendant={showResults && flat.length ? `rs-search-opt-${flat[Math.min(active, flat.length - 1)].id}` : undefined}
        aria-autocomplete="list"
        onChange={(event) => { setQuery(event.target.value); setOpen(true); setActive(0); }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
      />
      {showResults && (
        <div className="rs-search-results" role="listbox" id="rs-search-listbox" aria-label={t("settings.redesign.search.label", "بحث في الإعدادات")}>
          {results.length > 0 ? (
            results.map((entry, i) => (
              <button
                key={entry.id}
                id={`rs-search-opt-${entry.id}`}
                type="button"
                role="option"
                aria-selected={i === active}
                className={`rs-search-item${i === active ? " rs-search-item-active" : ""}`}
                onMouseEnter={() => setActive(i)}
                onClick={() => handleSelect(entry)}
              >
                <span className="rs-search-item-text">
                  <span className="rs-search-item-label">{entry.label}</span>
                  <span className="rs-search-item-helper">{entry.helper}</span>
                </span>
                <span className="rs-search-item-breadcrumb">{entry.breadcrumb}</span>
              </button>
            ))
          ) : (
            <div className="rs-search-none">
              <div className="rs-search-none-title">
                {t("settings.redesign.search.noResults", "لا توجد نتائج مطابقة")}
              </div>
              <div className="rs-search-none-hint">
                {t("settings.redesign.search.noResultsHint", "جرّب كلمة أخرى، أو اختر أحد هذه الإعدادات:")}
              </div>
              {closest.map((entry, i) => (
                <button
                  key={entry.id}
                  id={`rs-search-opt-${entry.id}`}
                  type="button"
                  role="option"
                  aria-selected={i === active}
                  data-closest="true"
                  className={`rs-search-item${i === active ? " rs-search-item-active" : ""}`}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => handleSelect(entry)}
                >
                  <span className="rs-search-item-text">
                    <span className="rs-search-item-label">{entry.label}</span>
                    <span className="rs-search-item-helper">{entry.helper}</span>
                  </span>
                  <span className="rs-search-item-breadcrumb">{entry.breadcrumb}</span>
                </button>
              ))}
              <a className="rs-search-support" href={supportLink.href}>
                {supportLink.labelKey ? t(supportLink.labelKey, supportLink.label) : supportLink.label}
              </a>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
