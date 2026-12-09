import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

/**
 * The shop's chosen label barcode format (`print.barcode_format`, set in
 * Settings → Advanced → Barcode). Label printing used to ignore it entirely
 * and always draw EAN-13/Code-128 by code shape (deep-audit D-04).
 *
 * Reading the registry needs settings:read, which a cashier may not have:
 * then the answer is unknown and labels keep the shape-based default while
 * the server stays the one that owns the setting.
 */
export function useBarcodeFormat(enabled = true) {
  const query = useQuery({
    queryKey: ["cashier", "barcode-format"],
    queryFn: async () => {
      const got = await api("/settings/effective?keys=print.barcode_format");
      const value = got?.["print.barcode_format"]?.value;
      return ["code128", "ean13", "upc_a", "qr"].includes(value) ? value : "auto";
    },
    enabled,
    retry: false,
    staleTime: 60 * 1000,
  });
  return query.data ?? "auto";
}
