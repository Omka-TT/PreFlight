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
        used_today: 0,
        limit_today: 10,
        left_today: 10,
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
  const offer = {
    price: 140,
    currency: "USD",
    days: 365,
    reviews: 30,
    reviews_every_days: 30,
    max_video_sec: 180,
    coach_messages_per_day: 50,
    free_reviews: 3,
    free_max_video_sec: 90,
  };
  const access = { active: false, ends_at: null, reviews_left: 0, reviews_limit: 0 };
  const payment = {
    id: "11111111-1111-4111-8111-111111111111",
    payment_code: "PAY-7K2Q9M",
    amount: 140,
    currency: "USD",
    days: 365,
    reviews: 30,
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

  it("предложение из plans.yaml и кнопка «Оплатить»", async () => {
    const html = await page({ offer, access, payment: null });
    expect(html).toContain("Оплатить");
    expect(html).toContain("$140");
    expect(html).toContain("в год");
    expect(html).toContain("До 30 проверок роликов в месяц");
    expect(html).toContain("Ролики до 3 минут");
    expect(html).toContain("Без автопродления");
  });

  it("оплата: QR, сумма, код с подсказкой и «Я оплатил»", async () => {
    const html = await page({ offer, access, payment });
    expect(html).toContain('src="/images/qr-payment.png"');
    expect(html).toContain("PAY-7K2Q9M");
    expect(html).toContain("$140");
    expect(html).toContain("30 проверок каждый месяц");
    expect(html).toContain("Укажи этот код в комментарии к переводу или просто прикрепи чек.");
    expect(html).toContain("Я оплатил");
  });

  it("после отправки — экран ожидания", async () => {
    const html = await page({ offer, access, payment: { ...payment, submitted: true } });
    expect(html).toContain("Платёж отправлен на проверку");
    expect(html).toContain("Обычно это занимает 1–5 минут");
  });

  it("старый платёж в сомах показывается в сомах", async () => {
    const { formatMoney } = await import("@/lib/money");
    expect(formatMoney(1000, "KGS")).toMatch(/^1\s000 сом$/);
    expect(formatMoney(140, "USD")).toBe("$140");
  });
});
