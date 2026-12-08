/** Три языка: ленивый словарь, разбор Accept-Language, одинаковые ключи у ky, ru и en. */
import { describe, expect, it } from "vitest";

import en from "@/messages/en.json";
import ky from "@/messages/ky.json";
import ru from "@/messages/ru.json";
import { getMessages, localeFromAcceptLanguage } from "@/lib/i18n";

function keys(value: unknown, prefix = ""): string[] {
  if (value === null || typeof value !== "object") return [prefix];
  if (Array.isArray(value)) return [prefix + "[]"];
  return Object.entries(value).flatMap(([key, item]) =>
    keys(item, prefix ? `${prefix}.${key}` : key),
  );
}

describe("языки", () => {
  it("у ky и en те же ключи, что у ru, включая документы", () => {
    expect(keys(en).sort()).toEqual(keys(ru).sort());
    expect(keys(ky).sort()).toEqual(keys(ru).sort());
  });

  it("условия и политика переведены: те же разделы и абзацы, без пометки «(RU)»", () => {
    for (const locale of ["en", "ky"] as const) {
      const legal = getMessages(locale).legal;
      expect(legal).not.toBe(ru.legal);
      for (const kind of ["terms", "privacy"] as const) {
        expect(legal[kind].title).not.toBe(ru.legal[kind].title);
        expect(legal[kind].sections.map((section) => section.paragraphs.length)).toEqual(
          ru.legal[kind].sections.map((section) => section.paragraphs.length),
        );
        // Подстановки продавца и почты есть в переводе там же, где в русском тексте.
        const placeholders = (text: typeof legal) =>
          JSON.stringify(text[kind]).match(/\{(seller|email)\}/g) ?? [];
        expect(placeholders(legal)).toEqual(placeholders(ru.legal));
      }
      expect(JSON.stringify(getMessages(locale))).not.toContain("(RU)");
      // Актуальные обработчики данных названы в переводе.
      const privacy = JSON.stringify(legal.privacy);
      for (const name of [
        "DigitalOcean",
        "Supabase",
        "Sentry",
        "Turnstile",
        "Workers AI",
        "Gemini",
      ]) {
        expect(privacy).toContain(name);
      }
    }
  });

  it("ленивый словарь отдаёт строки, массивы и вложенные разделы", () => {
    const lazy = getMessages();
    expect(lazy.app.name).toBe("PreFlight");
    expect(lazy.landing.mock.advice.map((item) => item.sec)).toEqual(
      ru.landing.mock.advice.map((item) => item.sec),
    );
    expect(lazy.landing.mock.advice.length).toBe(ru.landing.mock.advice.length);
    expect(Object.keys(lazy.nav)).toEqual(Object.keys(ru.nav));
    expect("home" in lazy.nav).toBe(true);
  });

  it("язык браузера из Accept-Language", () => {
    expect(localeFromAcceptLanguage("ky-KG,ky;q=0.9,ru;q=0.8")).toBe("ky");
    expect(localeFromAcceptLanguage("en-US,en;q=0.9")).toBe("en");
    expect(localeFromAcceptLanguage("de-DE")).toBeNull();
    expect(localeFromAcceptLanguage(null)).toBeNull();
  });
});

describe("склонение по языку", () => {
  it("ru, en и ky", async () => {
    const { countRu, durationRu } = await import("@/lib/plural");
    const forms = ["проверка", "проверки", "проверок"];
    expect(countRu(21, forms, "ru")).toBe("21 проверка");
    expect(countRu(3, ["check", "checks", "checks"], "en")).toBe("3 checks");
    expect(countRu(1, ["check", "checks", "checks"], "en")).toBe("1 check");
    expect(countRu(3, ["текшерүү", "текшерүү", "текшерүү"], "ky")).toBe("3 текшерүү");
    const en = {
      seconds: ["second", "seconds", "seconds"],
      minutes: ["minute", "minutes", "minutes"],
    };
    expect(durationRu(180, en, "en")).toBe("3 minutes");
    expect(durationRu(90, en, "en")).toBe("90 seconds");
  });
});
