// Round-2 S1: the React 404's popular links kept the visitor's market.
// Bare hrefs (/product, /) dropped an /sa/en/ visitor onto the Arabic
// page; the links (and home) must be built as /{country}/{lang}/... from
// the already-resolved path.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const src = readFileSync(new URL('./PageNotFound.jsx', import.meta.url), 'utf8')

describe('React 404 keeps the visitor locale and country', () => {
  it('builds popular links and home from the resolved path', () => {
    expect(src).toContain('resolveLocalizedPath(window.location.pathname)')
    expect(src).toMatch(/resolved\.country/)
    expect(src).toMatch(/resolved\.locale/)
    expect(src).toContain('to={`${prefix}${link.href}`}')
    expect(src).toContain('to={homeHref}')
    // No bare hrefs left: neither the 6 popular links nor home.
    expect(src).not.toContain('to={link.href}')
    expect(src).not.toContain('to="/"')
  })
})
