import { describe, expect, it } from "vitest";

import { etaText } from "@/components/review/project-view";

describe("оценка оставшегося времени", () => {
  it("секунды округляются вверх до 5, минимум 5", () => {
    expect(etaText(1)).toBe("Осталось около 5 с");
    expect(etaText(42)).toBe("Осталось около 45 с");
    expect(etaText(119)).toBe("Осталось около 120 с");
  });

  it("от двух минут — минуты", () => {
    expect(etaText(150)).toBe("Осталось около 3 мин");
  });

  it("исчерпанная оценка — «почти готово»", () => {
    expect(etaText(0)).toBe("Почти готово, ещё немного");
  });
});
