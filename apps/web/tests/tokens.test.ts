/**
 * Цвета — только через токены app/globals.css, тема одна (светлая), а пары «текст — фон»
 * читаются (контраст WCAG AA, 4.5).
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const ROOT = join(__dirname, "..");
const CSS = readFileSync(join(ROOT, "app/globals.css"), "utf8");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

const FORBIDDEN: readonly (readonly [string, RegExp])[] = [
  ["цвет в коде", /#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?\b|\b(?:rgb|rgba|hsl|oklch)\(/],
  [
    "палитра Tailwind вместо токена",
    /\b(?:bg|text|border|ring|from|to|fill|stroke)-(?:white|black|(?:gray|slate|zinc|red|orange|amber|yellow|green|emerald|blue|indigo|violet|purple|pink)-\d{2,3})\b/,
  ],
  // Тёмная тема — только токенами в .dark, без вариантов dark: в компонентах.
  ["вариант dark: в компоненте", /\bdark:/],
];

describe("цвета через токены", () => {
  for (const [name, pattern] of FORBIDDEN) {
    it(`нет: ${name}`, () => {
      const found = ["app", "components", "lib"]
        .flatMap((dir) => files(join(ROOT, dir)))
        .filter((path) => pattern.test(readFileSync(path, "utf8")))
        .map((path) => path.slice(ROOT.length));
      expect(found).toEqual([]);
    });
  }

  it("фиолетового градиента в стилях нет", () => {
    expect(CSS).not.toMatch(/accent-from|accent-to/);
  });

  it("у тёмной темы тот же набор цветовых токенов, что у светлой", () => {
    const names = (block: string) => [...block.matchAll(/--([\w-]+):/g)].map((m) => m[1]).sort();
    expect(names(themeBlock("dark"))).toEqual(names(themeBlock("light")));
  });

  it("при «меньше движения» анимации не повторяются", () => {
    const reduced = CSS.slice(CSS.indexOf("prefers-reduced-motion"));
    expect(reduced).toContain("animation-iteration-count: 1 !important");
  });
});

type Theme = "light" | "dark";
const THEMES: readonly Theme[] = ["light", "dark"];

function themeBlock(theme: Theme): string {
  const start = CSS.indexOf(theme === "light" ? ":root {" : ".dark {");
  if (start < 0) throw new Error(`Нет блока темы ${theme}`);
  return CSS.slice(start, CSS.indexOf("\n}", start));
}

function token(name: string, theme: Theme = "light"): string {
  const match = new RegExp(`--${name}:\\s*(#[0-9a-f]{6});`).exec(themeBlock(theme));
  if (!match?.[1]) throw new Error(`Нет токена --${name} (${theme})`);
  return match[1];
}

function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
    const value = parseInt(hex.slice(at, at + 2), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [light = 0, dark = 0] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

describe("контраст текста", () => {
  const pairs: readonly (readonly [string, string])[] = [
    ...["background", "card", "sidebar", "muted"].flatMap((surface) =>
      ["foreground", "muted-foreground", "warning", "danger"].map(
        (text) => [text, surface] as const,
      ),
    ),
    ["success", "background"],
    ["primary", "background"],
    ["primary", "primary-soft"],
    ["primary-hover", "primary-soft-hover"],
    ["primary-foreground", "primary"],
    ["primary-foreground", "primary-hover"],
  ];
  for (const theme of THEMES) {
    for (const [text, surface] of pairs) {
      it(`${theme}: ${text} на ${surface}`, () => {
        expect(contrast(token(text, theme), token(surface, theme))).toBeGreaterThanOrEqual(4.5);
      });
    }
  }
});

describe("появление страницы", () => {
  it("анимации без fill-mode: иначе диалоги уходят под верхнюю панель", () => {
    const lines = CSS.split("\n").filter((line) => line.includes("--animate-"));
    expect(lines.length).toBeGreaterThan(0);
    for (const line of lines) expect(line).not.toMatch(/\b(both|forwards|backwards)\b/);
  });
});

describe("подпись на обложке проекта", () => {
  // Название и дата — белым по затемнению (from-video/90 via-video/70); под ним может быть
  // любой кадр. Худший случай — белый кадр там, где затемнение слабее всего (70 %).
  it("белый текст читается на затемнении поверх белого кадра", () => {
    const card = readFileSync(join(ROOT, "components/projects/project-card.tsx"), "utf8");
    const weakest = Math.min(
      ...[...card.matchAll(/(?:from|via)-video\/(\d+)/g)].map((match) => Number(match[1]) / 100),
    );
    expect(weakest).toBeGreaterThanOrEqual(0.7);
    for (const theme of THEMES) {
      const video = token("video", theme);
      const blended =
        "#" +
        [1, 3, 5]
          .map((at) => {
            const channel = parseInt(video.slice(at, at + 2), 16);
            return Math.round(channel * weakest + 255 * (1 - weakest))
              .toString(16)
              .padStart(2, "0");
          })
          .join("");
      expect(contrast(token("on-video", theme), blended)).toBeGreaterThanOrEqual(4.5);
    }
  });
});
