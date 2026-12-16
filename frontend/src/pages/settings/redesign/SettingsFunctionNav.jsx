/**
 * SettingsFunctionNav — the one simple door list between the independent
 * function pages of one settings area (shop, account).
 *
 * HAMED (2026-12-16): every function gets its own independent page and no
 * page carries useless crowding. So a function page shows ONLY its own
 * function, preceded by this single row of plain links to its sibling
 * pages — no folded sections, no second sidebar, no repeated forms.
 * The current page is marked with aria-current and is not a dead link
 * styling trick: it stays a link so keyboard order is predictable.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useOptionalT } from "@/lib/i18n";

/**
 * items: [{ id, to, labelKey }] — labelKey resolves in both languages
 * (formal Arabic in ar.js, English in en.js; no hardcoded copy here).
 */
export function SettingsFunctionNav({ items, current, labelKey }) {
  const t = useOptionalT();
  return (
    <nav aria-label={t(labelKey)} className="rs-function-nav" data-testid="settings-function-nav">
      {items.map((item) => {
        const active = item.id === current;
        return (
          <Link
            key={item.id}
            to={item.to}
            aria-current={active ? "page" : undefined}
            className={active ? "rs-function-nav-item on" : "rs-function-nav-item"}
          >
            {t(item.labelKey)}
          </Link>
        );
      })}
    </nav>
  );
}

export default SettingsFunctionNav;
