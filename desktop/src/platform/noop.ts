import type { LogRecord } from '@/shared/log'

import type { AppInfo, AuthPort, AuthSession, HttpPort, NoopPlatformOptions, Platform, PrinterPort, StoragePort, UpdaterPort } from './port'

/**
 * Not a stub to be replaced: this is what `vite dev` and every unit test run on.
 * Keeping it honest is what makes the UI testable without a Tauri runtime, and
 * if a bug can only be reproduced on a real window, it is a gap in the real
 * adapter, not an excuse to stop testing.
 */
export function createNoopPlatform(options: NoopPlatformOptions = {}): Platform {
  const info: AppInfo = {
    productName: 'Fihrist',
    version: '0.0.0-web',
    identifier: 'com.fihrist.desktop.web',
    os: 'unknown',
  }

  const write = (record: LogRecord): void => {
    options.onLog?.(record)
  }

  // No printer, drawer, or updater exists in a browser tab. Resolving as if
  // the hardware obeyed would let Settings report a successful test print
  // that never happened, so these fail loudly instead.
  const printer: PrinterPort = {
    listPrinters: () => Promise.resolve([]),
    printRaw: () => Promise.reject(new Error('printer_not_available_outside_desktop_app')),
    openCashDrawer: () => Promise.reject(new Error('cash_drawer_not_available_outside_desktop_app')),
  }

  // In-memory only: a browser tab has no durable app-data file, so the
  // outbox here survives exactly as long as the tab does. Tests may pass a
  // shared backing map to simulate a restart over the same disk.
  const backing = options.storageBacking ?? new Map<string, string>()
  const storage: StoragePort = {
    read: (name) => Promise.resolve(backing.get(name) ?? null),
    write: (name, value) => {
      backing.set(name, value)
      return Promise.resolve()
    },
  }

  const updater: UpdaterPort = {
    check: () => Promise.resolve({ available: false, status: 'not_configured' }),
    downloadAndInstall: () => Promise.reject(new Error('updater_not_configured')),
  }

  let currentSession: AuthSession | null =
    options.initialSession !== undefined
      ? options.initialSession
      : {
          token: 'test_mock_token_7788',
          user: {
            id: 'usr_mock_1',
            name: 'أحمد سالم (مدير المتجر)',
            email: 'manager@fihrist.local',
            role: 'owner',
            permissions: [
              'analytics:read',
              'conversations:read',
              'conversations:write',
              'customers:read',
              'customers:write',
              'finance:read',
              'inventory:read',
              'inventory:write',
              'orders:read',
              'orders:write',
              'products:read',
              'products:write',
              'purchasing:read',
              'settings:read',
              'settings:write',
            ],
          },
          tenant: {
            id: 't_mock_1',
            name: 'متجر فهرس التجريبي',
            subdomain: 'demo',
          },
          branch: {
            id: 'br_main',
            name: 'الفرع الرئيسي - الرياض',
          },
          register: {
            id: 'reg_01',
            name: 'كاشير نقطة 1',
          },
        }

  const auth: AuthPort = {
    getSession: () => Promise.resolve(currentSession),
    login: (credentials) => {
      currentSession = {
        token: `test_token_${Date.now()}`,
        user: {
          id: 'usr_1',
          name: credentials.email.split('@')[0] || 'المستخدم',
          email: credentials.email,
          role: 'owner',
          permissions: ['*'],
        },
        tenant: {
          id: 't_1',
          name: 'متجر فهرس',
          subdomain: credentials.subdomain || 'shop',
        },
        branch: { id: 'br_1', name: 'الفرع الرئيسي' },
        register: { id: 'reg_1', name: 'محطة الكاشير الرئيسية' },
      }
      return Promise.resolve(currentSession)
    },
    logout: () => {
      currentSession = null
      return Promise.resolve()
    },
    switchBranch: (branch) => {
      if (currentSession) {
        currentSession = { ...currentSession, branch }
      }
      return Promise.resolve()
    },
    switchRegister: (register) => {
      if (currentSession) {
        currentSession = { ...currentSession, register }
      }
      return Promise.resolve()
    },
  }

  const http: HttpPort = {
    request: <T = unknown>(endpoint: string): Promise<T> => {
      return Promise.resolve({ success: true, endpoint } as T)
    },
    // No server exists behind a browser tab: an upload that "succeeded"
    // here would let the inbox claim a file reached the customer.
    upload: () => Promise.reject(new Error('media_upload_not_available_outside_desktop_app')),
  }

  return {
    kind: 'noop',
    shell: {
      appInfo: () => Promise.resolve(info),
      openCustomerDisplay: () => {
        if (typeof window !== 'undefined') {
          window.open('#customer-display', 'fihrist_customer_display', 'width=1024,height=768')
        }
        return Promise.resolve(true)
      },
    },
    log: { write },
    runtime: {
      apiBaseUrl: () => Promise.resolve(options.apiBaseUrl ?? null),
      saveApiBaseUrl: () => Promise.resolve(true),
      testApiBaseUrl: () => Promise.resolve(false),
    },
    printer,
    storage,
    updater,
    auth,
    http,
  }
}
