import { describe, expect, it } from "vitest";

import { isActivePath } from "@/lib/navigation";
import { usagePercent } from "@/lib/utils";

describe("usagePercent", () => {
  it("считает долю использованного лимита", () => {
    expect(usagePercent(15, 60)).toBe(25);
  });

  it("не выходит за пределы 0-100", () => {
    expect(usagePercent(500, 60)).toBe(100);
    expect(usagePercent(-5, 60)).toBe(0);
  });

  it("возвращает 0 при нулевом или некорректном лимите", () => {
    expect(usagePercent(10, 0)).toBe(0);
    expect(usagePercent(Number.NaN, 60)).toBe(0);
  });
});

describe("isActivePath", () => {
  it("активен для самого раздела и вложенных страниц", () => {
    expect(isActivePath("/projects", "/projects")).toBe(true);
    expect(isActivePath("/projects/123", "/projects")).toBe(true);
  });

  it("не активен для другого раздела с похожим началом", () => {
    expect(isActivePath("/projects-archive", "/projects")).toBe(false);
    expect(isActivePath("/home", "/projects")).toBe(false);
  });
});
