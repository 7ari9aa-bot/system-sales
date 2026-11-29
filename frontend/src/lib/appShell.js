import { useEffect, useState } from "react";
import { apiCached, getWorkspaceScope, peekCache, setWorkspaceScope } from "@/lib/api";
import { canonicalApparelPath } from "@/applications/apparel/screens";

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

/**
 * Keep the shop the server answered for.
 *
 * A request that carries no `X-Workspace-Id` is answered for the account's only branch, and
 * the id comes back in the shell. Storing it means every later call (stock, orders, settings)
 * is scoped to the shop that was just opened instead of landing unscoped and reading empty —
 * which is exactly how a fresh signup saw an installed application as "not installed". A
 * stored choice is never overwritten: a two-branch owner who switched stays switched.
 */
export function rememberWorkspace(shell) {
  const workspaceId = shell?.workspace_id;
  if (!workspaceId) return;
  const current = getWorkspaceScope();
  if (current.workspaceId === workspaceId) return;
  if (current.workspaceId) return;
  setWorkspaceScope({ workspaceId, locationId: current.locationId });
}

export function useAppShell() {
  const [shell, setShell] = useState(() => peekCache(SHELL_PATH) || null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    apiCached(SHELL_PATH)
      .then((data) => {
        if (!alive || !data) return;
        rememberWorkspace(data);
        setShell(data);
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
 * A route moves to the application's canonical `/apparel` address when this application really
 * draws that screen; one it does not own (the assistant, the inbox, campaigns) keeps the address
 * the page actually lives on, so the menu never promises a path that lands on a wildcard.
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
      const to = canonicalApparelPath(route.path) || route.legacy_path || route.path;
      if (!to || to.includes("*")) continue;
      group.items.push({
        to,
        label: route.title_ar,
        module: module.key,
        application: key,
        // الشاشة بتعلن صلاحيتها، والسيرفر بيقول كمان هل المستخدم ده بيملكها. القرار واحد
        // ومحسوب حيث الكود بيتفرض، فمفيش قاموسين صلاحيات لازم يتطابقوا.
        permission: route.permission || null,
        allowed: route.allowed !== false,
      });
    }
  }

  return [...groups.values()].filter((group) => group.items.length > 0);
}

/**
 * One card per module the sector gives this shop, in manifest order.
 *
 * The dashboard is the shop's front door, so it must answer the same question the menu does:
 * what does THIS application contain? A card carries the module's own name, how many screens
 * it has, and the first real screen to open — never a wildcard route, which would land the
 * owner on a 404 dressed as a feature.
 *
 * Empty when the shell is unknown: the dashboard keeps its old shape until the answer lands.
 */
export function shellModuleCards(shell, lang = "ar") {
  const modules = shell?.modules;
  if (!Array.isArray(modules)) return [];
  const cards = [];
  for (const module of modules) {
    const screens = (module.routes || []).filter(
      (route) => (canonicalApparelPath(route.path) || route.legacy_path || route.path) &&
        !String(canonicalApparelPath(route.path) || route.legacy_path || route.path).includes("*"),
    );
    const first = screens[0];
    if (!first) continue;
    cards.push({
      key: module.key,
      title: (lang === "en" ? module.title_en : module.title_ar) || module.title_ar || module.key,
      application: module.application || null,
      screens: screens.length,
      to: canonicalApparelPath(first.path) || first.legacy_path || first.path,
    });
  }
  return cards;
}

/** Whether the sector includes a module. Unknown shell answers `null`, never `false`. */
export function shellHasModule(shell, key) {
  const modules = shell?.modules;
  if (!Array.isArray(modules)) return null;
  return modules.some((module) => module.key === key);
}
