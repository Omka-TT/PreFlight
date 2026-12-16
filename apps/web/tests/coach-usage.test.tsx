/** Счётчик сообщений тренера: использовано, лимит, дата обновления, кнопка «Оплатить». */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));

async function chat(usage: Record<string, unknown>): Promise<string> {
  const { CoachChat } = await import("@/components/coach/coach-chat");
  const client = new QueryClient();
  client.setQueryData(["coach-conversation", "general"], {
    items: [],
    usage: { unlimited: false, conversation_tokens: 0, conversation_limit: 1000, ...usage },
    greeting: "none",
  });
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <CoachChat projectId={null} />
    </QueryClientProvider>,
  );
}

describe("лимит тренера", () => {
  it("Free: 4 / 10 за месяц и дата обновления", async () => {
    const html = await chat({
      used: 4,
      limit: 10,
      left: 6,
      window: "month",
      resets_at: "2027-01-01T00:00:00Z",
    });
    expect(html).toContain("ИИ-тренер: 4 / 10 сообщений использовано · обновится 1 января");
    expect(html).not.toContain('href="/billing"');
  });

  it("Pro: 25 / 60 за период", async () => {
    const html = await chat({
      used: 25,
      limit: 60,
      left: 35,
      window: "period",
      resets_at: "2027-01-15T10:00:00Z",
    });
    expect(html).toContain("25 / 60 сообщений использовано · обновится 15 января");
  });

  it("лимит исчерпан: поле закрыто, понятный текст и переход на «Тариф»", async () => {
    const html = await chat({
      used: 50,
      limit: 50,
      left: 0,
      window: "period",
      resets_at: "2027-02-09T00:00:00Z",
    });
    expect(html).toContain("Сообщения тренеру закончились. Лимит обновится 9 февраля.");
    expect(html).toContain('href="/billing"');
    expect(html).toMatch(/<textarea[^>]*disabled/);
  });
});
