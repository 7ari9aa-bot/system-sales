/**
 * The settings design system — one import for every settings page.
 * Tokens (tokens.css) are imported once by SettingsLayout, not here: CSS has
 * no business in a barrel, and a component test that imports this file must
 * not need a CSS loader.
 */
export { default as SettingsButton } from "./SettingsButton";
export { default as SettingsCard } from "./SettingsCard";
export { default as Field } from "./SettingsField";
export { default as SettingsToggle } from "./SettingsToggle";
export { SettingsTextInput, SettingsTextarea, SettingsSelect } from "./SettingsInputs";
export { default as EmptyState } from "./SettingsEmptyState";
export { default as SettingsNotice } from "./SettingsNotice";
export { default as SaveBar } from "./SettingsSaveBar";
export { ScopeBadge, scopeForSection, scopeForPath } from "./ScopeBadge";
export { humanizeValue, formatMoney, formatDay } from "./humanize";
export { splitReason, gateReasonLabel, isKnownGateReason } from "./gateReason";
