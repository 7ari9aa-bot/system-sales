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
 * change and flashes the control (applySearchHighlight). Entries come in as a prop so
 * the component is testable without the sibling fragments.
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

export const SEARCH_HIGHLIGHT_KEY = "fihrist:settings-search-highlight";

/** Queue a control to flash once the target page has rendered. */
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

/** Flash a control in place: scroll it into view, amber flash, then clear. */
export function applySearchHighlight(controlId) {
  if (!controlId || typeof document === "undefined") return false;
  // W3's pages mark controls with data-testid="rd-..." (SettingsShell's
  // SettingRow takes no id), so fall back to a testid match when no DOM id
  // exists. Entries use the testid value verbatim as controlId.
  const el =
    document.getElementById(controlId) ||
    document.querySelector(`[data-testid="${controlId}"]`);
  if (!el) return false;
  if (typeof el.scrollIntoView === "function") {
    el.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  el.classList.add("settings-search-flash");
  window.setTimeout(() => el.classList.remove("settings-search-flash"), 1800);
  return true;
}

/** Read a queued highlight (set by a search selection), apply it, clear the key. */
export function consumePendingSearchHighlight(storage) {
  const store =
    storage || (typeof sessionStorage !== "undefined" ? sessionStorage : null);
  if (!store) return false;
  let controlId = null;
  try {
    controlId = store.getItem(SEARCH_HIGHLIGHT_KEY);
    store.removeItem(SEARCH_HIGHLIGHT_KEY);
  } catch {
    return false;
  }
  if (!controlId) return false;
  return applySearchHighlight(controlId);
}

/**
 * What a search selection does: go to the entry's route (unless already there) and
 * queue its control to flash. Pure enough to test without a browser.
 */
export function selectSearchEntry(entry, { navigate, pathname, sessionStorage: storage } = {}) {
  if (!entry) return;
  if (navigate && pathname !== entry.route) navigate(entry.route);
  queueSearchHighlight(entry.controlId, storage);
}

export default function SettingsSearch({
  entries = settingsSearchEntries,
  initialQuery = "",
  onSelect,
  supportLink = SETTINGS_SEARCH_SUPPORT,
  placeholder,
}) {
  const t = useT();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [query, setQuery] = React.useState(initialQuery);
  const trimmed = query.trim();
  const results = trimmed ? searchSettingsEntries(entries, trimmed) : [];
  const showResults = trimmed.length > 0;
  const closest = showResults && results.length === 0 ? closestSettingsEntries(entries, trimmed, 3) : [];

  const handleSelect = (entry) => {
    if (onSelect) {
      onSelect(entry);
      return;
    }
    selectSearchEntry(entry, { navigate, pathname });
    setQuery("");
  };

  return (
    <div className="rs-search-wrap" role="search">
      <Search className="rs-search-icon" aria-hidden="true" />
      <input
        className="rs-search-input"
        type="search"
        autoComplete="off"
        aria-label={t("settings.redesign.search.label", "بحث في الإعدادات")}
        placeholder={placeholder ?? t("settings.redesign.search.placeholder", "ابحث بكلماتك… مثلاً: الضريبة، الفاتورة، الخصم")}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {showResults && (
        <div className="rs-search-results" role="listbox" aria-label={t("settings.redesign.search.label", "بحث في الإعدادات")}>
          {results.length > 0 ? (
            results.map((entry) => (
              <button
                key={entry.id}
                type="button"
                role="option"
                className="rs-search-item"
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
              {closest.map((entry) => (
                <button
                  key={entry.id}
                  type="button"
                  data-closest="true"
                  className="rs-search-item"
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
                {supportLink.label}
              </a>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
