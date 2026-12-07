// @vitest-environment jsdom
/**
 * Page 19 — /settings/data/retention (RetentionPanel).
 *
 * Live 2026-12-07: the page showed the raw code
 * "BLOCKED REASON policy_not_chosen_for_every_tenant" and NO policy content.
 * The gate is REAL — a shared month drops only when every active tenant chose
 * (retention.py) — but the page rendered the endpoint with KeyValuePanel, a
 * flat scalar renderer: of GET /analytics/retention's answer
 * {policies: [...], gate: {...}, blocked_reason, unblock_requires} only the
 * scalar `blocked_reason` survived the filter, so the page showed exactly one
 * pair — "Blocked Reason: policy_not_chosen_for_every_tenant" — and none of
 * the policies, the offered defaults, or the choice the merchant is supposed
 * to make. The fix is a panel that reads the position as structured data:
 * every policy with its choice, the shared gate in human words, and the
 * choose/pause control that PUTs the policy (the door retention.py documents).
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ api: (...args) => apiMock(...args) }));

const translator = vi.hoisted(() => {
  const dict = {
    "settings.data.retention.title": "Retention",
    "settings.data.retention.desc": "The current retention position.",
    "settings.data.retention.empty": "No retention policies yet.",
    "settings.data.retention.whereToEdit": "Written through the same endpoint the worker reads.",
    "settings.data.loading": "Loading…",
    "settings.data.loadError": "Could not load the retention data.",
    "settings.data.retention.gateOpen": "The shared gate is open: a month can be dropped.",
    "settings.data.retention.reason.policy_not_chosen_for_every_tenant":
      "Not every active shop has chosen a retention policy yet, so a shared month cannot be dropped.",
    "settings.data.retention.reason.non_positive_horizon":
      "A policy horizon must be greater than zero days.",
    "settings.data.retention.reason.no_active_tenants":
      "There is no active shop to consent, so there is nothing to drop.",
    "settings.data.retention.reason.ok": "Chosen.",
    "settings.data.retention.chosen": "Chosen",
    "settings.data.retention.notChosen": "Not chosen yet",
    "settings.data.retention.paused": "Paused",
    "settings.data.retention.daysLabel": "Retention days for {store}",
    "settings.data.retention.offeredDefault": "Suggested: {days} days",
    "settings.data.retention.activate": "Activate",
    "settings.data.retention.pause": "Pause",
    "settings.data.retention.saved": "Policy saved.",
    "settings.data.retention.saveError": "Could not save the policy.",
    "settings.data.retention.chooseBelow":
      "Choose a policy for each store below to unblock it.",
  };
  return (key, varsOrFallback) => {
    let text = dict[key];
    if (text == null) {
      if (typeof varsOrFallback === "string") return varsOrFallback;
      return key;
    }
    if (varsOrFallback && typeof varsOrFallback === "object") {
      text = text.replace(/\{(\w+)\}/g, (_, name) =>
        varsOrFallback[name] != null ? String(varsOrFallback[name]) : `{${name}}`,
      );
    }
    return text;
  };
});

vi.mock("@/lib/i18n", () => ({
  useT: () => translator,
  useI18n: () => ({ lang: "en" }),
}));

import { RetentionPanel } from "./DataPanels";

afterEach(() => {
  cleanup();
  apiMock.mockReset();
});

const PROPS = {
  titleKey: "settings.data.retention.title",
  descKey: "settings.data.retention.desc",
  footerKey: "settings.data.retention.whereToEdit",
  emptyKey: "settings.data.retention.empty",
};

function position(overrides = {}) {
  return {
    policies: [
      {
        data_class: "ai_usage",
        table: "public.ai_usage",
        purge_paths: ["row", "partition"],
        chosen: false,
        status: null,
        retention_days: null,
        last_run_at: null,
        offered_default_days: 390,
        row_gate_reason: "policy_not_chosen_for_every_tenant",
        legal_floor_months: 13,
        shared_gate_reason: "policy_not_chosen_for_every_tenant",
        shared_gate_blocks_me: true,
      },
      {
        data_class: "messages",
        table: "messages",
        purge_paths: ["row"],
        chosen: true,
        status: "active",
        retention_days: 365,
        last_run_at: null,
        offered_default_days: 365,
        row_gate_reason: "ok",
        legal_floor_months: null,
        shared_gate_reason: null,
        shared_gate_blocks_me: false,
      },
    ],
    gate: {
      tenant_count: 2,
      missing_policies: 1,
      max_days: 365,
      may_drop: false,
      reason: "policy_not_chosen_for_every_tenant",
    },
    blocked_reason: "policy_not_chosen_for_every_tenant",
    unblock_requires: ["1 of 2 active tenants have no ACTIVE policy for ai_usage."],
    ...overrides,
  };
}

describe("RetentionPanel", () => {
  it("shows every policy and the shared gate in human words, never the raw code", async () => {
    apiMock.mockResolvedValue(position());
    render(<RetentionPanel {...PROPS} />);

    await waitFor(() => expect(screen.getByText("Ai Usage")).toBeTruthy());
    expect(screen.getByText("Messages")).toBeTruthy();
    expect(screen.getByText("Not chosen yet")).toBeTruthy();
    expect(screen.getByText("Suggested: 390 days")).toBeTruthy();
    expect(
      screen.getByText(
        "Not every active shop has chosen a retention policy yet, so a shared month cannot be dropped.",
      ),
    ).toBeTruthy();
    expect(screen.getByText("Choose a policy for each store below to unblock it.")).toBeTruthy();

    expect(document.body.textContent).not.toContain("policy_not_chosen_for_every_tenant");
    expect(document.body.textContent).not.toContain("BLOCKED REASON");
    expect(document.body.textContent).not.toContain("blocked_reason");
  });

  it("choosing a policy PUTs it and refreshes the position", async () => {
    let current = position();
    apiMock.mockImplementation((path, opts) => {
      if (opts?.method === "PUT") {
        current = position({
          policies: current.policies.map((p) =>
            p.data_class === "ai_usage"
              ? { ...p, chosen: true, status: "active", retention_days: 390 }
              : p,
          ),
          blocked_reason: null,
          gate: { tenant_count: 2, missing_policies: 0, max_days: 390, may_drop: true, reason: "ok" },
        });
        return Promise.resolve({
          policy: { data_class: "ai_usage", retention_days: 390, status: "active", chosen: true },
          gate: current.gate,
          blocked_reason: null,
          unblock_requires: [],
        });
      }
      return Promise.resolve(current);
    });
    render(<RetentionPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("Ai Usage")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("Retention days for Ai Usage"), {
      target: { value: "390" },
    });
    fireEvent.click(screen.getAllByText("Activate")[0]);

    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/analytics/retention/policies/ai_usage", {
        method: "PUT",
        body: { retention_days: 390, status: "active" },
      }),
    );
    await waitFor(() => expect(screen.getByText("Policy saved.")).toBeTruthy());
    expect(screen.getByText("The shared gate is open: a month can be dropped.")).toBeTruthy();
  });

  it("pausing an active policy PUTs the same horizon as paused", async () => {
    apiMock.mockImplementation((path, opts) => {
      if (opts?.method === "PUT") return Promise.resolve({ policy: {}, blocked_reason: null });
      return Promise.resolve(position());
    });
    render(<RetentionPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("Messages")).toBeTruthy());

    fireEvent.click(screen.getByText("Pause"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/analytics/retention/policies/messages", {
        method: "PUT",
        body: { retention_days: 365, status: "paused" },
      }),
    );
  });

  it("a refused read shows the load error, not the gate code", async () => {
    apiMock.mockRejectedValue(
      Object.assign(new Error("x"), { code: "network", status: 0 }),
    );
    render(<RetentionPanel {...PROPS} />);
    await waitFor(() =>
      expect(screen.getByText("Could not load the retention data.")).toBeTruthy(),
    );
  });
});
