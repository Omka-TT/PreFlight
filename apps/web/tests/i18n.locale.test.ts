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
  it("у ky и en те же ключи, что у ru (кроме документов: они только на русском)", () => {
    const { legal: _legal, ...ruWithoutLegal } = ru;
    expect(keys(en).sort()).toEqual(keys(ruWithoutLegal).sort());
    expect(keys(ky).sort()).toEqual(keys(ruWithoutLegal).sort());
  });

  it("у ky и en документы — русские", () => {
    expect(getMessages("en").legal).toBe(ru.legal);
    expect(getMessages("ky").legal).toBe(ru.legal);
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
