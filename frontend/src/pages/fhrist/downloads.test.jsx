// @vitest-environment node
// Installers live on GitHub Releases, not in the repository: the four
// binaries were 83MB committed under frontend/public/downloads. This guard
// fails if the download page points back at local /downloads/ paths.
import { describe, expect, it } from 'vitest'
import { existsSync, readFileSync } from 'node:fs'

const page = readFileSync(new URL('./MobileApp.jsx', import.meta.url), 'utf8')
const RELEASE =
  'https://github.com/7ari9aa-bot/system-sales/releases/download/downloads-v1.0.0'

describe('installer downloads come from GitHub Releases', () => {
  it.each(['fihrist-setup.exe', 'fihrist.msi', 'fihrist-macos.dmg', 'fihrist-mobile.apk'])(
    'links %s to the release asset',
    (name) => {
      expect(page).toContain(`${RELEASE}/${name}`)
      expect(page).not.toContain(`'/downloads/${name}'`)
    },
  )

  it('keeps no committed installers under public/downloads', () => {
    const dir = new URL('../../../public/downloads/', import.meta.url)
    expect(existsSync(dir)).toBe(false)
  })
})
