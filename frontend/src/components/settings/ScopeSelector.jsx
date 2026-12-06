import React, { useEffect, useMemo, useState } from "react";
import { SCOPE_OPTIONS } from "@/components/settings/useSettings";
import { loadScopeOptions } from "@/components/settings/scopeOptions";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useOptionalT } from "@/lib/i18n";
import { SettingsSelect } from "@/components/settings/ui";

/**
 * Scope selector for the unified settings page.
 *
 * The scope entity is chosen by name from the tenant's own rows — branch, warehouse, POS
 * profile, register, channel, user — and the id comes from that choice. The old free-text
 * UUID box meant the owner had to find an id the settings page never showed, so every
 * setting in practice lived at the tenant level.
 */
export default function ScopeSelector({
  scope,
  scopeId,
  onScopeChange,
  onScopeIdChange,
  isAr,
  // The scopes the page's own definitions allow. Omitted means "offer them all" (the
  // unified editor, which holds every key at once). A page that passes a list offers the
  // tenant level plus exactly those: a branch-only page has no business offering a register.
  allowedScopes = null,
}) {
  const [options, setOptions] = useState([]);
  const [state, setState] = useState({ loading: false, error: "" });

  useEffect(() => {
    let alive = true;
    if (scope === "tenant") {
      setOptions([]);
      setState({ loading: false, error: "" });
      return () => {
        alive = false;
      };
    }
    setState({ loading: true, error: "" });
    loadScopeOptions(scope)
      .then((rows) => {
        if (!alive) return;
        setOptions(rows);
        setState({ loading: false, error: "" });
      })
      .catch((error) => {
        if (!alive) return;
        setOptions([]);
        setState({ loading: false, error: error?.message || "" });
      });
    return () => {
      alive = false;
    };
  }, [scope]);

  const offeredOptions = useMemo(() => {
    if (!allowedScopes || allowedScopes.length === 0) return SCOPE_OPTIONS;
    const allowed = new Set(allowedScopes);
    // The tenant level is always offered: it is where a value lives when it is not overridden.
    return SCOPE_OPTIONS.filter((opt) => opt.value === "tenant" || allowed.has(opt.value));
  }, [allowedScopes]);

  const selected = useMemo(
    () => options.find((option) => option.id === scopeId) || null,
    [options, scopeId],
  );

  const t = useOptionalT();
  const scopeLabel = (opt) => (isAr ? opt.labelAr : opt.labelEn);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <SettingsSelect
        width="sm"
        value={scope}
        onValueChange={(next) => {
          onScopeChange(next);
          // The previous id belongs to another scope: keeping it would send a branch id as
          // a register scope and the server would answer "not found".
          onScopeIdChange(null);
        }}
        options={offeredOptions.map((opt) => ({ value: opt.value, label: scopeLabel(opt) }))}
        placeholder={t("settings.scope.selectScope", "Select scope…")}
      />

      {scope !== "tenant" && (
        <div className="flex items-center gap-2">
          <Select
            value={scopeId || ""}
            onValueChange={(next) => onScopeIdChange(next || null)}
            disabled={state.loading || options.length === 0}
          >
            <SelectTrigger className="min-w-[200px]">
              <SelectValue
                placeholder={
                  state.loading
                    ? t("settings.scope.loading", "Loading…")
                    : options.length === 0
                      ? t("settings.scope.nothingToPick", "Nothing to pick")
                      : t("settings.scope.pickByName", "Pick by name…")
                }
              />
            </SelectTrigger>
            <SelectContent>
              {options.map((option) => (
                <SelectItem key={option.id} value={option.id} disabled={option.disabled}>
                  {option.name}
                  {option.hint ? (
                    <span className="ms-2 text-[11px] text-muted-foreground">{option.hint}</span>
                  ) : null}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {selected ? (
            <span className="text-[11px] text-muted-foreground">
              {t("settings.scope.id", "ID")}: {selected.id.slice(0, 8)}
            </span>
          ) : null}
          {state.error ? (
            <span className="text-[11px] text-destructive">
              {t("settings.scope.loadFailed", "Could not load the list")}
            </span>
          ) : null}
        </div>
      )}
    </div>
  );
}
