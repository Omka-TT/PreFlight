/**
 * Движение тихое (решение владельца 26.11.2026): только прозрачность и transform, 150-300 мс,
 * без бесконечных циклов; заполнение круга и полос — 600-700 мс; всё отключается при
 * prefers-reduced-motion.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { staggerStyle } from "@/lib/motion";
import { passwordStrength } from "@/lib/password";

const CSS = readFileSync(join(__dirname, "../app/globals.css"), "utf8");
const FILL = new Set(["ring-fill", "bar-fill"]);

function animations(): [string, number, string][] {
  return [...CSS.matchAll(/--animate-([\w-]+):\s*([\w-]+)\s+(\d+)ms([^;]*);/g)].map((m) => [
    m[2] ?? "",
    Number(m[3]),
    m[4] ?? "",
  ]);
}

function keyframes(name: string): string {
  const start = CSS.indexOf(`@keyframes ${name} {`);
  expect(start, `нет @keyframes ${name}`).toBeGreaterThanOrEqual(0);
  let depth = 0;
  for (let at = CSS.indexOf("{", start); at < CSS.length; at += 1) {
    if (CSS[at] === "{") depth += 1;
    if (CSS[at] === "}") depth -= 1;
    if (depth === 0) return CSS.slice(start, at);
  }
  return "";
}

describe("анимации", () => {
  it("длительность 150-300 мс, заполнение круга и полос — 600-700 мс, без бесконечных", () => {
    const list = animations();
    expect(list.length).toBeGreaterThan(3);
    for (const [name, ms, rest] of list) {
      const [low, high] = FILL.has(name) ? [600, 700] : [150, 300];
      expect(ms, name).toBeGreaterThanOrEqual(low);
      expect(ms, name).toBeLessThanOrEqual(high);
      expect(rest, name).not.toMatch(/infinite/);
    }
  });

  it("кадры меняют только прозрачность и transform (круг балла — длину обводки)", () => {
    for (const [name] of animations()) {
      const props = [...keyframes(name).matchAll(/^\s*([a-z-]+):/gm)].map((m) => m[1]);
      const allowed = name === "ring-fill" ? ["stroke-dashoffset"] : ["opacity", "transform"];
      for (const prop of props) expect(allowed, `${name}: ${prop}`).toContain(prop);
    }
  });

  it("«меньше движения» выключает анимации, переходы и смену темы", () => {
    const reduced = CSS.slice(CSS.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(reduced).toContain("animation-duration: 0.01ms !important");
    expect(reduced).toContain("animation-iteration-count: 1 !important");
    expect(reduced).toContain("transition-duration: 0.01ms !important");
    expect(reduced).toMatch(/::view-transition-new\(\*\)[\s\S]*animation: none !important/);
  });

  it("поочерёдное появление: шаг 40 мс, не больше восьми с задержкой", () => {
    expect(CSS).toContain("animation-delay: calc(min(var(--i, 0), 7) * 40ms)");
    expect(staggerStyle(3)).toEqual({ "--i": 3 });
    expect(staggerStyle(30)).toEqual({ "--i": 7 });
  });
});

describe("надёжность пароля", () => {
  it("уровни и подсказки", () => {
    expect(passwordStrength("")).toEqual({ level: 0, missing: [] });
    expect(passwordStrength("abc").level).toBe(1);
    const plain = passwordStrength("password");
    expect(plain.level).toBe(1);
    expect(plain.missing).toEqual(["digit", "case", "symbol", "longer"]);
    expect(passwordStrength("password1").level).toBe(2);
    expect(passwordStrength("Password1").level).toBe(3);
    expect(passwordStrength("Password1!").level).toBe(4);
    expect(passwordStrength("Пароль-надёжный-2026").missing).toEqual([]);
  });
});
