import React from "react";
import { api } from "@/lib/api";

/** What a workspace page SHOWS for one shared default — the one place the
 * display rule lives, so the overview and the shared-defaults tab can never
 * disagree about the same object (both read GET /workspaces/current, i.e.
 * the tenant's currency / timezone / country / dialect).
 *
 *   - While the object is still loading the value is unknown: "…", never
 *     "not set" — the loading paint used to read as a fact about the
 *     workspace (sweep-D c: the defaults tab showed currency and timezone
 *     "not set" before the fetch resolved).
 *   - A NULL timezone is not a missing value, it is "no opinion, use the
 *     deployment zone" (see Tenant.timezone), so both pages show the
 *     platform default. A currency is always set (server default EGP).
 *   - Anything else that is genuinely empty (the dialect the owner never
 *     chose) still reads "not set".
 */
export function workspaceDefaultText({ data, loading, field, t }) {
  if (loading || !data) return "…";
  if (field === "timezone") return data.timezone || t("workspace.overview.zoneDefault");
  return data[field] || t("workspace.defaults.unset");
}

/** The account workspace, fetched once per section.
 *
 * Every workspace section needs the same object (name, role, region, size), so it is
 * read here rather than five times. A failure is kept as a message instead of being
 * swallowed: a page that renders "—" everywhere reads like an empty workspace, and an
 * empty workspace is a very different thing from an unreachable one.
 */
export default function useWorkspace() {
  const [state, setState] = React.useState({ data: null, error: "", loading: true });

  const reload = React.useCallback(async () => {
    setState((current) => ({ ...current, loading: true, error: "" }));
    try {
      const data = await api("/workspaces/current");
      setState({ data, error: "", loading: false });
      return data;
    } catch (failure) {
      setState({ data: null, error: failure?.message || "failed", loading: false });
      return null;
    }
  }, []);

  React.useEffect(() => {
    let alive = true;
    api("/workspaces/current")
      .then((data) => {
        if (alive) setState({ data, error: "", loading: false });
      })
      .catch((failure) => {
        if (alive) setState({ data: null, error: failure?.message || "failed", loading: false });
      });
    return () => {
      alive = false;
    };
  }, []);

  return { ...state, reload };
}
