/** Даты и числа на языке пользователя; кыргызская дата — своя, если браузер её не знает. */
import { describe, expect, it, vi } from "vitest";

describe("форматы по языку", () => {
  it("кыргызская дата без поддержки в браузере", async () => {
    vi.resetModules();
    vi.doMock("@/lib/i18n", async (original) => ({
      ...(await original<typeof import("@/lib/i18n")>()),
      currentLocale: () => "ky",
    }));
    const supported = vi.spyOn(Intl.DateTimeFormat, "supportedLocalesOf").mockReturnValue([]);
    const { dateFormat } = await import("@/lib/format");
    const date = new Date(Date.UTC(2026, 11, 29, 9, 5));

    expect(dateFormat({ dateStyle: "long", timeZone: "UTC" }).format(date)).toBe(
      "29‑декабрь, 2026‑ж.",
    );
    expect(dateFormat({ day: "numeric", month: "short", timeZone: "UTC" }).format(date)).toBe(
      "29‑дек.",
    );
    expect(
      dateFormat({ dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }).format(date),
    ).toBe("29‑дек., 2026‑ж., 09:05");
    supported.mockRestore();
    vi.doUnmock("@/lib/i18n");
  });

  it("английская дата", async () => {
    vi.resetModules();
    vi.doMock("@/lib/i18n", async (original) => ({
      ...(await original<typeof import("@/lib/i18n")>()),
      currentLocale: () => "en",
    }));
    const { dateFormat, numberFormat } = await import("@/lib/format");

    expect(
      dateFormat({ dateStyle: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 11, 29))),
    ).toBe("December 29, 2026");
    expect(numberFormat().format(1000)).toBe("1,000");
    vi.doUnmock("@/lib/i18n");
  });
});
