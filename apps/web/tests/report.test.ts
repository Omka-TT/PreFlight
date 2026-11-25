import { describe, expect, it } from "vitest";

import type { AdviceItem, MainWeakness } from "@/lib/api-types";
import { orderedAdvice, sourceKind, splitTimecode } from "@/lib/report";
import { timelineMarkers } from "@/lib/review-query";

function advice(
  id: string,
  criterion: AdviceItem["criterion"],
  overrides: Partial<AdviceItem> = {},
): AdviceItem {
  return {
    id,
    criterion,
    title: id,
    text: "",
    evidence_sec: 1,
    impact: 1,
    source: "по оценке ИИ",
    ...overrides,
  };
}

const weakness: MainWeakness = {
  title: "Главная слабость",
  criterion: "cta",
  criterion_title: "Призыв",
  score: 10,
  text: "Призыв: 10 из 100.",
  evidence_sec: 53.2,
};

describe("порядок советов", () => {
  it("главная слабость первой, измеренная громкость последней, остальное как в отчёте", () => {
    const items = [
      advice("measured-loudness", "cta", { source: "измерено" }),
      advice("ai-hook", "hook"),
      advice("ai-pace", "pace"),
      advice("ai-cta", "cta"),
    ];
    const ids = orderedAdvice({ advice: items, main_weakness: weakness }).map((item) => item.id);
    expect(ids).toEqual(["ai-cta", "ai-hook", "ai-pace", "measured-loudness"]);
    expect(items[0]?.id).toBe("measured-loudness");
  });
});

describe("секунда в тексте совета", () => {
  it("находит свою секунду и не путает её с другой", () => {
    expect(splitTimecode("На 0:53 — Добавь призыв", 53.2)).toEqual({
      before: "На ",
      time: "0:53",
      after: " — Добавь призыв",
    });
    expect(splitTimecode("На 10:53 — Добавь", 53)).toBeNull();
    expect(splitTimecode("Без секунды", 53)).toBeNull();
    expect(splitTimecode("На 0:53", null)).toBeNull();
  });
});

describe("источник оценки", () => {
  it("знает четыре подписи бэкенда, незнакомая остаётся словами", () => {
    expect(sourceKind("измерено")).toBe("measured");
    expect(sourceKind("оценка")).toBe("estimate");
    expect(sourceKind("по оценке ИИ")).toBe("ai");
    expect(sourceKind("измерено + по оценке ИИ")).toBe("mixed");
    expect(sourceKind("новая подпись")).toBeNull();
  });
});

describe("отметки на ролике", () => {
  it("совет по главной слабости — одна отметка, а не две друг на друге", () => {
    const markers = timelineMarkers(
      [advice("ai-cta", "cta", { evidence_sec: 53.2 }), advice("ai-hook", "hook")],
      weakness,
      54,
    );
    expect(markers.map((marker) => [marker.id, marker.kind])).toEqual([
      ["ai-hook", "advice"],
      ["ai-cta", "weakness"],
    ]);
  });
});
