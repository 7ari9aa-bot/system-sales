import { describe, expect, it } from "vitest";
import { statusFromSearch } from "./stockLink";

describe("the stock link from the dashboard", () => {
  it("opens the list on the status the card was counting", () => {
    expect(statusFromSearch("?status=low")).toBe("low");
    expect(statusFromSearch("?status=out")).toBe("out");
    expect(statusFromSearch("status=in")).toBe("in");
  });

  it("keeps other filters in the link and still reads the status", () => {
    expect(statusFromSearch("?status=low&season=SS26&warehouse=w1")).toBe("low");
  });

  it("shows everything when the link names nothing", () => {
    expect(statusFromSearch("")).toBe("");
    expect(statusFromSearch("?season=SS26")).toBe("");
  });

  it("refuses a status the screen does not know instead of filtering to nothing", () => {
    // A typo or a stale bookmark must not hide every product behind an empty list.
    expect(statusFromSearch("?status=critical")).toBe("");
    expect(statusFromSearch("?status=")).toBe("");
  });
});
