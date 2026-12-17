import type { FC } from 'react'

/**
 * One line-icon set for the workstation shell, drawn as inline SVG in
 * `currentColor` so nav state colours them. Emoji used to be the icon set
 * (🛒📊📦…): they render differently on every machine, carry colours the
 * brand never chose, and read as a toy next to the cashier screen.
 * These are simple stroke glyphs in one weight — not the luxury shell,
 * which still waits for its prototype verdict.
 */

export type ShellIconName =
  | 'cashier'
  | 'dashboard'
  | 'inventory'
  | 'purchasing'
  | 'reports'
  | 'team'
  | 'inbox'
  | 'settings'
  | 'logout'
  | 'command'

const PATHS: Record<ShellIconName, string> = {
  // Shopping basket
  cashier: 'M4 9h16l-1.5 9a2 2 0 0 1-2 1.7H7.5a2 2 0 0 1-2-1.7L4 9Zm3 0 5-6 5 6M9.5 13v3M14.5 13v3',
  // Four panes
  dashboard: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
  // Box
  inventory: 'M12 3 4 7v10l8 4 8-4V7l-8-4ZM4 7l8 4 8-4M12 11v10',
  // Truck
  purchasing: 'M3 7h11v9H3zM14 10h4l3 3v3h-7M7 19a2 2 0 1 0 0-.01M17 19a2 2 0 1 0 0-.01',
  // Rising bars
  reports: 'M4 20V10M10 20V4M16 20v-8M22 20H2',
  // Two people
  team: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM3 20c0-3.3 2.7-5 6-5s6 1.7 6 5M16 4.5a3.5 3.5 0 0 1 0 6.5M18.5 15.3c1.6.7 2.5 2.2 2.5 4.7',
  // Speech bubble
  inbox: 'M4 5h16v11H9l-5 4V5Z',
  // Sliders
  settings: 'M5 7h9M18 7h1M5 12h3M12 12h7M5 17h11M20 17h-1M16 5v4M10 10v4M18 15v4',
  // Door with arrow
  logout: 'M14 4h5v16h-5M10 8l-4 4 4 4M6 12h11',
  // Command key
  command: 'M9 9V6a3 3 0 1 0-3 3h3Zm0 0h6m0 0V6a3 3 0 1 1 3 3h-3Zm0 6v3a3 3 0 1 0 3-3h-3Zm-6 0v3a3 3 0 1 1-3-3h3Zm0-6v6h6v-6H9Z',
}

export const ShellIcon: FC<{ readonly name: ShellIconName; readonly size?: number }> = ({
  name,
  size = 18,
}) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.7"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
    focusable="false"
    style={{ flexShrink: 0 }}
  >
    <path d={PATHS[name]} />
  </svg>
)
