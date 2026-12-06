// @vitest-environment node
// Brand-name guard (F9): the brand is "فهرست", never "فهرس" (which on its
// own means "index"). Nine occurrences were fixed in 2026-12-05 across
// Fihrist.jsx, ApparelAppPage.jsx, ApplicationsHub.jsx and MobileApp.jsx;
// this test fails if the typo comes back in any marketing page.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'

const MARKETING_FILES = [
  ...readdirSync(new URL('./', import.meta.url))
    .filter((f) => f.endsWith('.jsx') && !f.endsWith('.test.jsx'))
    .map((f) => new URL(`./${f}`, import.meta.url)),
  new URL('../Fihrist.jsx', import.meta.url),
  new URL('../../lib/solutions-content.js', import.meta.url),
  new URL('../../lib/blog-content.js', import.meta.url),
]

// "فهرس" not followed by "ت": the brand "فهرست" passes, the typo fails.
const TYPO = /فهرس(?!ت)/

describe('brand name is فهرست in marketing copy', () => {
  it('has no bare فهرس in any marketing page', () => {
    const offenders = []
    for (const url of MARKETING_FILES) {
      const text = readFileSync(url, 'utf8')
      const match = text.match(TYPO)
      if (match) offenders.push(`${path.basename(url.pathname)}: ${match[0]}`)
    }
    expect(offenders).toEqual([])
  })

  it('still spells the brand فهرست where the typo used to be', () => {
    const fihrist = readFileSync(new URL('../Fihrist.jsx', import.meta.url), 'utf8')
    expect(fihrist).toMatch(/كاشير فهرست/)
    expect(fihrist).toMatch(/قريباً في فهرست/)
  })
})
