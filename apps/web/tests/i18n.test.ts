import { describe, expect, it } from "vitest";

import { NAV_ITEMS } from "@/components/shell/nav-items";
import { formatMessage, getMessages } from "@/lib/i18n";

describe("i18n", () => {
  it("возвращает русский словарь по умолчанию", () => {
    expect(getMessages().app.name).toBe("PreFlight");
  });

  it("содержит честную подпись рядом с баллом", () => {
    expect(getMessages().score.disclaimer).toContain("Не гарантирует результат");
  });

  it("подставляет значения в шаблон и не трогает неизвестные ключи", () => {
    expect(formatMessage("Проверка: {url}, {missing}", { url: "x" })).toBe(
      "Проверка: x, {missing}",
    );
  });

  it("содержит подпись и тексты раздела для каждого пункта меню", () => {
    const messages = getMessages();
    for (const item of NAV_ITEMS) {
      expect(messages.nav[item.key]).toBeTruthy();
      expect(messages.sections[item.key].emptyTitle).toBeTruthy();
    }
  });
});
