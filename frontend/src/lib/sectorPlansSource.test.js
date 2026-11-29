import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

describe('the marketing page cannot write its own plans', () => {
  it('keeps no plan tiers in the sector content file', () => {
    const content = read('./sector-apps.js')
    expect(content).not.toMatch(/\bplans:\s*\{/)
    expect(content).not.toMatch(/14 يوم تجربة/)
    expect(content).not.toMatch(/3 مستخدمين/)
  })

  it('reads the tiers from the backend endpoint', () => {
    const page = read('../pages/fhrist/SectorApps.jsx')
    expect(page).toContain('fetchSectorPlans')
    expect(page).toContain('planTiersFromCatalog')
    expect(page).not.toContain('app.plans')
  })

  it('asks the public catalog route that the backend exposes', () => {
    const lib = read('./sectorPlans.js')
    expect(lib).toContain('/public/applications/')
    expect(lib).toContain('/plans')
  })
})
