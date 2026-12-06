// @vitest-environment jsdom
/**
 * G13 (settings round 2): seasons are a managed list, not free text and
 * not a browser list. The picker reads the shop's managed seasons (the
 * defaults only when the shop has none), a new season is saved to the
 * backend so the next device sees it, and the old browser list is
 * migrated once and its key dropped.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SeasonPicker from "./SeasonPicker";

vi.setConfig({ testTimeout: 120000 });

const addShopSeason = vi.fn().mockResolvedValue({});

vi.mock("@/cashier/api/useShopOptions", () => ({
  SHOP_SEASONS_KEY: ["shop-seasons"],
  useShopSeasons: () => ({ seasons: ["SS26", "FW26"] }),
}));

vi.mock("@/cashier/api/catalogApi", () => ({
  catalogApi: { addShopSeason: (...args) => addShopSeason(...args) },
}));

const KEY = "fihrist_custom_seasons";

function draw(props = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onChange = vi.fn();
  const utils = render(
    <QueryClientProvider client={qc}>
      <SeasonPicker value="" onChange={onChange} {...props} />
    </QueryClientProvider>
  );
  return { ...utils, onChange };
}

beforeEach(() => {
  addShopSeason.mockClear();
  localStorage.removeItem(KEY);
});

afterEach(() => {
  cleanup();
  localStorage.removeItem(KEY);
});

describe("seasons come from the managed list", () => {
  it("a new season is saved to the backend, not the browser", async () => {
    const { onChange } = draw();
    fireEvent.click(screen.getByText("+ موسم جديد"));
    fireEvent.change(screen.getByPlaceholderText(/صيف 2026/), {
      target: { value: "رمضان 2026" },
    });
    fireEvent.click(screen.getByText("حفظ"));
    await waitFor(() => expect(addShopSeason).toHaveBeenCalledWith("رمضان 2026"));
    expect(onChange).toHaveBeenCalledWith("رمضان 2026");
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it("the old browser list is migrated into the backend once, then dropped", async () => {
    localStorage.setItem(KEY, JSON.stringify(["صيف قديم"]));
    draw();
    await waitFor(() => expect(addShopSeason).toHaveBeenCalledWith("صيف قديم"));
    await waitFor(() => expect(localStorage.getItem(KEY)).toBeNull());
  });
});
