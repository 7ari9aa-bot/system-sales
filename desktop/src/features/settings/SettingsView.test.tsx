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
    await waitFor(() => expect(screen.getByText(/تعذّر إرسال أمر الطباعة/)).toBeTruthy())
    expect(screen.queryByText(/تم إرسال أمر طباعة/)).toBeNull()
  })
})

describe('<SettingsView> printer persistence and server address proof', () => {
  it('persists the chosen printer in workstation preferences', async () => {
    const backing = new Map<string, string>()
    const platform: Platform = {
      ...createNoopPlatform({ storageBacking: backing }),
      printer: {
        listPrinters: () =>
          Promise.resolve([{ name: 'EPSON TM-T88' }, { name: 'Star TSP100' }]),
        printRaw: () => Promise.resolve(),
        openCashDrawer: () => Promise.resolve(),
      },
    }
    render(
      <SettingsView platform={platform} currentApiUrl="https://api.store.test" onSaveUrl={vi.fn()} />,
    )
    const select = await screen.findByLabelText(/طابعة الفواتير/)
    fireEvent.change(select, { target: { value: 'Star TSP100' } })
    await waitFor(() =>
      expect(backing.get('workstation.json')).toContain('Star TSP100'),
    )
    await waitFor(() => expect(screen.getByText(/حُفظ الاختيار على هذا الجهاز/)).toBeTruthy())
  })

  it('refuses to save a server address that does not answer', async () => {
    const onSaveUrl = vi.fn()
    const platform: Platform = {
      ...createNoopPlatform(),
      runtime: {
        apiBaseUrl: () => Promise.resolve('https://api.store.test'),
        saveApiBaseUrl: () => Promise.resolve(true),
        testApiBaseUrl: () => Promise.resolve(false),
      },
    }
    render(
      <SettingsView platform={platform} currentApiUrl="https://api.store.test" onSaveUrl={onSaveUrl} />,
    )
    fireEvent.change(screen.getByLabelText('عنوان الخادم'), {
      target: { value: 'https://dead.store.test' },
    })
    fireEvent.click(screen.getByText('اختبار الاتصال وحفظ العنوان'))
    await waitFor(() => expect(screen.getByText(/لم يردّ الخادم على هذا العنوان، فلم يُحفظ/)).toBeTruthy())
    expect(onSaveUrl).not.toHaveBeenCalled()
  })

  it('saves a server address only after it answers', async () => {
    const onSaveUrl = vi.fn()
    const platform: Platform = {
      ...createNoopPlatform(),
      runtime: {
        apiBaseUrl: () => Promise.resolve('https://api.store.test'),
        saveApiBaseUrl: () => Promise.resolve(true),
        testApiBaseUrl: () => Promise.resolve(true),
      },
    }
    render(
      <SettingsView platform={platform} currentApiUrl="https://api.store.test" onSaveUrl={onSaveUrl} />,
    )
    fireEvent.change(screen.getByLabelText('عنوان الخادم'), {
      target: { value: 'https://api2.store.test' },
    })
    fireEvent.click(screen.getByText('اختبار الاتصال وحفظ العنوان'))
    await waitFor(() => expect(onSaveUrl).toHaveBeenCalledWith('https://api2.store.test'))
  })
})
