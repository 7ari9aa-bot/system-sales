import type { Platform } from '@/platform'

/**
 * Workstation preferences that must survive a restart: the last tab the
 * cashier was on and the receipt printer they chose in Settings.
 *
 * They live in the platform storage document `workstation.json` (the same
 * durable, allowlisted local-document store the offline outbox uses), never
 * in web storage — the boundary checker bans that, and a printer choice
 * kept only in page state was the old bug: Settings "saved" a printer the
 * cashier never used, because leaving the page forgot it.
 *
 * A corrupt or unreadable document reads as empty preferences, not as a
 * crash: preferences are convenience, the till must still open.
 */

export const WORKSTATION_PREFS_DOCUMENT = 'workstation.json'

export interface WorkstationPrefs {
  readonly lastTab?: string
  readonly printerName?: string
}

export function parseWorkstationPrefs(raw: string | null): WorkstationPrefs {
  if (!raw) return {}
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return {}
    const record = parsed as Record<string, unknown>
    const prefs: { lastTab?: string; printerName?: string } = {}
    if (typeof record['lastTab'] === 'string' && record['lastTab'].trim()) {
      prefs.lastTab = record['lastTab']
    }
    if (typeof record['printerName'] === 'string' && record['printerName'].trim()) {
      prefs.printerName = record['printerName']
    }
    return prefs
  } catch {
    return {}
  }
}

export async function loadWorkstationPrefs(platform: Platform): Promise<WorkstationPrefs> {
  try {
    return parseWorkstationPrefs(await platform.storage.read(WORKSTATION_PREFS_DOCUMENT))
  } catch {
    return {}
  }
}

/**
 * Merge-save: two writers (the shell remembering the tab, Settings
 * remembering the printer) must not clobber each other's field, so every
 * save re-reads the document and merges its own patch over it.
 */
export async function saveWorkstationPrefs(
  platform: Platform,
  patch: WorkstationPrefs,
): Promise<void> {
  const current = await loadWorkstationPrefs(platform)
  const next: WorkstationPrefs = { ...current, ...patch }
  await platform.storage.write(WORKSTATION_PREFS_DOCUMENT, JSON.stringify(next))
}
