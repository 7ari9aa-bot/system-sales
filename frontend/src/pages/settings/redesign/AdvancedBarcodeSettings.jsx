/**
 * Advanced — barcode (الباركود وأجهزة الكاشير).
 *
 * Barcode format (print.barcode_format — read by label printing via
 * useBarcodeFormat/BarcodeBars and by the receipt) and auto-generating
 * a barcode for a new product.
 * (catalog.barcode_auto_generate — it generates the code; it does not
 * print a label). Label size, show-price-on-label and auto-print-label
 * have NO registry key or endpoint, so they are NOT rendered: a control
 * with no reader is a dead control (third research, corrected rule).
 *
 * INTEGRATION (W2, resolved on resume): registers/devices compose here
 * via RegistersDevicesPanel.jsx — W2's re-export of the existing
 * DevicesSection (pos/registers-and-devices). The link to that route is
 * gone: the panel IS the content now, rendered inline below.
 */
import React from "react";
import { useT } from "@/lib/i18n";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import { SettingsNotice } from "@/components/settings/ui";
import { Switch } from "@/components/ui/switch";
import { ToggleStateWord } from "@/components/settings/redesign/SettingsRow";
import { useRegistryAutosave } from "./useRegistryAutosave";
import { RegistersDevicesPanel } from "./RegistersDevicesPanel";
import { SectionRail, FoldedSection } from "@/components/settings/redesign/SettingsPrimitives";

const BARCODE_KEYS = ["print.barcode_format", "catalog.barcode_auto_generate"];

/** The registry's allowed values for print.barcode_format, in order. */
export const BARCODE_FORMATS = Object.freeze([
  { value: "code128", labelAr: "Code-128", labelEn: "Code-128" },
  { value: "ean13", labelAr: "EAN-13", labelEn: "EAN-13" },
  { value: "upc_a", labelAr: "UPC-A", labelEn: "UPC-A" },
  { value: "qr", labelAr: "QR", labelEn: "QR" },
]);


export function AdvancedBarcodeSettings() {
  const t = useT();
  const store = useRegistryAutosave(BARCODE_KEYS);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  async function saveKey(key, value) {
    setError("");
    try {
      await store.saveKey(key, value);
      setNotice(t("notif.saved"));
    } catch (failure) {
      setError(failure?.message || t("notif.saveFailed"));
    }
  }

  return (
    <SettingsShell title={t("rd.barcode.title")} subtitle={t("rd.barcode.desc")}>
      <SectionRail title={t("rd.adv.barcodeTitle")} desc={t("rd.adv.barcodeDesc")}>
      <div>
        <SettingRow label={t("rd.barcode.format")} desc={t("rd.barcode.format.desc")}>
          <select
            aria-label={t("rd.barcode.format")}
            data-testid="rd-barcode-format"
            value={store.values["print.barcode_format"] || "code128"}
            disabled={store.loading || !store.loaded}
            onChange={(event) => void saveKey("print.barcode_format", event.target.value)}
            className="rs-inline-input"
          >
            {BARCODE_FORMATS.map((format) => (
              <option key={format.value} value={format.value}>
                {format.labelAr}
              </option>
            ))}
          </select>
        </SettingRow>
        <SettingRow
          label={t("rd.barcode.autoGenerate")}
          desc={t("rd.barcode.autoGenerate.desc")}
          last
        >
          <ToggleStateWord on={Boolean(store.values["catalog.barcode_auto_generate"] ?? false)} />
          <Switch
            aria-label={t("rd.barcode.autoGenerate")}
            data-testid="rd-barcode-auto_generate"
            checked={Boolean(store.values["catalog.barcode_auto_generate"] ?? false)}
            disabled={store.loading || !store.loaded}
            onCheckedChange={(value) => void saveKey("catalog.barcode_auto_generate", value)}
          />
        </SettingRow>
        <p className="px-4 py-3 text-[12.5px] leading-relaxed text-muted-foreground">
          {t("rd.adv.barcodeNote")}
        </p>
      </div>
      </SectionRail>

      <FoldedSection title={t("rd.adv.devicesTitle")} desc={t("rd.adv.devicesDesc")}>
        <div data-testid="rd-barcode-registers">
          <RegistersDevicesPanel />
        </div>
      </FoldedSection>

      <div className="space-y-2">
        {store.error && !store.loaded && <SettingsNotice tone="error">{t("rd.common.loadSettingsError", "تعذّر تحميل الإعدادات — الحفظ مقفول لحد ما تتحمّل.")}</SettingsNotice>}
        {error && <SettingsNotice tone="error">{error}</SettingsNotice>}
        {notice && !error && <SettingsNotice tone="success">{notice}</SettingsNotice>}
      </div>
    </SettingsShell>
  );
}

export default AdvancedBarcodeSettings;
