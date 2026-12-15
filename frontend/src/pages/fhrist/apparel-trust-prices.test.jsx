// @vitest-environment jsdom
// Trust-prices (design elevation P1): the apparel marketing page must not
// invent plan prices. It used to hardcode three apparel-only tiers with
// prices and limits that matched no sellable plan. The contract now mirrors
// the pricing page (F1): render only the backend catalogue for the visitor's
// market, show a skeleton while loading, say so honestly on failure, and
// show no prices at all in a waitlist market.
import React from 'react'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { fetchMock, countryMock } = vi.hoisted(() => ({
  fetchMock: vi.fn(),
  countryMock: vi.fn(),
}))

vi.mock('@/lib/CountryContext', () => ({ useCountry: countryMock }))
vi.mock('@/lib/planCatalogue', async (importOriginal) => ({
  ...(await importOriginal()),
  fetchPlanCatalogue: fetchMock,
}))

const { default: ApparelAppPage } = await import('./ApparelAppPage.jsx')

// jsdom rewrites import.meta.url to http:, so resolve from the frontend root.
const src = readFileSync(path.join(process.cwd(), 'src/pages/fhrist/ApparelAppPage.jsx'), 'utf8')

const CATALOGUE = [
  {
    code: 'starter',
    name: 'Starter',
    description_ar: 'وصف الكتالوج',
    description_en: 'Catalogue description',
    custom_price: false,
    prices: [{ interval: 'month', price: 777 }],
    features: { max_users: 3, ai_agents: 1, channels: ['whatsapp'] },
  },
  {
    code: 'enterprise',
    name: 'Enterprise',
    description_ar: '',
    description_en: '',
    custom_price: true,
    prices: [],
    features: { max_users: null, ai_agents: null, channels: '*' },
  },
]

// Reveal (Shared) observes scroll position; jsdom has no IntersectionObserver.
globalThis.IntersectionObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
}
window.matchMedia = window.matchMedia || ((query) => ({
  matches: false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
}))

beforeEach(() => {
  countryMock.mockReturnValue({ country: 'eg', isWaitlist: false })
  fetchMock.mockReset()
})

afterEach(() => cleanup())

describe('apparel page plan prices come from the catalogue only', () => {
  it('has no hardcoded currency amount anywhere in the page source', () => {
    // Any literal "<number> EGP / ج.م / SAR / ر.س" in marketing copy is an
    // invented price: the catalogue owns every number a visitor sees.
    expect(src).not.toMatch(/([0-9]{2,}|[٠-٩]{2,})\s*(EGP|SAR|ج\.م|ر\.س)/)
    expect(src).toMatch(/fetchPlanCatalogue/)
    expect(src).toMatch(/planPriceLabel/)
  })

  it('renders catalogue plans, prices, limits and register links', async () => {
    fetchMock.mockResolvedValue(CATALOGUE)
    render(<ApparelAppPage locale="en" />)

    expect(await screen.findByText('Starter')).toBeTruthy()
    // 777 is the catalogue row, formatted by the shared market formatter.
    expect(screen.getByText(/777/)).toBeTruthy()
    expect(screen.getByText('Catalogue description')).toBeTruthy()
    expect(screen.getByText(/3 team members/)).toBeTruthy()

    const choose = screen.getByText('Choose this plan').closest('a')
    expect(choose.getAttribute('href')).toBe(
      '/register?country=eg&plan=starter&billing=month&sector=apparel',
    )
    // Custom-price plan is contact-sales, never a number.
    // "Contact sales" is both the price label and the CTA text.
    const contact = screen.getAllByText('Contact sales')
      .map((el) => el.closest('a')).find(Boolean)
    expect(contact.getAttribute('href')).toBe('/contact-sales')
    expect(fetchMock).toHaveBeenCalledWith('eg')
  })

  it('shows an honest error with retry instead of fallback prices', async () => {
    fetchMock.mockRejectedValue(new Error('offline'))
    render(<ApparelAppPage locale="en" />)

    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(screen.getByText(/Prices could not be loaded/)).toBeTruthy()
    expect(screen.getByText('Retry')).toBeTruthy()
    expect(screen.queryByText(/EGP/)).toBeNull()
  })

  it('shows no prices and does not fetch in a waitlist market', async () => {
    countryMock.mockReturnValue({ country: 'ae', isWaitlist: true })
    render(<ApparelAppPage locale="en" />)

    expect(await screen.findByText(/Pricing is not shown in your market yet/)).toBeTruthy()
    await waitFor(() => expect(fetchMock).not.toHaveBeenCalled())
    expect(screen.queryByText(/EGP|AED/)).toBeNull()
  })
})
