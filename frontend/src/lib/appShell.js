import { useEffect, useState } from "react";
import { apiCached, peekCache } from "@/lib/api";

/**
 * The shell the server says this account may see.
 *
 * The chosen sector decides the interface: `/applications/shell` returns the
 * modules and screens the workspace is licensed for, in manifest order, with the
 * settings sections that belong to them. The menu is built from that answer, so
 * it can never offer a screen the gate will refuse — and a shop that did not buy
 * purchasing never sees a purchasing row.
 *
 * `null` means "not known yet", which the sidebar renders as today's menu rather
 * than an empty one: a slow request must not empty the navigation.
 */
const SHELL_PATH = "/applications/shell";

export function useAppShell() {
  const [shell, setShell] = useState(() => peekCache(SHELL_PATH) || null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    apiCached(SHELL_PATH)
      .then((data) => {
        if (alive && data) setShell(data);
      })
      .catch((err) => {
        if (alive) setError(err?.message || "shell unavailable");
      });
    return () => {
      alive = false;
    };
  }, []);

  return { shell, error };
}

/**
 * Menu groups from a shell payload.
 *
 * One group per commercial application, labelled with that application's own
 * Arabic title: the sector's core modules sit together under the shop's name,
 * and a bought extension (purchasing, warehouses) gets its own heading instead
 * of being mixed in. Routes with no screen yet (a wildcard) are skipped.
 *
 * Pure on purpose: the grouping is what tests can hold still.
 */
export function shellNavGroups(shell) {
  const modules = shell?.modules;
  if (!Array.isArray(modules) || modules.length === 0) return [];

  const groups = new Map();
  for (const module of modules) {
    const key = module.application || shell?.application || "apparel";
    if (!groups.has(key)) {
      groups.set(key, {
        key,
        title: module.application_title_ar || shell?.title_ar || key,
        items: [],
      });
    }
    const group = groups.get(key);
    for (const route of module.routes || []) {
      const to = route.legacy_path || route.path;
      if (!to || to.includes("*")) continue;
      group.items.push({
        to,
        label: route.title_ar,
        module: module.key,
        application: key,
      });
    }
  }

  return [...groups.values()].filter((group) => group.items.length > 0);
}
