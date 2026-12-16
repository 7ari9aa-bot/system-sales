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
    expect(src).toContain('to={link.bare ? link.href : `${prefix}${link.href}`}')
    expect(src).toContain('to={homeHref}')
    // No bare hrefs left: neither the 6 popular links nor home.
    expect(src).not.toContain('to={link.href} ')
    expect(src).not.toContain('to="/"')
  })

  it('falls back to eg for unknown countries', () => {
    // A1: /fr/en/... resolves with country='fr' + isUnknown; linking
    // there 404s again, so the prefix must use eg.
    expect(src).toMatch(/resolved\.isUnknown \? "eg"/)
  })
})

// The static 404 (public/404.html) is what visitors actually see for
// unknown public URLs — it had the same two defects: it accepted any
// 2-letter country (so /fr/en/... links 404ed again) and its CTA and
// header brand pointed at '/' (the market selector) instead of the
// visitor's homepage.
const static404 = readFileSync(new URL('../../public/404.html', import.meta.url), 'utf8')

describe('static 404 keeps the visitor market too', () => {
  it('falls back to eg for unknown countries', () => {
    expect(static404).toContain("['eg', 'sa', 'ae', 'qa']")
    expect(static404).toMatch(/indexOf\(country\) === -1\) country = 'eg'/)
  })

  it('points the CTA and the header brand at the visitor homepage', () => {
    expect(static404).toMatch(/cta\.href = '\/' \+ country \+ '\/' \+ lang \+ '\/'/)
    expect(static404).toMatch(/brand\.href = '\/' \+ country \+ '\/' \+ lang \+ '\/'/)
  })
})
