import type { FC } from 'react'

/**
 * The honest label for a page that still renders local demo data.
 *
 * Five of the eight workstation pages (dashboard, purchasing, reports, team,
 * inbox) are not wired to the server yet: they show invented rows and their
 * edits evaporate on tab switch. Until each one is wired for real or removed,
 * it must say so on its face — a store owner must never mistake sample
 * numbers for their shop's numbers, or a local-only edit for a saved one.
 */
export const DemoDataNotice: FC = () => (
  <div
    role="note"
    style={{
      padding: '0.75rem 1rem',
      background: '#f7ecd4',
      color: '#92580a',
      border: '1px solid #e3dccb',
      borderRadius: 'var(--fh-radius)',
      fontWeight: 600,
      fontSize: '0.9rem',
    }}
  >
    صفحة تجريبية — البيانات المعروضة توضيحية وغير مربوطة بمتجرك، وأي تعديل هنا لا يُحفظ على الخادم.
  </div>
)
