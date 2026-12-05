// Round-2 BLOCK-1: the unified inbox has FIVE channels, not four.
// Dropping email left the count at four, but Telegram is a real fifth
// inbox channel (registry, resolve_channel_tenant telegram branch,
// _WEBHOOK_CHANNELS, inbox UI, plan data from Basic up). Every channel
// enumeration on the public site must list it, in both languages.
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8')

const solutions = read('../../lib/solutions-content.js')
const conversations = read('./Conversations.jsx')
const features = read('./Features.jsx')
const product = read('./Product.jsx')
const fihrist = read('../../pages/Fihrist.jsx')
const support = read('./Support.jsx')
const blogs = [1, 2, 3, 4].map((n) => read(`../../lib/blog/posts-${n}.js`))

const FOUR_CHANNEL_PHRASES = [
  'أربع قنوات',
  'القنوات الأربع',
  'Four channels',
  'the four channels',
  'four supported channels',
]

describe('unified inbox lists five channels, Telegram included', () => {
  it('states five, never four, where a count is given', () => {
    for (const [name, src] of [
      ['solutions-content.js', solutions],
      ['Conversations.jsx', conversations],
    ]) {
      for (const phrase of FOUR_CHANNEL_PHRASES) {
        expect(src, `${name} still says "${phrase}"`).not.toContain(phrase)
      }
    }
    expect(solutions).toContain('خمس قنوات')
    expect(solutions).toContain('Five channels')
    expect(solutions).toContain('القنوات الخمس')
    expect(conversations).toContain('القنوات الخمس')
    expect(conversations).toContain('five supported channels')
  })

  it('lists Telegram in every channel enumeration', () => {
    // Page copy: hero/section bodies, feature cards, FAQs, workflow descs.
    // Files that spell channel names in Arabic (واتساب/ماسنجر/إنستغرام)
    // must use تيليجرام; files that keep the Latin brand names in Arabic
    // copy (WhatsApp/Messenger/Instagram) use the Latin Telegram.
    for (const [name, src] of [
      ['solutions-content.js', solutions],
      ['Conversations.jsx', conversations],
      ['Features.jsx', features],
      ['Product.jsx', product],
      ['Fihrist.jsx', fihrist],
      ['Support.jsx', support],
    ]) {
      expect(src, `${name} omits Telegram`).toContain('Telegram')
    }
    for (const [name, src] of [
      ['solutions-content.js', solutions],
      ['Conversations.jsx', conversations],
      ['Features.jsx', features],
    ]) {
      expect(src, `${name} omits تيليجرام`).toContain('تيليجرام')
    }
    // Blog bodies make the same inbox claim in prose, in both languages.
    blogs.forEach((src, i) => {
      expect(src, `posts-${i + 1}.js omits Telegram`).toContain('Telegram')
      expect(src, `posts-${i + 1}.js omits تيليجرام`).toContain('تيليجرام')
    })
  })

  it('has a Telegram card on the Conversations channels grid', () => {
    expect(conversations).toContain("title: c('Telegram', 'Telegram')")
    // Dashboard ChannelIcon uses the Send glyph for Telegram; the public
    // card follows the same convention.
    expect(conversations).toMatch(/import \{[^}]*\bSend\b[^}]*\} from 'lucide-react'/)
    expect(conversations).toContain('icon: Send')
  })

  it('shows Telegram in the home channel chips', () => {
    expect(fihrist).toContain("'Telegram'")
  })

  it('includes Telegram in the unified-inbox post description metadata', () => {
    // C1: the body of posts-2.js listed Telegram, but the description
    // metadata (used for SEO/social cards) still listed only WhatsApp,
    // Messenger, and Instagram. The earlier test missed it because it
    // only required Telegram somewhere in the file.
    const posts2 = blogs[1]
    expect(posts2).toContain('واتساب وماسنجر وإنستغرام وتيليجرام')
    expect(posts2).toContain('WhatsApp, Messenger, Instagram, and Telegram')
  })
})
