import { describe, expect, test } from "vitest";
import { checkWebchatFile, mimeOfWebchatFile } from "./webchatAttachments";

const file = (name, type, size) => ({ name, type, size });

describe("webchat staff attachments", () => {
  test("accepts the widget-renderable kinds within limits", () => {
    expect(checkWebchatFile(file("a.png", "image/png", 1000), { lang: "ar" }))
      .toMatchObject({ ok: true, kind: "image" });
    expect(checkWebchatFile(file("a.pdf", "application/pdf", 1000), { lang: "en" }))
      .toMatchObject({ ok: true, kind: "document" });
    expect(checkWebchatFile(file("a.mp4", "", 1000), { lang: "en" }))
      .toMatchObject({ ok: true, kind: "video", mime: "video/mp4" });
  });

  test("refuses script carriers and oversize with a named limit", () => {
    expect(checkWebchatFile(file("x.svg", "image/svg+xml", 100), { lang: "ar" }).ok).toBe(false);
    expect(checkWebchatFile(file("x.html", "text/html", 100), { lang: "en" }).ok).toBe(false);
    const big = checkWebchatFile(file("a.png", "image/png", 11 * 1024 * 1024), { lang: "ar" });
    expect(big.ok).toBe(false);
    expect(big.error).toContain("10");
  });

  test("mime falls back to the extension", () => {
    expect(mimeOfWebchatFile(file("a.docx", "application/octet-stream", 1)))
      .toContain("wordprocessingml");
  });
});
