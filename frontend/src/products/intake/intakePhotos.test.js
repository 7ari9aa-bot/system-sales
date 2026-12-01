import { describe, expect, it } from "vitest";
import { MAX_INTAKE_PHOTOS, addPhotos, makeCover, rejectionMessage, removePhoto } from "./intakePhotos";

/** ملف صورة مزيّف بالحقول اللي imageProblem بيقراها. */
function photo(name, { size = 1024, type = "image/jpeg", lastModified = 1000 } = {}) {
  return { name, size, type, lastModified };
}

describe("adding photos from the phone", () => {
  it("keeps the order picked: the first stays the cover", () => {
    const { photos } = addPhotos([], [photo("a.jpg"), photo("b.jpg")]);
    expect(photos.map((p) => p.name)).toEqual(["a.jpg", "b.jpg"]);
  });

  it("appends to what is already there instead of replacing it", () => {
    const { photos } = addPhotos([photo("a.jpg")], [photo("b.jpg")]);
    expect(photos.map((p) => p.name)).toEqual(["a.jpg", "b.jpg"]);
  });

  it("refuses the same file twice, by name and size and timestamp", () => {
    const { photos, rejected } = addPhotos([photo("a.jpg")], [photo("a.jpg")]);
    expect(photos).toHaveLength(1);
    expect(rejected).toEqual([{ name: "a.jpg", reason: "duplicate" }]);
  });

  it("accepts a same-named file that is a different shot", () => {
    // الكاميرا بتسمّي كل صورة بنفس الاسم تقريبًا؛ اللي بيفرّقها الحجم ووقت التعديل.
    const { photos, rejected } = addPhotos([photo("IMG.jpg")], [photo("IMG.jpg", { size: 2048, lastModified: 2000 })]);
    expect(photos).toHaveLength(2);
    expect(rejected).toHaveLength(0);
  });

  it("refuses a non-image with the same message the upload would give", () => {
    const { photos, rejected } = addPhotos([], [photo("notes.pdf", { type: "application/pdf" })]);
    expect(photos).toHaveLength(0);
    expect(rejected[0].reason).toMatch(/نوع الصورة غير مدعوم/);
  });

  it("refuses a file over the 10 MB upload cap before any upload starts", () => {
    const { rejected } = addPhotos([], [photo("big.jpg", { size: 11 * 1024 * 1024 })]);
    expect(rejected[0].reason).toMatch(/10 ميجابايت/);
  });

  it("stops at the cap and says so, keeping the ones already chosen", () => {
    const five = Array.from({ length: MAX_INTAKE_PHOTOS }, (_, i) => photo(`p${i}.jpg`, { lastModified: 1000 + i }));
    const { photos, rejected } = addPhotos([], [...five, photo("extra.jpg", { lastModified: 9 })]);
    expect(photos).toHaveLength(MAX_INTAKE_PHOTOS);
    expect(rejected).toEqual([{ name: "extra.jpg", reason: "too_many" }]);
  });

  it("one rejected file does not lose the good ones in the same pick", () => {
    const { photos, rejected } = addPhotos([], [photo("ok.jpg"), photo("bad.txt", { type: "text/plain" }), photo("ok2.jpg")]);
    expect(photos.map((p) => p.name)).toEqual(["ok.jpg", "ok2.jpg"]);
    expect(rejected).toHaveLength(1);
  });
});

describe("removing and choosing the cover", () => {
  it("removing the cover promotes the next photo", () => {
    const list = [photo("a.jpg"), photo("b.jpg"), photo("c.jpg")];
    expect(removePhoto(list, 0).map((p) => p.name)).toEqual(["b.jpg", "c.jpg"]);
  });

  it("making a photo the cover moves it first and leaves the rest in order", () => {
    const list = [photo("a.jpg"), photo("b.jpg"), photo("c.jpg")];
    expect(makeCover(list, 2).map((p) => p.name)).toEqual(["c.jpg", "a.jpg", "b.jpg"]);
  });

  it("asking for the cover that is already first changes nothing", () => {
    const list = [photo("a.jpg"), photo("b.jpg")];
    expect(makeCover(list, 0).map((p) => p.name)).toEqual(["a.jpg", "b.jpg"]);
    expect(makeCover(list, 9).map((p) => p.name)).toEqual(["a.jpg", "b.jpg"]);
  });
});

describe("what the owner is told about a rejected photo", () => {
  it("names the file and says why", () => {
    const message = rejectionMessage([{ name: "x.pdf", reason: "نوع الصورة غير مدعوم." }]);
    expect(message).toContain("x.pdf");
    expect(message).toContain("نوع الصورة غير مدعوم.");
  });

  it("translates the two internal reasons into the owner's words", () => {
    const message = rejectionMessage(
      [
        { name: "a.jpg", reason: "duplicate" },
        { name: "b.jpg", reason: "too_many" },
      ],
      { duplicate: "Already added", too_many: "Up to 5 photos" }
    );
    expect(message).toBe("a.jpg: Already added • b.jpg: Up to 5 photos");
  });

  it("says nothing when nothing was rejected", () => {
    expect(rejectionMessage([])).toBeNull();
  });
});
