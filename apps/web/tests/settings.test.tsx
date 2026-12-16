/** Настройки (удаление данных) и черновики условий и политики. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { UserProvider } from "@/components/shell/user-context";
import { getMessages } from "@/lib/i18n";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));
// Серверная страница читает язык из cookie запроса: в тесте — русский.
vi.mock("@/lib/locale-server", async () => {
  const { getMessages: messagesOf } = await import("@/lib/i18n");
  return { getServerMessages: async () => messagesOf("ru"), getRequestLocale: async () => "ru" };
});

function render(node: ReactNode): string {
  const client = new QueryClient();
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <UserProvider userId="11111111-1111-4111-8111-111111111111">{node}</UserProvider>
    </QueryClientProvider>,
  );
}

describe("удаление данных", () => {
  it("кнопка на странице настроек, ссылки на документы", async () => {
    const { default: SettingsPage } = await import("@/app/(app)/settings/page");
    const html = render(await SettingsPage());
    expect(html).toContain("Удалить все мои данные");
    expect(html).toContain('href="/legal/terms"');
    expect(html).toContain('href="/legal/privacy"');
    expect(html).toContain("Как к тебе обращаться?");
  });
});

describe("имя и статус тарифа", () => {
  it("имя вместо почты, без имени — почта; Pro только при оплаченном периоде", async () => {
    const { PlanBadge, shownName } = await import("@/components/shell/plan-badge");
    expect(shownName({ display_name: "Азамат", email: "a@example.com" })).toBe("Азамат");
    expect(shownName({ display_name: "  ", email: "a@example.com" })).toBe("a@example.com");
    expect(shownName({ display_name: null, email: null })).toBe("");
    expect(render(<PlanBadge pro />)).toContain(">Pro<");
    expect(render(<PlanBadge pro />)).toContain("cta");
    expect(render(<PlanBadge pro={false} />)).toContain(">Free<");
    expect(render(<PlanBadge pro plan="starter" />)).toContain(">Creator<");
    expect(render(<PlanBadge pro plan="pro" />)).toContain(">Pro<");
  });
});

describe("условия и политика", () => {
  it("помечены как черновик, без обещаний результата, с подстановкой продавца", async () => {
    const { LegalPage } = await import("@/components/legal-page");
    const legal = getMessages().legal;
    const terms = render(<LegalPage text={legal} document={legal.terms} />);
    expect(terms).toContain("Черновик");
    expect(terms).toContain("не гарантируют просмотры");
    expect(terms).not.toContain("{seller}");
    const privacy = render(<LegalPage text={legal} document={legal.privacy} />);
    // Обязательства из CLAUDE.md: обработчики, обложки, оплаты без привязки, удаление.
    for (const fragment of [
      "Workers AI",
      "Gemini",
      "кадр-обложка",
      "без привязки к аккаунту",
      "Удалить все мои данные",
    ]) {
      expect(privacy).toContain(fragment);
    }
  });

  it("на английском и кыргызском — переведённый текст без плашки «только на русском»", async () => {
    const { LegalPage } = await import("@/components/legal-page");
    const en = getMessages("en").legal;
    const enTerms = render(<LegalPage text={en} document={en.terms} />);
    expect(enTerms).toContain("Terms of Service");
    expect(enTerms).toContain("do not guarantee views");
    expect(enTerms).toContain("Draft");
    expect(enTerms).not.toContain("Условия использования");
    const ky = getMessages("ky").legal;
    const kyPrivacy = render(<LegalPage text={ky} document={ky.privacy} />);
    expect(kyPrivacy).toContain("Купуялык саясаты");
    expect(kyPrivacy).toContain("Ирландия, eu-west-1");
    expect(kyPrivacy).not.toContain("Политика конфиденциальности");
  });
});

describe("тренер", () => {
  it("пустой общий чат: приветствие и четыре карточки-подсказки", async () => {
    const { CoachChat } = await import("@/components/coach/coach-chat");
    const client = new QueryClient();
    client.setQueryData(["coach-conversation", "general"], {
      items: [],
      usage: {
        used: 0,
        limit: 10,
        left: 10,
        window: "month",
        resets_at: "2027-01-01T00:00:00Z",
        unlimited: false,
        conversation_tokens: 0,
        conversation_limit: 1000,
      },
      greeting: "none",
    });
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <CoachChat projectId={null} />
      </QueryClientProvider>,
    );
    expect(html).toContain("Твой персональный AI-продюсер");
    for (const prompt of getMessages().coach.welcome.prompts) expect(html).toContain(prompt);
  });
});

describe("плашки режима разработки", () => {
  it("скрыты, пока не включена NEXT_PUBLIC_SHOW_DEV_BADGES", async () => {
    const { showDevBadges } = await import("@/lib/dev-badges");
    const before = process.env.NEXT_PUBLIC_SHOW_DEV_BADGES;
    delete process.env.NEXT_PUBLIC_SHOW_DEV_BADGES;
    expect(showDevBadges()).toBe(false);
    process.env.NEXT_PUBLIC_SHOW_DEV_BADGES = "true";
    expect(showDevBadges()).toBe(true);
    if (before === undefined) delete process.env.NEXT_PUBLIC_SHOW_DEV_BADGES;
    else process.env.NEXT_PUBLIC_SHOW_DEV_BADGES = before;
  });
});

describe("тариф и оплата", () => {
  const common = {
    currency: "KGS",
    days: 30,
    reviews_every_days: null,
    max_video_sec: 180,
    free_reviews: 3,
    free_max_video_sec: 90,
    max_file_mb: 200,
    free_max_file_mb: 50,
    free_coach_messages: 10,
  };
  const offer = {
    ...common,
    key: "creator",
    plan: "starter",
    price: 599,
    reviews: 30,
    coach_messages: 50,
  };
  const pro = {
    ...common,
    key: "pro",
    plan: "pro",
    price: 999,
    reviews: 60,
    coach_messages: 60,
  };
  const offers = [offer, pro];
  const access = { active: false, ends_at: null, reviews_left: 0, reviews_limit: 0, plan: null };
  const payment = {
    id: "11111111-1111-4111-8111-111111111111",
    payment_code: "PAY-7K2Q9M",
    amount: 999,
    currency: "KGS",
    days: 30,
    reviews: 60,
    plan: "pro",
    status: "pending" as const,
    submitted: false,
    has_receipt: false,
    created_at: "2026-11-29T12:00:00Z",
    decided_at: null,
  };

  async function page(data: object): Promise<string> {
    const { BillingView, BILLING_QUERY_KEY } = await import("@/components/billing/billing-view");
    const client = new QueryClient();
    client.setQueryData([BILLING_QUERY_KEY], data);
    return renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <BillingView />
      </QueryClientProvider>,
    );
  }

  it("три тарифа из plans.yaml, Free — текущий, кнопки выбора", async () => {
    const html = await page({ offer, offers, access, payment: null });
    expect(html).toContain('data-plan="free"');
    expect(html).toMatch(/599<span[^>]*>сом<\/span>/);
    expect(html).toMatch(/999<span[^>]*>сом<\/span>/);
    expect(html).toContain("Твой тариф");
    expect(html).toContain("Выбрать Creator");
    expect(html).toContain("Выбрать Pro");
    expect(html).toContain("60 проверок за 30 дней");
    expect(html).toContain("ИИ-тренер — 10 сообщений в месяц");
    expect(html).toContain("ИИ-тренер — 60 сообщений за 30 дней");
    expect(html).toContain("Файлы до 200 МБ");
    expect(html).toContain("Без автопродления");
  });

  it("действует Creator: «Продлить Creator» и «Перейти на Pro»", async () => {
    const active = {
      active: true,
      ends_at: "2026-12-30T00:00:00Z",
      reviews_left: 12,
      reviews_limit: 30,
      plan: "starter",
    };
    const html = await page({ offer, offers, access: active, payment: null });
    expect(html).toContain("Сейчас действует Creator");
    expect(html).toContain("осталось проверок: 12 из 30");
    expect(html).toContain("Продлить Creator");
    expect(html).toContain("Перейти на Pro");
  });

  it("неотправленный платёж: кнопка «Продолжить оплату» у его тарифа", async () => {
    const html = await page({ offer, offers, access, payment });
    expect(html).toContain("Продолжить оплату");
    expect(html).toContain("Выбрать Creator");
  });

  it("после отправки — экран ожидания", async () => {
    const html = await page({ offer, offers, access, payment: { ...payment, submitted: true } });
    expect(html).toContain("Платёж отправлен на проверку");
    expect(html).toContain("Обычно это занимает 1–5 минут");
  });

  it("старый платёж в сомах показывается в сомах", async () => {
    const { formatMoney } = await import("@/lib/money");
    expect(formatMoney(1000, "KGS")).toMatch(/^1\s000 сом$/);
    expect(formatMoney(140, "USD")).toBe("$140");
  });
});
