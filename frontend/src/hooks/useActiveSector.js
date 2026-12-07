import { useAuth } from "@/lib/AuthContext";
import { ACTIVE_SECTOR_KEY, resolveActiveSector } from "@/lib/apps";

/**
 * Hook to retrieve the merchant's active sector/industry application.
 *
 * Resolved from the APP entity (design §1, §10), never from tenants[0]:
 * 1. the active app's vertical (business.vertical on the workspace object,
 *    carried by the session context — the switcher / last-used app)
 * 2. the single tenant's sector (one-app accounts on an old session)
 * 3. localStorage 'fihrist_active_sector' (saved during registration)
 * 4. Default to 'general'
 *
 * Unknown values stay unknown — the dashboard's generic fallback handles
 * them; they are never relabelled apparel.
 */
export function useActiveSector() {
  const { user } = useAuth();
  let localSector = null;
  try {
    if (typeof window !== "undefined") {
      localSector = localStorage.getItem(ACTIVE_SECTOR_KEY);
    }
  } catch {
    // ignore storage access issues
  }

  return resolveActiveSector(user, localSector);
}
