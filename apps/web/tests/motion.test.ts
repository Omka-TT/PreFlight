/**
 * Движение (решения владельца 26 и 29.11.2026): прозрачность и transform; наведение 150-300 мс,
 * появление до 500 мс, заполнение круга и полос и блик — 600-700 мс; бесконечные — только
 * индикаторы работы (полоса проверки, пунктир при перетаскивании); всё отключается при
 * prefers-reduced-motion.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { staggerStyle } from "@/lib/motion";
import { passwordStrength } from "@/lib/password";

const CSS = readFileSync(join(__dirname, "../app/globals.css"), "utf8");
const LONG = new Set(["ring-fill", "bar-fill", "shine", "hl-draw"]);
// wave — звуковая волна демо-плеера на лендинге (решение владельца 29.11.2026).
const INDICATORS = new Set(["scan", "dash", "breathe", "ping-soft", "wave"]);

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
  it("появление 150-500 мс, заполнение и блик 600-700 мс, бесконечные только у индикаторов", () => {
    const list = animations();
    expect(list.length).toBeGreaterThan(3);
    for (const [name, ms, rest] of list) {
      if (INDICATORS.has(name)) {
        expect(rest, name).toMatch(/infinite/);
        continue;
      }
      const [low, high] = LONG.has(name) ? [600, 700] : [150, 500];
      expect(ms, name).toBeGreaterThanOrEqual(low);
      expect(ms, name).toBeLessThanOrEqual(high);
      expect(rest, name).not.toMatch(/infinite/);
    }
  });

  it("кадры меняют только прозрачность и transform (круг балла — длину обводки)", () => {
    for (const [name] of animations()) {
      const props = [...keyframes(name).matchAll(/^\s*([a-z-]+):/gm)].map((m) => m[1]);
      // Исключения: круг балла — длина обводки, бегущий пунктир — положение фона, выделение
      // фразы тренера — ширина фона (transform не идёт по перенесённым строкам).
      const allowed =
        name === "ring-fill"
          ? ["stroke-dashoffset"]
          : name === "dash"
            ? ["background-position"]
            : name === "hl-draw"
              ? ["background-size"]
              : ["opacity", "transform"];
      for (const prop of props) expect(allowed, `${name}: ${prop}`).toContain(prop);
    }
  });

  it("«меньше движения» выключает анимации и переходы", () => {
    const reduced = CSS.slice(CSS.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(reduced).toContain("animation-duration: 0.01ms !important");
    expect(reduced).toContain("animation-iteration-count: 1 !important");
    expect(reduced).toContain("transition-duration: 0.01ms !important");
  });

  it("поочерёдное появление: шаг 60 мс, не больше восьми с задержкой", () => {
    expect(CSS).toContain("animation-delay: calc(min(var(--i, 0), 7) * 60ms)");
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

describe("framer-motion", () => {
  it("появление 0,4-0,5 с, каскад 0,05-0,1 с, «меньше движения» уважается", async () => {
    const { REVEAL_SECONDS, STAGGER_SECONDS } = await import("@/components/motion");
    expect(REVEAL_SECONDS).toBeGreaterThanOrEqual(0.4);
    expect(REVEAL_SECONDS).toBeLessThanOrEqual(0.5);
    expect(STAGGER_SECONDS).toBeGreaterThanOrEqual(0.05);
    expect(STAGGER_SECONDS).toBeLessThanOrEqual(0.1);
    const providers = readFileSync(join(__dirname, "../components/providers.tsx"), "utf8");
    expect(providers).toContain('<MotionConfig reducedMotion="user">');
  });
});
