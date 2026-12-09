import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/**
 * The shop's print.barcode_format, read from the same registry the settings
 * screen writes. Label printing used to auto-pick EAN-13/Code128 and ignore
 * the setting entirely. Unknown/failed read = undefined (auto-pick), never a
 * guessed format.
 */
export function useBarcodeFormat() {
  const [format, setFormat] = useState(undefined);
  useEffect(() => {
    let alive = true;
    api("/settings/effective?keys=print.barcode_format")
      .then((eff) => {
        if (alive) setFormat(eff?.["print.barcode_format"]?.value || undefined);
      })
      .catch(() => {
        if (alive) setFormat(undefined);
      });
    return () => {
      alive = false;
    };
  }, []);
  return format;
}
