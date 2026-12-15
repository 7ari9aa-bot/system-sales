import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { SettingsView } from './SettingsView'
import { createNoopPlatform } from '@/platform'
import type { Platform } from '@/platform'

/**
 * Settings used to render the updater stub's `available: false` as "you are
 * on the latest approved version", and invented version 0.1.0 on Windows
 * whenever app_info failed validation. Both claims are now impossible.
 */
function setup() {
  const platform: Platform = {
    ...createNoopPlatform(),
    shell: {
      appInfo: () =>
        Promise.resolve({
          productName: 'Fihrist',
          version: '0.2.0',
          identifier: 'com.fihrist.desktop',
          os: 'windows' as const,
        }),
      openCustomerDisplay: () => Promise.resolve(true),
    },
  }
  const utils = render(
    <SettingsView platform={platform} currentApiUrl="https://api.example.test" onSaveUrl={vi.fn()} />,
  )
  return { ...utils, platform }
}

describe('<SettingsView> honest updater and app info', () => {
  it('shows the real version and identifier from app_info', async () => {
    setup()
    await waitFor(() => expect(screen.getByText(/v0\.2\.0 \(windows\) — com\.fihrist\.desktop/)).toBeTruthy())
  })

  it('says the updater is not configured instead of claiming the latest version', async () => {
    setup()
    fireEvent.click(screen.getByText('فحص التحديثات الآن'))
    await waitFor(() =>
      expect(screen.getByText(/التحديث التلقائي غير مفعّل في هذا الإصدار بعد/)).toBeTruthy(),
    )
    expect(screen.queryByText(/أحدث إصدار معتمد/)).toBeNull()
  })

  it('reports a failed test print as failed', async () => {
    setup()
    fireEvent.click(screen.getByText('طباعة إيصال فحص تجريبي'))
    await waitFor(() => expect(screen.getByText(/تعذر إرسال أمر الطباعة/)).toBeTruthy())
    expect(screen.queryByText(/تم إرسال أمر طباعة/)).toBeNull()
  })
})
