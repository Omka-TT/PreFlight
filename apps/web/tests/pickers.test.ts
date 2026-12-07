import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import en from "@/messages/en.json";
import ky from "@/messages/ky.json";
import ru from "@/messages/ru.json";
import { formatPickerDate } from "@/components/ui/date-picker";
import { placePanel } from "@/components/ui/floating-panel";
import { minuteOptions } from "@/components/ui/time-picker";

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return path.endsWith(".tsx") ? [path] : [];
  });
}

describe("свои поля выбора вместо системных (05.12.2026)", () => {
  it("в компонентах нет системных <select>, date и time", () => {
    for (const file of [...sources("components"), ...sources("app")]) {
      const code = readFileSync(file, "utf8");
      expect(code, file).not.toMatch(/<select\b/);
      expect(code, file).not.toMatch(/type="(?:date|time|datetime-local)"/);
    }
  });

  it("панель не выходит за края экрана 375 px", () => {
    const viewport = { width: 375, height: 812 };
    // Поле времени справа: календарь шире поля прижимается к правому краю с отступом.
    const right = placePanel(
      { top: 100, bottom: 144, left: 195, width: 160 },
      { width: 288, height: 340 },
      viewport,
      false,
    );
    expect(right.left).toBeGreaterThanOrEqual(8);
    expect(right.left + right.width).toBeLessThanOrEqual(375 - 8);
    // Внизу экрана — над полем.
    const low = placePanel(
      { top: 700, bottom: 744, left: 20, width: 160 },
      { width: 288, height: 340 },
      viewport,
      false,
    );
    expect(low.above).toBe(true);
    expect(low.top).toBeGreaterThanOrEqual(8);
    // Список по ширине поля, но не шире экрана.
    const wide = placePanel(
      { top: 100, bottom: 144, left: 0, width: 500 },
      { width: 200, height: 200 },
      viewport,
      true,
    );
    expect(wide.width).toBe(375 - 16);
  });

  it("дата показывается как дд.мм.гггг", () => {
    expect(formatPickerDate("2026-12-07")).toBe("07.12.2026");
    expect(formatPickerDate("")).toBe("");
  });

  it("минуты с шагом 5 и сохранённая минута вне шага", () => {
    expect(minuteOptions(undefined)).toHaveLength(12);
    expect(minuteOptions("07")).toContain("07");
    expect(minuteOptions("15")).toHaveLength(12);
  });

  it("шаблоны и кнопки — на языке сайта", () => {
    expect(ru.pickers.datePlaceholder).toBe("дд.мм.гггг");
    expect(en.pickers.datePlaceholder).toBe("dd.mm.yyyy");
    expect(ky.pickers.datePlaceholder).toBe("кк.аа.жжжж");
    expect([ru.pickers.today, en.pickers.today, ky.pickers.today]).toEqual([
      "Сегодня",
      "Today",
      "Бүгүн",
    ]);
    expect(ky.calendarPage.weekdays).toEqual(["Дш", "Шш", "Шр", "Бш", "Жм", "Иш", "Жк"]);
  });

  it("кыргызские подписи: ЖИ, «секундага чейинки», «бир алсыз критерий»", () => {
    const text = JSON.stringify(ky);
    expect(text).not.toMatch(/ИИ/);
    expect(ky.review.report.aiScore).toBe("ЖИ: {score}");
    expect(ky.review.report.measuredScore).toBe("өлчөндү: {score}");
    expect(ky.usage.lengthHint).toBe("{seconds} секундага чейинки роликтер");
    expect(ky.review.report.verdictLimited).toBe("бир алсыз критерий менен чектелген");
  });
});
