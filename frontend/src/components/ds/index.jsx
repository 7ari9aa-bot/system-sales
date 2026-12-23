import * as React from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, CircleAlert,
  Clock3, Inbox, Info, Loader2, PencilLine, Search, SearchX,
  TrendingDown, TrendingUp, X,
} from "lucide-react";

/**
 * Shared critical components — elevation phase 1 (plan §3.2). One contract
 * each: shape, states, light/dark from tokens, RTL via logical CSS,
 * keyboard + screen-reader announcements. Labels come from the caller
 * (i18n stays with the page); status is icon + text, never colour alone.
 */

/** Six designed states: default / hover / active / focus-visible /
 *  disabled (with reason) / loading (spinner, aria-busy, no repeat).
 *  Sizes: sm = dense desktop, md = density control, lg = touch. */
export function DsButton({ variant = "primary", size = "md", loading, disabledReason, children, ...props }) {
  const disabled = props.disabled || Boolean(disabledReason) || Boolean(loading);
  const btn = (
    <button type="button" {...props} disabled={disabled} aria-busy={loading || undefined}
      className={`ds-btn ds-btn--${variant} ds-btn--${size} ${props.className || ""}`}>
      {loading && <Loader2 size={16} className="ds-spin" aria-hidden />}
      {children}
    </button>
  );
  if (!disabledReason) return btn;
  return <span>{btn}<span className="ds-btn-reason">{disabledReason}</span></span>;
}

/** Icon-only action. `label` is mandatory: it becomes the accessible
 *  name and the tooltip, so an icon button is never a mystery. */
export function IconButton({ label, variant = "ghost", size = "md", children, ...props }) {
  return (
    <button type="button" {...props} aria-label={label} title={label}
      className={`ds-btn ds-btn--${variant} ds-btn--${size} ds-icon-btn ${props.className || ""}`}>
      {children}
    </button>
  );
}

/** One page scaffold header for reworked pages: title, one-line
 *  description, primary actions at the logical end. */
export function PageHeader({ title, description, actions, children }) {
  return (
    <header className="ds-page-head">
      <div className="ds-page-head-text">
        <h1>{title}</h1>
        {description && <p>{description}</p>}
        {children}
      </div>
      {actions && <div className="ds-page-head-actions">{actions}</div>}
    </header>
  );
}

export function Card({ children, className = "", ...props }) {
  return <section {...props} className={`ds-card ${className}`}>{children}</section>;
}

/** Toolbar row above a table/list: search + filters at the start,
 *  bulk/primary actions at the logical end. Wraps, never scrolls. */
export function FilterBar({ children, actions, ariaLabel }) {
  return (
    <div className="ds-filterbar" role="toolbar" aria-label={ariaLabel}>
      <div className="ds-filterbar-main">{children}</div>
      {actions && <div className="ds-filterbar-actions">{actions}</div>}
    </div>
  );
}

/** View switcher tabs: real buttons with aria-current on the active
 *  view and an optional count badge. Deliberately not role=tablist —
 *  these switch whole views (orders queue style), they do not own a
 *  tabpanel, and fake tab semantics would mislead screen readers. */
export function Tabs({ items, value, onChange, ariaLabel }) {
  return (
    <div className="ds-tabs" role="group" aria-label={ariaLabel}>
      {items.map((item) => (
        <button key={item.value} type="button"
          aria-current={value === item.value ? "true" : undefined}
          className={`ds-tab${value === item.value ? " ds-tab--active" : ""}`}
          onClick={() => onChange(item.value)}>
          {item.label}
          {item.count != null && <span className="ds-tab-count">{item.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** Pagination that says where you are in words (rangeLabel from the
 *  caller, i18n-safe) and disables honestly at both ends. Direction
 *  icons mirror via CSS [dir] so RTL points the right way. */
export function Pagination({ page, pageCount, onPage, rangeLabel, prevLabel, nextLabel }) {
  return (
    <nav className="ds-pagination" aria-label={rangeLabel}>
      <span className="ds-pagination-range">{rangeLabel}</span>
      <span className="ds-pagination-btns">
        <IconButton label={prevLabel} variant="secondary" size="sm"
          disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <ChevronLeft size={16} aria-hidden className="ds-dir-icon" />
        </IconButton>
        <IconButton label={nextLabel} variant="secondary" size="sm"
          disabled={page >= pageCount} onClick={() => onPage(page + 1)}>
          <ChevronRight size={16} aria-hidden className="ds-dir-icon" />
        </IconButton>
      </span>
    </nav>
  );
}

/** Label above, hint/error below, wired to the control with
 *  aria-describedby + aria-invalid so screen readers hear the reason,
 *  not just see red. The child keeps its own id if it has one. */
export function DsField({ label, hint, error, htmlFor, children }) {
  const uid = React.useId().replace(/[:]/g, "");
  const hintId = hint && !error ? `ds-hint-${uid}` : undefined;
  const errorId = error ? `ds-error-${uid}` : undefined;
  const describedBy = [errorId, hintId].filter(Boolean).join(" ") || undefined;
  const control = React.isValidElement(children)
    ? React.cloneElement(children, {
        id: children.props.id || htmlFor,
        "aria-describedby": [children.props["aria-describedby"], describedBy].filter(Boolean).join(" ") || undefined,
        "aria-invalid": error ? true : children.props["aria-invalid"],
      })
    : children;
  return (
    <div className="ds-field">
      {label && <label className="ds-field-label" htmlFor={htmlFor}>{label}</label>}
      {control}
      {hint && !error && <span className="ds-field-hint" id={hintId}>{hint}</span>}
      {error && <span className="ds-field-error" id={errorId} role="alert">{error}</span>}
    </div>
  );
}

/** Search field: icon inside, clear button when there is text.
 *  Caller owns value/onChange and the accessible label. */
export const SearchInput = React.forwardRef(function SearchInput(
  { label, clearLabel, value, onChange, onClear, ...props }, ref,
) {
  return (
    <span className="ds-search">
      <Search size={16} aria-hidden className="ds-search-icon" />
      <input ref={ref} type="search" aria-label={label} value={value}
        onChange={onChange} {...props}
        className={`ds-input ds-search-input ${props.className || ""}`} />
      {value && onClear && (
        <button type="button" className="ds-search-clear" aria-label={clearLabel}
          title={clearLabel} onClick={onClear}>
          <X size={14} aria-hidden />
        </button>
      )}
    </span>
  );
});
export const DsInput = React.forwardRef(function DsInput(props, ref) {
  return <input ref={ref} {...props} className={`ds-input ${props.className || ""}`} />;
});
export const DsSelect = React.forwardRef(function DsSelect(props, ref) {
  return <select ref={ref} {...props} className={`ds-input ${props.className || ""}`} />;
});
export const DsTextarea = React.forwardRef(function DsTextarea(props, ref) {
  return <textarea ref={ref} {...props} className={`ds-input ${props.className || ""}`} />;
});

const BADGE_ICONS = {
  success: CheckCircle2, warning: AlertTriangle, danger: CircleAlert,
  info: Info, neutral: Clock3, action: Info,
};
export function StatusBadge({ tone = "neutral", children }) {
  const Icon = BADGE_ICONS[tone] || Info;
  return <span className={`ds-badge ds-badge--${tone}`}><Icon aria-hidden />{children}</span>;
}

/** Value + comparison + period/scope + source + action (plan §3.2).
 *  Without enough data it says so instead of inventing a number. */
export function SmartCard({ title, value, comparison, period, source, action, trend, insufficient }) {
  const points = Array.isArray(trend) && trend.length > 1
    ? trend.map((v, i) => {
        const max = Math.max(...trend), min = Math.min(...trend), span = max - min || 1;
        return `${(i / (trend.length - 1)) * 96},${30 - ((v - min) / span) * 26}`;
      }).join(" ")
    : null;
  return (
    <section className="ds-card ds-smart" aria-label={title}>
      <div className="ds-smart-head">
        <div>
          <h3 className="ds-smart-title">{title}</h3>
          {!insufficient && <div className="ds-smart-value">{value}</div>}
        </div>
        {points && !insufficient && (
          <svg className="ds-smart-spark" viewBox="0 0 96 32" aria-hidden>
            <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" />
          </svg>
        )}
      </div>
      {insufficient
        ? <p className="ds-smart-insufficient">{insufficient}</p>
        : (
          <div className="ds-smart-meta">
            {comparison && (
              <span className={`ds-smart-delta ds-smart-delta--${comparison.direction === "down" ? "down" : "up"}`}>
                {comparison.direction === "down"
                  ? <TrendingDown size={14} aria-hidden /> : <TrendingUp size={14} aria-hidden />}
                {" "}{comparison.label}
              </span>
            )}
            {period && <span>{period}</span>}
            {source && <span>{source}</span>}
          </div>
        )}
      {action && (
        <div><DsButton variant="ghost" onClick={action.onClick}>{action.label}</DsButton></div>
      )}
    </section>
  );
}

/** Data table as a product: server sort/pagination stay with the caller;
 *  this owns the honest footer, load-limit disclosure, sticky totals,
 *  selection, skeleton and keyboard row navigation. */
export function DataTable({
  columns, rows, rowKey, sort, onSort, footer, totals, loading, empty,
  selection, ariaLabel,
}) {
  const bodyRef = React.useRef(null);
  const onKeyDown = (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = [...(bodyRef.current?.querySelectorAll("tbody tr[tabindex]") || [])];
    const idx = items.indexOf(document.activeElement);
    if (idx < 0) return;
    e.preventDefault();
    items[e.key === "ArrowDown" ? Math.min(idx + 1, items.length - 1) : Math.max(idx - 1, 0)]?.focus();
  };
  return (
    <div className="ds-table-wrap">
      <table className="ds-table" aria-label={ariaLabel} onKeyDown={onKeyDown} ref={bodyRef}>
        <thead>
          <tr>
            {selection && <th scope="col"><span className="sr-only">{selection.label}</span></th>}
            {columns.map((c) => (
              <th key={c.key} scope="col" className={c.numeric ? "ds-num" : undefined}
                aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}>
                {c.sortable && onSort
                  ? <button type="button" onClick={() => onSort(c.key)}>{c.label}
                      {sort?.key === c.key ? (sort.dir === "asc" ? " ↑" : " ↓") : ""}</button>
                  : c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading && Array.from({ length: 5 }).map((_, i) => (
            <tr key={i} aria-hidden>{columns.map((c) => (
              <td key={c.key}><div className="ds-skeleton" /></td>))}</tr>
          ))}
          {!loading && rows.map((row) => {
            const key = rowKey(row);
            return (
              <tr key={key} tabIndex={0}>
                {selection && (
                  <td><input type="checkbox" aria-label={selection.rowLabel?.(row) || selection.label}
                    checked={selection.selected.has(key)}
                    onChange={() => selection.onToggle(key)} /></td>
                )}
                {columns.map((c) => (
                  <td key={c.key} className={c.numeric ? "ds-num" : undefined}>
                    {c.render ? c.render(row) : row[c.key]}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
        {totals && <tfoot><tr>{totals.map((t, i) => (
          <td key={i} className={columns[i]?.numeric ? "ds-num" : undefined}>{t}</td>))}</tr></tfoot>}
      </table>
      {!loading && rows.length === 0 && empty}
      {footer && (
        <div className="ds-table-foot">
          <span>{footer.range}</span>
          {footer.limitNote && <span>{footer.limitNote}</span>}
          {footer.actions}
        </div>
      )}
    </div>
  );
}

const STATE_ICONS = { "empty-first": Inbox, "empty-filtered": SearchX, error: CircleAlert, insufficient: Info };
/** One page-state contract: loading skeleton, first-empty with a start
 *  action, filtered-empty with clear-filters, error with retry, and an
 *  explicit insufficient-data state. */
export function PageState({ kind = "empty-first", title, body, action, secondaryAction }) {
  if (kind === "loading") {
    return (
      <div className="ds-state-skeleton" role="status" aria-label={title}>
        {[72, 48, 60, 40].map((w, i) => <div key={i} className="ds-skeleton" style={{ width: `${w}%` }} />)}
      </div>
    );
  }
  const Icon = STATE_ICONS[kind] || Inbox;
  return (
    <div className={`ds-state ds-state--${kind}`} role={kind === "error" ? "alert" : undefined}>
      <span className="ds-state-icon"><Icon aria-hidden /></span>
      <h3>{title}</h3>
      {body && <p>{body}</p>}
      {(action || secondaryAction) && (
        <div className="ds-state-actions">
          {action && <DsButton onClick={action.onClick}>{action.label}</DsButton>}
          {secondaryAction && <DsButton variant="secondary" onClick={secondaryAction.onClick}>{secondaryAction.label}</DsButton>}
        </div>
      )}
    </div>
  );
}

/** Product dialog replacing window.confirm — a designed trust decision,
 *  not a browser alert (plan §3.2). */
export function ProductDialog({ open, title, body, confirmLabel, cancelLabel, danger, busy, onConfirm, onCancel }) {
  return (
    <Dialog.Root open={open} onOpenChange={(o) => { if (!o) onCancel?.(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="ds-dialog-overlay" />
        <Dialog.Content className="ds-dialog" aria-describedby={undefined}>
          <Dialog.Title asChild><h2>{title}</h2></Dialog.Title>
          {body && <div className="ds-dialog-body">{body}</div>}
          <div className="ds-dialog-actions">
            <DsButton variant="secondary" onClick={onCancel} disabled={busy}>{cancelLabel}</DsButton>
            <DsButton variant={danger ? "danger" : "primary"} onClick={onConfirm} disabled={busy}>
              {busy ? <Loader2 size={16} className="ds-spin" aria-hidden /> : null}{confirmLabel}
            </DsButton>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

const NOTICE_ICONS = { success: CheckCircle2, warning: AlertTriangle, danger: CircleAlert, info: Info };
export function Notice({ tone = "info", title, children, action, onDismiss, dismissLabel }) {
  const Icon = NOTICE_ICONS[tone] || Info;
  return (
    <div className={`ds-notice ds-notice--${tone}`} role={tone === "danger" ? "alert" : "status"}>
      <Icon aria-hidden />
      <div className="ds-notice-body">
        {title && <div className="ds-notice-title">{title}</div>}
        {children}
        {action && <div><DsButton variant="ghost" onClick={action.onClick}>{action.label}</DsButton></div>}
      </div>
      {onDismiss && (
        <DsButton variant="ghost" onClick={onDismiss} aria-label={dismissLabel}>
          <X size={16} aria-hidden />
        </DsButton>
      )}
    </div>
  );
}

const SAVE_ICONS = { saved: CheckCircle2, saving: Loader2, error: CircleAlert, dirty: PencilLine };
/** One visible save state, fixed place, announced to screen readers. */
export function SaveState({ state, labels }) {
  const Icon = SAVE_ICONS[state] || CheckCircle2;
  return (
    <span className={`ds-save ds-save--${state}`} role="status" aria-live="polite">
      <Icon aria-hidden className={state === "saving" ? "ds-spin" : undefined} />
      {labels[state]}
    </span>
  );
}

/** Sticky money bar for financial-decision screens: value, difference
 *  with direction in words, and the approve action in one place. */
export function MoneyBar({ label, value, difference, note, confirmLabel, onConfirm, disabledReason, secondary }) {
  return (
    <div className="ds-moneybar">
      <div className="ds-moneybar-main">
        <span className="ds-moneybar-label">{label}</span>
        <span className="ds-moneybar-value">{value}</span>
      </div>
      {difference && <span className="ds-moneybar-diff">{difference}</span>}
      <span className="ds-moneybar-action">
        {secondary}
        <DsButton onClick={onConfirm} disabledReason={disabledReason}>{confirmLabel}</DsButton>
      </span>
      {note && <span className="ds-moneybar-note">{note}</span>}
    </div>
  );
}
