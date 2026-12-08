import { describe, expect, it } from "vitest";

import { readMeta, segmentMessage } from "@/lib/coach-format";

describe("разметка ответа тренера", () => {
  it("делает кнопками только проверенные тайм-коды и советы", () => {
    const segments = segmentMessage(
      "На 0:01 покажи результат [совет:ai-hook], а на 0:40 и [совет:ai-magic] — нет. Формат 9:16.",
      [1],
      ["ai-hook"],
    );

    expect(segments).toEqual([
      { kind: "text", text: "На " },
      { kind: "timecode", text: "0:01", seconds: 1 },
      { kind: "text", text: " покажи результат, " },
      { kind: "advice", adviceId: "ai-hook" },
      { kind: "text", text: " а на 0:40 и  — нет. Формат 9:16." },
    ]);
  });

  it("читает только ожидаемые поля meta", () => {
    expect(
      readMeta({ timecodes: [1, "x"], advice_ids: ["ai-hook", 5], replaced: true, actions: "нет" }),
    ).toEqual({
      kind: undefined,
      timecodes: [1],
      adviceIds: ["ai-hook"],
      actions: [],
      replaced: true,
      status: undefined,
      liteModel: false,
    });
  });

  it("отмечает подмену основной модели облегчённой", () => {
    expect(readMeta({ lite_substitute: "gemini-3.5-flash-lite" }).liteModel).toBe(true);
    // Прежняя отметка ставилась каждому ответу lite: по ней пометка не показывается.
    expect(readMeta({ lite_model: "gemini-3.5-flash-lite" }).liteModel).toBe(false);
  });

  it("значок совета стоит после знака препинания и в старых ответах", () => {
    const segments = segmentMessage("Добавь призыв в конце ролика [совет:ai-cta].", [], ["ai-cta"]);
    expect(segments).toEqual([
      { kind: "text", text: "Добавь призыв в конце ролика. " },
      { kind: "advice", adviceId: "ai-cta" },
    ]);
  });
});
