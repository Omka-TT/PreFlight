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
