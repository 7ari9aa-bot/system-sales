import { afterEach, describe, expect, it, vi } from "vitest";
import { FB_LIMITS, editFacebookComment, facebookPostProblem, fbAge, publishFacebookPost, toFacebookComments, toFacebookPost } from "@/lib/facebookApi";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: vi.fn(async () => ({ id: "1_2", scheduled: false })) }));
afterEach(() => vi.mocked(api).mockClear());

const pic = (type = "image/png", bytes = 8) => new File([new Uint8Array(bytes)], "p", { type });

const NOW = Date.UTC(2026, 10, 19, 12, 0, 0);
const at = (minutes) => new Date(NOW + minutes * 60000).toISOString().slice(0, 16);

describe("a Facebook post is checked against Meta's own limits before it is sent", () => {
  it("needs text or a link", () => {
    expect(facebookPostProblem({}, "en", NOW)).toMatch(/Write something/);
    expect(facebookPostProblem({ message: "   " }, "en", NOW)).toMatch(/Write something/);
    expect(facebookPostProblem({ message: "hi" }, "en", NOW)).toBe("");
    expect(facebookPostProblem({ link: "https://a.co" }, "en", NOW)).toBe("");
  });
  it("refuses a link that is not http(s) and a text over the limit", () => {
    expect(facebookPostProblem({ link: "ftp://a.co" }, "en", NOW)).toMatch(/http/);
    expect(facebookPostProblem({ link: "a.co" }, "en", NOW)).toMatch(/http/);
    expect(facebookPostProblem({ message: "x".repeat(FB_LIMITS.maxPostChars + 1) }, "en", NOW)).toMatch(/longer/);
    expect(facebookPostProblem({ message: "x".repeat(FB_LIMITS.maxPostChars) }, "en", NOW)).toBe("");
  });
  it("schedules only from 10 minutes to 30 days ahead", () => {
    const m = { message: "later" };
    expect(facebookPostProblem({ ...m, scheduleAt: at(9) }, "en", NOW)).toMatch(/10 minutes/);
    expect(facebookPostProblem({ ...m, scheduleAt: at(11) }, "en", NOW)).toBe("");
    expect(facebookPostProblem({ ...m, scheduleAt: at(30 * 1440 - 5) }, "en", NOW)).toBe("");
    expect(facebookPostProblem({ ...m, scheduleAt: at(30 * 1440 + 5) }, "en", NOW)).toMatch(/30 days/);
    expect(facebookPostProblem({ ...m, scheduleAt: at(-60) }, "en", NOW)).toMatch(/10 minutes/);
    expect(facebookPostProblem({ ...m, scheduleAt: "garbage" }, "en", NOW)).toMatch(/not valid/);
  });
  it("answers in Arabic too", () => {
    expect(facebookPostProblem({}, "ar", NOW)).toMatch(/اكتب/);
  });
});

describe("comments nest one level and hide what was removed", () => {
  const rows = [
    { id: "c1", username: "Ali", body: "hello", status: "visible", commented_at: new Date(NOW - 120000).toISOString(), like_count: 2 },
    { id: "c2", username: "x", is_page_reply: true, body: "thanks", parent_id: "c1", status: "visible", commented_at: new Date(NOW).toISOString() },
    { id: "c3", username: "Bob", body: "spam", status: "removed" },
    { id: "c4", username: "Eve", body: "orphan", parent_id: "gone", status: "hidden" },
  ];
  it("nests a reply under its parent, shows the Page by its name, drops removed, keeps hidden", () => {
    const out = toFacebookComments(rows, "en", "My Shop");
    expect(out.map((c) => c.id)).toEqual(["c1", "c4"]);
    expect(out[0].replies).toHaveLength(1);
    expect(out[0].replies[0]).toMatchObject({ author: "My Shop", isPage: true, text: "thanks" });
    expect(out[0].likes).toBe(2);
    expect(out[1].hidden).toBe(true);
  });
  it("maps a post to the screen's shape", () => {
    const p = toFacebookPost({ id: "p", message: "m", picture: "u", reactions: 5, comments: 3, posted_at: new Date(NOW).toISOString() }, [], "en");
    expect(p).toMatchObject({ id: "p", text: "m", picture: "u", reactions: 5, commentsCount: 3 });
  });
  it("carries the share count, and reads 0 for an older server that does not send it", () => {
    expect(toFacebookPost({ id: "p", shares: 6 }, [], "en").sharesCount).toBe(6);
    expect(toFacebookPost({ id: "p" }, [], "en").sharesCount).toBe(0);
  });
});

describe("fbAge", () => {
  it("is short and Facebook-like", () => {
    const ago = (m) => new Date(Date.now() - m * 60000).toISOString();
    expect(fbAge(ago(0), "en")).toBe("Just now");
    expect(fbAge(ago(5), "en")).toBe("5m");
    expect(fbAge(ago(180), "en")).toBe("3h");
    expect(fbAge(ago(2 * 1440), "en")).toBe("2d");
    expect(fbAge("", "en")).toBe("");
    expect(fbAge("nope", "en")).toBe("");
  });
});

describe("a Facebook post can carry a picture", () => {
  it("accepts a picture alone, with no text", () => {
    expect(facebookPostProblem({ picture: pic() }, "en", NOW)).toBe("");
  });
  it("takes only the types Facebook takes", () => {
    for (const t of ["image/jpeg", "image/png", "image/gif", "image/bmp", "image/webp"]) {
      expect(facebookPostProblem({ picture: pic(t) }, "en", NOW)).toBe("");
    }
    expect(facebookPostProblem({ picture: pic("application/pdf") }, "en", NOW)).toMatch(/JPEG, PNG/);
    expect(facebookPostProblem({ picture: pic("image/svg+xml") }, "en", NOW)).toMatch(/JPEG, PNG/);
  });
  it("stops at 4 MB, and exactly 4 MB is fine", () => {
    expect(facebookPostProblem({ picture: pic("image/png", FB_LIMITS.maxPictureBytes) }, "en", NOW)).toBe("");
    expect(facebookPostProblem({ picture: pic("image/png", FB_LIMITS.maxPictureBytes + 1) }, "en", NOW)).toMatch(/4 MB/);
  });
  it("never carries a picture and a link together", () => {
    expect(facebookPostProblem({ picture: pic(), link: "https://a.co" }, "en", NOW)).toMatch(/not both/);
  });
  it("still applies the schedule window to a picture post", () => {
    expect(facebookPostProblem({ picture: pic(), scheduleAt: at(9) }, "en", NOW)).toMatch(/10 minutes/);
    expect(facebookPostProblem({ picture: pic(), scheduleAt: at(30) }, "en", NOW)).toBe("");
  });
  it("answers in Arabic too", () => {
    expect(facebookPostProblem({ picture: pic("image/png", FB_LIMITS.maxPictureBytes + 1) }, "ar", NOW)).toMatch(/4 ميغابايت/);
  });
  it("sends the picture as base64 and drops the link", async () => {
    await publishFacebookPost({ message: " hi ", link: "https://a.co", picture: new File([new Uint8Array([1, 2, 3])], "p.png", { type: "image/png" }) });
    const [path, opts] = vi.mocked(api).mock.calls[0];
    expect(path).toBe("/facebook/posts");
    expect(opts.body).toEqual({ message: "hi", link: null, picture: "AQID", schedule_at: null });
  });
  it("sends a plain text or link post exactly as before", async () => {
    await publishFacebookPost({ message: "hi", link: " https://a.co " });
    expect(vi.mocked(api).mock.calls[0][1].body).toEqual({ message: "hi", link: "https://a.co", picture: null, schedule_at: null });
  });
});

describe("a large picture is encoded without overflowing the stack", () => {
  it("round-trips 4 MB", async () => {
    const { readPictureAsBase64 } = await import("@/lib/facebookApi");
    const bytes = new Uint8Array(4 * 1024 * 1024).map((_, i) => i % 251);
    const b64 = await readPictureAsBase64(new File([bytes], "big.png", { type: "image/png" }));
    expect(Buffer.from(b64, "base64").equals(Buffer.from(bytes))).toBe(true);
  });
});

describe("the Page's like on a comment, read from Meta", () => {
  it("carries page_liked into the comment as pageLiked", () => {
    const rows = [
      { id: "c1", body: "a", commented_at: "2026-11-21T10:00:00Z", page_liked: true, like_count: 2 },
      { id: "c2", body: "b", commented_at: "2026-11-21T10:01:00Z", page_liked: false },
      { id: "c3", body: "c", commented_at: "2026-11-21T10:02:00Z" },
    ];
    const out = toFacebookComments(rows, "en", "Shop");
    expect(out.map((c) => c.pageLiked)).toEqual([true, false, false]);
  });
});

describe("backdated posts and audience targeting ride the publish payload", () => {
  const targeting = { geo_locations: { countries: ["EG"] }, age_min: 18, age_max: 44 };
  it("sends backdated_at (ISO) and targeting exactly, and nothing else new", async () => {
    await publishFacebookPost({ message: "old news", backdatedAt: "2026-11-01T10:00", targeting });
    const [path, opts] = vi.mocked(api).mock.calls[0];
    expect(path).toBe("/facebook/posts");
    expect(opts.body).toEqual({
      message: "old news",
      link: null,
      picture: null,
      schedule_at: null,
      backdated_at: new Date("2026-11-01T10:00").toISOString(),
      targeting,
    });
  });
  it("accepts Meta's own name: backdated_time as a unix stamp, granularity day", async () => {
    await publishFacebookPost({ message: "x", backdated_time: 1700000000, backdated_time_granularity: "day" });
    expect(vi.mocked(api).mock.calls[0][1].body.backdated_at).toBe(new Date(1700000000 * 1000).toISOString());
    expect(vi.mocked(api).mock.calls[0][1].body).not.toHaveProperty("backdated_time_granularity");
  });
  it("omits both when not asked, and an empty targeting object counts as not asked", async () => {
    await publishFacebookPost({ message: "x", targeting: {} });
    expect(vi.mocked(api).mock.calls[0][1].body).toEqual({ message: "x", link: null, picture: null, schedule_at: null });
  });
  it("refuses what cannot ride end to end instead of dropping it silently", async () => {
    await expect(publishFacebookPost({ message: "x", picture: pic(), targeting })).rejects.toThrow(/do not ride with pictures/);
    await expect(publishFacebookPost({ message: "x", backdatedAt: "2026-11-01", scheduleAt: "2026-12-01" })).rejects.toThrow(/scheduled or backdated/);
    await expect(publishFacebookPost({ message: "x", backdatedAt: "2026-11-01", backdatedGranularity: "hour" })).rejects.toThrow(/only "day"/);
    await expect(publishFacebookPost({ message: "x", targeting: "EG" })).rejects.toThrow(/audience object/);
    expect(api).not.toHaveBeenCalled();
  });
  it("facebookPostProblem says the same before anything is sent", () => {
    const base = { message: "x" };
    expect(facebookPostProblem({ ...base, backdatedAt: at(-1440), targeting }, "en", NOW)).toBe("");
    expect(facebookPostProblem({ ...base, backdatedAt: at(60) }, "en", NOW)).toMatch(/in the past/);
    expect(facebookPostProblem({ ...base, backdatedAt: "garbage" }, "en", NOW)).toMatch(/not valid/);
    expect(facebookPostProblem({ ...base, backdatedAt: at(-60), scheduleAt: at(60) }, "en", NOW)).toMatch(/not both/);
    expect(facebookPostProblem({ ...base, backdatedAt: at(-60), backdatedGranularity: "month" }, "en", NOW)).toMatch(/by the day/);
    expect(facebookPostProblem({ picture: pic(), targeting }, "en", NOW)).toMatch(/not pictures/);
    expect(facebookPostProblem({ ...base, targeting: { age_min: 50, age_max: 20 } }, "en", NOW)).toMatch(/backwards/);
    expect(facebookPostProblem({ ...base, backdatedAt: at(60) }, "ar", NOW)).toMatch(/الماضي/);
  });
});

describe("editFacebookComment", () => {
  it("PATCHes the trimmed text as exactly { text }", async () => {
    await editFacebookComment("123_456", "  fixed  ");
    expect(vi.mocked(api).mock.calls[0]).toEqual(["/facebook/comments/123_456", { method: "PATCH", body: { text: "fixed" } }]);
  });
  it("refuses an empty or over-long edit before any request", () => {
    expect(() => editFacebookComment("c1", "   ")).toThrow(/empty/);
    expect(() => editFacebookComment("c1", "x".repeat(FB_LIMITS.maxCommentChars + 1))).toThrow(/longer/);
    expect(api).not.toHaveBeenCalled();
  });
});
