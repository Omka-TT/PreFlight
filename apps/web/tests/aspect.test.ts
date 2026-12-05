/** Формат кадра в плеере отчёта: любой ролик — 9:16, 16:9, 4:3, 1:1 — вписывается целиком. */
import { describe, expect, it } from "vitest";

import { frameShape, initialRatio, ratioFromResolution } from "@/lib/aspect";

describe("формат кадра", () => {
  it("вид по отношению сторон, квадрат с допуском как на бэкенде", () => {
    expect(frameShape(9 / 16)).toBe("vertical");
    expect(frameShape(16 / 9)).toBe("horizontal");
    expect(frameShape(4 / 3)).toBe("horizontal");
    expect(frameShape(1)).toBe("square");
    expect(frameShape(1.08)).toBe("square");
    expect(frameShape(4 / 5)).toBe("vertical");
  });

  it("отношение берётся из измерения отчёта «ширина×высота», иначе вертикальное", () => {
    expect(ratioFromResolution("1920×1080, горизонтальный")).toBeCloseTo(16 / 9);
    expect(ratioFromResolution("1440x1080, horizontal")).toBeCloseTo(4 / 3);
    expect(ratioFromResolution("—")).toBeNull();
    expect(initialRatio([{ key: "resolution", value: "1080×1080, квадратный" }])).toBe(1);
    expect(initialRatio([])).toBeCloseTo(9 / 16);
  });
});
