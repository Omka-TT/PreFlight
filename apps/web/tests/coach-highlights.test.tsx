/**
 * Выделения в ответе тренера (==фраза==, ==!главная мысль==): разбор без HTML, стили по
 * смыслу, не больше трёх, прорисовка один раз только у свежего ответа.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import {
  isFreshAnswer,
  markFreshAnswer,
  parseHighlights,
  stripHighlights,
} from "@/lib/coach-highlights";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn(), push: vi.fn() }),
}));

describe("разбор выделений", () => {
  it("маркер в абзаце, градиент в пункте списка, один акцент", () => {
    const parts = parseHighlights(
      "Начни с ==результата в кадре==.\n1) На 0:05 ==смени план== и ==!покажи итог==, потом ==!второй акцент==.",
    );
    const marks = parts.filter((part) => part.kind === "highlight");
    expect(marks.map((part) => [part.text, part.style])).toEqual([
      ["результата в кадре", "marker"],
      ["смени план", "gradient"],
      ["покажи итог", "accent"],
    ]);
    // Четвёртое выделение — обычный текст, без меток.
    expect(parts.at(-1)).toEqual({ kind: "plain", text: ", потом второй акцент." });
  });

  it("незакрытые метки и поток: только текст", () => {
    expect(parseHighlights("Сделай ==короче")).toEqual([{ kind: "plain", text: "Сделай короче" }]);
    expect(stripHighlights("Главное — ==!покажи ит")).toBe("Главное — покажи ит");
    expect(stripHighlights("Главное — =")).toBe("Главное — ");
    expect(parseHighlights("а ==б== в", { streaming: true })).toEqual([
      { kind: "plain", text: "а б в" },
    ]);
  });

  it("HTML из ответа остаётся текстом", () => {
    const parts = parseHighlights("==<img src onerror>== и <b>жирный</b>");
    expect(parts[0]).toMatchObject({ kind: "highlight", text: "<img src onerror>" });
    expect(parts[1]).toEqual({ kind: "plain", text: " и <b>жирный</b>" });
  });

  it("свежесть ответа: прорисовка в первые секунды, потом — сразу целиком", () => {
    markFreshAnswer("m1", 1_000);
    expect(isFreshAnswer("m1", 2_000)).toBe(true);
    expect(isFreshAnswer("m1", 9_000)).toBe(false);
    expect(isFreshAnswer("other", 2_000)).toBe(false);
  });
});

describe("ответ тренера на экране", () => {
  async function render(content: string, fresh: boolean): Promise<string> {
    const { CoachChat } = await import("@/components/coach/coach-chat");
    const id = fresh ? "fresh-1" : "old-1";
    if (fresh) markFreshAnswer(id);
    const client = new QueryClient();
    client.setQueryData(["coach-conversation", "general"], {
      items: [
        {
          id,
          role: "assistant",
          content,
          meta: {},
          created_at: "2026-12-15T10:00:00Z",
        },
      ],
      usage: {
        used: 1,
        limit: 10,
        left: 9,
        window: "month",
        resets_at: "2027-01-01T00:00:00Z",
        unlimited: false,
        conversation_tokens: 0,
        conversation_limit: 1000,
      },
      greeting: "none",
    });
    return renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <CoachChat projectId={null} />
      </QueryClientProvider>,
    );
  }

  it("выделения — span со стилем, текст экранирован, история без прорисовки", async () => {
    const html = await render("Совет: ==!начни с итога== <script>x</script>.", false);
    expect(html).toContain('data-highlight="accent"');
    expect(html).toContain("hl hl-accent");
    expect(html).not.toContain("hl-draw");
    expect(html).not.toContain("==");
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
  });

  it("свежий ответ прорисовывается с задержкой по номеру", async () => {
    const html = await render("Первое ==раз== и ==два==.", true);
    expect(html.match(/hl-draw/g)).toHaveLength(2);
    expect(html).toContain("--i:1");
  });

  it("стили: только токены, прорисовка выключена при «меньше движения»", () => {
    const css = readFileSync(join(__dirname, "../app/globals.css"), "utf8");
    for (const name of ["hl-marker", "hl-gradient", "hl-accent", "hl-draw"]) {
      expect(css).toContain(`@utility ${name} {`);
    }
    const reduced = css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"));
    expect(reduced).toMatch(/\.hl-draw \{\s*animation: none !important;/);
    expect(css).toContain("box-decoration-break: slice");
  });
});
