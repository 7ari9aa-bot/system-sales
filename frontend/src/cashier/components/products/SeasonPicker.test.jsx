import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import SeasonPicker, { DEFAULT_SEASONS } from "./SeasonPicker";

describe("SeasonPicker component", () => {
  it("exports standard 4-season choices plus all-year round", () => {
    expect(DEFAULT_SEASONS).toContain("صيفي");
    expect(DEFAULT_SEASONS).toContain("شتوي");
    expect(DEFAULT_SEASONS).toContain("ربيعي");
    expect(DEFAULT_SEASONS).toContain("خريفي");
    expect(DEFAULT_SEASONS).toContain("طوال العام");
  });

  it("renders trigger and '+ موسم جديد' button in static markup", () => {
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <SeasonPicker value="صيفي" onChange={() => {}} />
      </QueryClientProvider>
    );
    expect(html).toContain("+ موسم جديد");
    expect(html).toContain('role="combobox"');
  });
});
