import { useAuth } from "@/lib/AuthContext";

/**
 * Hook to retrieve the merchant's active sector/industry application.
 * Resolved from:
 * 1. user.tenants[0].sector (persisted in tenant settings on backend)
 * 2. localStorage 'fihrist_active_sector' (saved during registration or sector switch)
 * 3. Default to 'general'
 */
export function useActiveSector() {
  const { user } = useAuth();
  const tenantSector = user?.tenants?.[0]?.sector;
  let localSector = null;
  try {
    if (typeof window !== "undefined") {
      localSector = localStorage.getItem("fihrist_active_sector");
    }
  } catch {
    // ignore storage access issues
  }

  const raw = (tenantSector || localSector || "general").toLowerCase().trim();
  const sector = raw === "clothes" || raw === "fashion" ? "apparel" : raw;

  return {
    sector,
    isApparel: sector === "apparel",
    isRestaurants: sector === "restaurants" || sector === "restaurant",
    isPharmacies: sector === "pharmacies" || sector === "pharmacy",
  };
}
