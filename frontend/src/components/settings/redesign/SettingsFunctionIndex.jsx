/**
 * One function, one page (HAMED, 2026-12-16): a settings area's home page
 * is a short index of its functions, and each function lives on its own
 * page. This is the shared index — link rows only, no controls, so the
 * home page never crowds the functions it points to. Sub-pages render
 * SettingsFunctionBack so the way back is always the same.
 */
import React from "react";
import { Link } from "react-router-dom";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { SectionRail } from "./SettingsPrimitives";

export function SettingsFunctionIndex({ title, desc, items, testId }) {
  const { lang } = useI18n();
  const Forward = lang === "ar" ? ChevronLeft : ChevronRight;
  return (
    <SectionRail title={title} desc={desc} testId={testId}>
      <nav>
        {items.map((item) => (
          <Link
            key={item.to}
            to={item.to}
            data-testid={item.testId}
            className="rs-row rs-row-drill"
          >
            <span className="rs-row-label">
              <span className="rs-row-label-text">{item.label}</span>
              {item.desc ? <span className="rs-row-helper">{item.desc}</span> : null}
            </span>
            <Forward className="rs-row-chevron" aria-hidden="true" />
          </Link>
        ))}
      </nav>
    </SectionRail>
  );
}

export function SettingsFunctionBack({ to, label, testId }) {
  const { lang } = useI18n();
  const Back = lang === "ar" ? ChevronRight : ChevronLeft;
  return (
    <Link
      to={to}
      data-testid={testId}
      className="inline-flex min-h-9 items-center gap-1 rounded text-[13px] font-semibold text-[var(--st-accent)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--st-focus)]"
    >
      <Back className="h-4 w-4" aria-hidden="true" />
      {label}
    </Link>
  );
}

export default SettingsFunctionIndex;
