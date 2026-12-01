import { describe, expect, it } from "vitest";

import { checkVideoFile, fileSizeMb, isYoutubeUrl, parseTimecode } from "@/lib/upload";

const MB = 1024 * 1024;
const limits = { maxFileMb: 50, allowedContentTypes: ["video/mp4", "video/quicktime"] };

describe("checkVideoFile", () => {
  it("принимает MP4 и MOV в пределах лимита", () => {
    expect(checkVideoFile({ name: "clip.mp4", size: 10 * MB, type: "video/mp4" }, limits)).toEqual({
      ok: true,
    });
    expect(
      checkVideoFile({ name: "CLIP.MOV", size: 50 * MB, type: "video/quicktime" }, limits),
    ).toEqual({ ok: true });
  });

  it("отклоняет файл больше лимита", () => {
    expect(
      checkVideoFile({ name: "clip.mp4", size: 50 * MB + 1, type: "video/mp4" }, limits),
    ).toEqual({ ok: false, reason: "size" });
  });

  it("отклоняет неподдерживаемый формат и пустой файл", () => {
    expect(checkVideoFile({ name: "clip.avi", size: MB, type: "video/x-msvideo" }, limits)).toEqual(
      { ok: false, reason: "type" },
    );
    expect(checkVideoFile({ name: "clip.mp4", size: MB, type: "application/pdf" }, limits)).toEqual(
      { ok: false, reason: "type" },
    );
    expect(checkVideoFile({ name: "clip.mp4", size: 0, type: "video/mp4" }, limits)).toEqual({
      ok: false,
      reason: "empty",
    });
  });
});

describe("fileSizeMb", () => {
  it("округляет размер вверх", () => {
    expect(fileSizeMb(50 * MB + 1)).toBe(51);
    expect(fileSizeMb(MB)).toBe(1);
  });
});

describe("isYoutubeUrl", () => {
  it.each([
    "https://www.youtube.com/watch?v=abc123",
    "https://youtu.be/abc123",
    "https://m.youtube.com/shorts/abc123",
    "  https://youtube.com/live/abc123  ",
  ])("принимает %s", (url) => {
    expect(isYoutubeUrl(url)).toBe(true);
  });

  it.each([
    "",
    "youtube.com/watch?v=abc123",
    "https://www.youtube.com/watch",
    "https://youtu.be/",
    "https://youtube.com.evil.example/watch?v=abc123",
    "javascript:alert(1)",
    "https://example.com/watch?v=abc123",
  ])("отклоняет %s", (url) => {
    expect(isYoutubeUrl(url)).toBe(false);
  });
});

describe("parseTimecode", () => {
  it("разбирает мм:сс и чч:мм:сс", () => {
    expect(parseTimecode("01:30")).toBe(90);
    expect(parseTimecode("1:02:03")).toBe(3723);
    expect(parseTimecode("0:05")).toBe(5);
  });

  it("возвращает null для пустой строки и undefined для некорректной", () => {
    expect(parseTimecode("  ")).toBeNull();
    expect(parseTimecode("abc")).toBeUndefined();
    expect(parseTimecode("1:75")).toBeUndefined();
    expect(parseTimecode("90")).toBeUndefined();
  });
});

describe("uploadFileToSignedUrl — загрузка встала", () => {
  it("без продвижения дольше предела — понятная ошибка, а не вечная полоса", async () => {
    const { uploadFileToSignedUrl, UploadError } = await import("@/lib/upload");
    class StuckXhr {
      upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
      onload: (() => void) | null = null;
      onloadend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      ontimeout: (() => void) | null = null;
      onabort: (() => void) | null = null;
      status = 0;
      open() {}
      setRequestHeader() {}
      send() {}
      abort() {
        this.onabort?.();
        this.onloadend?.();
      }
    }
    const original = globalThis.XMLHttpRequest;
    globalThis.XMLHttpRequest = StuckXhr as unknown as typeof XMLHttpRequest;
    try {
      const file = new File(["x"], "a.mp4", { type: "video/mp4" });
      await expect(
        uploadFileToSignedUrl("https://storage.test/upload", file, { stallMs: 20 }),
      ).rejects.toBeInstanceOf(UploadError);
    } finally {
      globalThis.XMLHttpRequest = original;
    }
  });
});
