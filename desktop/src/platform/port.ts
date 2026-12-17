import type { LogRecord } from '@/shared/log'

export type PlatformKind = 'tauri' | 'noop'

export interface AppInfo {
  readonly productName: string
  readonly version: string
  readonly identifier: string
  readonly os: 'windows' | 'macos' | 'linux' | 'unknown'
}

/** What the shell can tell us and do. */
export interface ShellPort {
  appInfo(): Promise<AppInfo>
  openCustomerDisplay(): Promise<boolean>
}

/**
 * One-way out: the UI never reads logs back. `write` must never throw — a log
 * line is not worth a broken screen — and the record arrives already redacted by
 * `createLogger`, so the adapter only has to transport it.
 */
export interface LogPort {
  write(record: LogRecord): void
}

/**
 * Phase 0 resolves to `null` unless a developer supplied an address: reading the
 * on-disk settings file needs the native config command, which is Phase 1 work
 * alongside the transport that consumes it.
 */
export interface RuntimePort {
  apiBaseUrl(): Promise<string | null>
  saveApiBaseUrl?(url: string): Promise<boolean>
  /**
   * Prove a candidate server address answers before it is saved: changing
   * the address to a dead host cuts the till off from its shop, so Settings
   * tests first and only saves an address that responded.
   */
  testApiBaseUrl?(url: string): Promise<boolean>
}

export interface PrinterDevice {
  readonly name: string
  readonly vendorId?: number
  readonly productId?: number
}

export interface PrinterPort {
  listPrinters(): Promise<PrinterDevice[]>
  printRaw(data: Uint8Array, printerName?: string): Promise<void>
  openCashDrawer(printerName?: string): Promise<void>
}

/**
 * Durable local documents (the offline outbox). The native adapter writes an
 * atomic file in the app config dir; the noop adapter is in-memory and says
 * so — a browser tab must never pretend a queued sale survives a restart.
 * Names are an allowlist on the native side, never arbitrary paths.
 */
export interface StoragePort {
  read(name: string): Promise<string | null>
  write(name: string, value: string): Promise<void>
}

export interface UpdateCheckResult {
  readonly available: boolean
  /**
   * Why `available` is what it is. `not_configured` means no updater is
   * wired in this build at all — the UI must say so, never "you are on the
   * latest version", which would be a claim nobody checked.
   */
  readonly status: 'available' | 'up_to_date' | 'not_configured'
  readonly version?: string
  readonly date?: string
  readonly body?: string
}

export interface UpdaterPort {
  check(): Promise<UpdateCheckResult>
  downloadAndInstall(): Promise<void>
}

export interface AuthUser {
  readonly id: string
  readonly name: string
  readonly email: string
  readonly role: string
  readonly permissions: readonly string[]
}

export interface AuthTenant {
  readonly id: string
  readonly name: string
  readonly subdomain: string
  readonly currency?: string
  /** IANA zone the shop counts its days in (tenants.timezone), when set. */
  readonly timezone?: string
}

export interface AuthBranch {
  readonly id: string
  readonly name: string
}

export interface AuthRegister {
  readonly id: string
  readonly name: string
}

export interface AuthSession {
  readonly token: string
  readonly refreshToken?: string
  readonly user: AuthUser
  readonly tenant: AuthTenant
  readonly branch?: AuthBranch
  readonly register?: AuthRegister
}

export interface LoginCredentials {
  readonly email: string
  readonly password: string
  readonly subdomain?: string
}

export interface AuthPort {
  getSession(): Promise<AuthSession | null>
  login(credentials: LoginCredentials): Promise<AuthSession>
  logout(): Promise<void>
  switchBranch(branch: AuthBranch): Promise<void>
  switchRegister(register: AuthRegister): Promise<void>
}

export interface HttpRequestOptions {
  readonly method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  readonly headers?: Record<string, string>
  readonly body?: unknown
}

export interface HttpPort {
  request<T = unknown>(endpoint: string, options?: HttpRequestOptions): Promise<T>
  /**
   * Raw-bytes upload (the inbox media path: the file IS the request body,
   * with its content type and name in headers). Optional because the noop
   * adapter has no server to upload to and must refuse, not pretend.
   */
  upload?<T = unknown>(
    endpoint: string,
    data: Uint8Array,
    headers: Record<string, string>,
  ): Promise<T>
}

/**
 * A server answer that was not ok. Carries the status so callers can tell a
 * retryable transport failure (no status at all — the request may never have
 * arrived) from a definitive refusal (409/422: the server looked and said
 * no). The outbox's conflict state depends on that distinction.
 */
export class HttpRequestError extends Error {
  readonly status: number
  readonly body: string

  constructor(status: number, body: string) {
    super(`HTTP Error ${status}: ${body}`)
    this.name = 'HttpRequestError'
    this.status = status
    this.body = body
  }
}

export interface Platform {
  readonly kind: PlatformKind
  readonly shell: ShellPort
  readonly log: LogPort
  readonly runtime: RuntimePort
  readonly printer: PrinterPort
  readonly storage: StoragePort
  readonly updater: UpdaterPort
  readonly auth: AuthPort
  readonly http: HttpPort
}

export interface NoopPlatformOptions {
  readonly onLog?: (record: LogRecord) => void
  readonly apiBaseUrl?: string | null
  readonly initialSession?: AuthSession | null
  /** Shared backing map so a test can simulate a restart over the same disk. */
  readonly storageBacking?: Map<string, string>
}
