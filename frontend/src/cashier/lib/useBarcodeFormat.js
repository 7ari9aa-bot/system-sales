import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

/**
 * The shop's label printing choices (`print.barcode_format`,
 * `print.label_size`, `print.label_show_price`, `print.label_show_shop`, set in Settings →
 * Advanced → Barcode). Label printing used to ignore the format entirely
 * and always draw EAN-13/Code-128 by code shape (deep-audit D-04), and
 * the size / show-price switches reset on every open because nothing
 * stored them.
 *
 * Reading the registry needs settings:read, which a cashier may not have:
 * then the answer is unknown and labels keep the defaults they always
 * opened on, while the server stays the one that owns the settings.
 * Changing size or show-price in a label dialog saves the choice back
 * (settings:write); a refused save keeps the choice for this print only
 * and never blocks printing.
 */
export const LABEL_SIZES = ["38x25", "50x30", "a4"];
export const LABEL_SETTINGS_KEY = ["cashier", "label-settings"];

export function shapeLabelSettings(got) {
  const format = got?.["print.barcode_format"]?.value;
  const size = got?.["print.label_size"]?.value;
  const showPrice = got?.["print.label_show_price"]?.value;
  const showShop = got?.["print.label_show_shop"]?.value;
  return {
    format: ["code128", "ean13", "upc_a", "qr"].includes(format) ? format : "auto",
    labelSize: LABEL_SIZES.includes(size) ? size : "38x25",
    showPrice: showPrice !== false,
    showShop: showShop !== false,
  };
}

export function useLabelSettings(enabled = true) {
  const query = useQuery({
    queryKey: LABEL_SETTINGS_KEY,
    queryFn: async () =>
      shapeLabelSettings(
        await api("/settings/effective?keys=print.barcode_format,print.label_size,print.label_show_price,print.label_show_shop"),
      ),
    enabled,
    retry: false,
    staleTime: 60 * 1000,
  });
  return query.data ?? null;
}

export function useBarcodeFormat(enabled = true) {
  return useLabelSettings(enabled)?.format ?? "auto";
}

/**
 * One label dialog's size + show-price state, seeded from the shop's
 * saved settings once they arrive (never overwriting a choice the user
 * already made in this open dialog) and saved back on every change.
 */
export function usePersistedLabelChoices(open) {
  const saved = useLabelSettings(open);
  const queryClient = useQueryClient();
  const [labelSize, setLabelSizeState] = useState("38x25");
  const [showPrice, setShowPriceState] = useState(true);
  const [showShop, setShowShopState] = useState(true);
  const touched = useRef({ labelSize: false, showPrice: false, showShop: false });

  useEffect(() => {
    if (!open) touched.current = { labelSize: false, showPrice: false, showShop: false };
  }, [open ]);

  useEffect(() => {
    if (!saved) return;
    if (!touched.current.labelSize) setLabelSizeState(saved.labelSize);
    if (!touched.current.showPrice) setShowPriceState(saved.showPrice);
    if (!touched.current.showShop) setShowShopState(saved.showShop);
  }, [saved]);

  const persist = (key, value) => {
    api("/settings/bulk", { method: "POST", body: { scope: "tenant", settings: { [key]: value } } })
      .then(() => queryClient.invalidateQueries({ queryKey: LABEL_SETTINGS_KEY }))
      .catch(() => {
        // No settings:write (or offline): the choice stands for this
        // print; the saved setting is unchanged and nothing pretends.
      });
  };

  return {
    labelSize,
    showPrice,
    setLabelSize: (value) => {
      touched.current.labelSize = true;
      setLabelSizeState(value);
      if (LABEL_SIZES.includes(value)) persist("print.label_size", value);
    },
    setShowPrice: (value) => {
      touched.current.showPrice = true;
      setShowPriceState(Boolean(value));
      persist("print.label_show_price", Boolean(value));
    },
    showShop,
    setShowShop: (value) => {
      touched.current.showShop = true;
      setShowShopState(Boolean(value));
      persist("print.label_show_shop", Boolean(value));
    },
  };
}
