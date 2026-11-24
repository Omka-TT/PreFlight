import { describe, expect, it } from "vitest";

import { etaText } from "@/components/review/project-view";

describe("оценка оставшегося времени", () => {
  it("до 45 секунд — секунды шагом 10, минимум 10", () => {
    expect(etaText(1)).toBe("Осталось около 10 секунд");
    expect(etaText(34)).toBe("Осталось около 30 секунд");
    expect(etaText(45)).toBe("Осталось около 50 секунд");
  });

  it("до полутора минут — «около минуты», дальше целые минуты", () => {
    expect(etaText(60)).toBe("Осталось около минуты");
    expect(etaText(107)).toBe("Осталось около 2 минут");
    expect(etaText(170)).toBe("Осталось около 3 минут");
  });

  it("исчерпанная оценка — «почти готово»", () => {
    expect(etaText(0)).toBe("Почти готово, ещё немного");
  });
});
