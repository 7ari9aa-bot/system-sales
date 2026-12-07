/**
 * Registers & devices, re-exported for W3's Advanced barcode page.
 *
 * The profiles + registers editors already exist as DevicesSection
 * (pos/registers-and-devices, 22F/2R in the audit) — this file only gives W3
 * one import from the redesign folder instead of a second home. Worker 2
 * does NOT build the Advanced page itself.
 */
export { default } from "../pos/DevicesSection";
export { default as RegistersDevicesPanel } from "../pos/DevicesSection";
