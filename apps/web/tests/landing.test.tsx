/**
 * Лендинг для гостей: блоки, числа тарифов из API (config/plans.yaml) и запасной вид без них.
 */
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { PublicPlans } from "@/lib/api-types";
import { countRu, durationRu } from "@/lib/plural";

// Переключатель языка в шапке обновляет страницу роутером (без перезагрузки, 08.12.2026);
// в приложении роутер и QueryClient есть всегда (корневой layout).
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn(), push: vi.fn() }),
}));

function withProviders(node: ReactNode): ReactNode {
  return <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>;
}

const plans: PublicPlans = {
  price: 599,
  currency: "KGS",
  days: 30,
  paid_reviews: 30,
  paid_reviews_every_days: null,
  paid_max_video_sec: 180,
  paid_coach_messages: 50,
  free_reviews: 3,
  free_max_video_sec: 90,
  free_max_file_mb: 50,
  free_coach_messages: 10,
  offers: [
    {
      key: "creator",
      plan: "starter",
      price: 599,
      currency: "KGS",
      days: 30,
      reviews: 30,
      reviews_every_days: null,
      max_video_sec: 180,
      max_file_mb: 200,
      coach_messages: 50,
    },
    {
      key: "pro",
      plan: "pro",
      price: 999,
      currency: "KGS",
      days: 30,
      reviews: 60,
      reviews_every_days: null,
      max_video_sec: 180,
      max_file_mb: 200,
      coach_messages: 60,
    },
  ],
};

const units = {
  seconds: ["секунды", "секунд", "секунд"],
  minutes: ["минуты", "минут", "минут"],
};

describe("склонение", () => {
  it("числа и длина ролика", () => {
    expect(countRu(1, ["проверка", "проверки", "проверок"])).toBe("1 проверка");
    expect(countRu(3, ["проверка", "проверки", "проверок"])).toBe("3 проверки");
    expect(countRu(11, ["проверка", "проверки", "проверок"])).toBe("11 проверок");
    expect(countRu(21, ["сообщение", "сообщения", "сообщений"])).toBe("21 сообщение");
    expect(durationRu(90, units)).toBe("90 секунд");
    expect(durationRu(180, units)).toBe("3 минут");
    expect(durationRu(60, units)).toBe("1 минуты");
  });
});

describe("лендинг", () => {
  it("все блоки, честные формулировки и тарифы из API", async () => {
    const { Landing } = await import("@/components/landing/landing");
    const html = renderToStaticMarkup(withProviders(<Landing plans={plans} />));
    for (const id of ['id="how"', 'id="features"', 'id="pricing"']) {
      expect(html).toContain(id);
    }
    expect(html).toContain("Reels");
    expect(html).toContain("Пример отчёта");
    // Плеер: свой ролик из public/videos, а до его загрузки — сцена первого таймкода.
    expect(html).toContain("/videos/demo-reels.mp4");
    expect(html).toContain("Первая секунда: слабый вход без результата");
    expect(html).toContain("Всем привет, сегодня расскажу…");
    expect(html).toContain("Диагностика на основе анализа видео. Не гарантирует результат");
    expect(html).toContain("3 проверки бесплатно");
    // Три тарифа: Free, Creator (рекомендуемый), Pro; цены и лимиты — из API.
    for (const plan of ['data-plan="free"', 'data-plan="creator"', 'data-plan="pro"']) {
      expect(html).toContain(plan);
    }
    expect(html).toMatch(/599<span[^>]*>сом<\/span>/);
    expect(html).toMatch(/999<span[^>]*>сом<\/span>/);
    expect(html).toContain("за 30 дней");
    expect(html).toContain("Рекомендуем");
    expect(html).toContain("3 проверки за всё время");
    expect(html).toContain("30 проверок за 30 дней");
    expect(html).toContain("60 проверок за 30 дней");
    expect(html).toContain("Файлы до 50 МБ");
    expect(html).toContain("Файлы до 200 МБ");
    expect(html).toContain("Ролики до 3 минут");
    expect(html).toContain("ИИ-тренер — 10 сообщений в месяц");
    expect(html).toContain("ИИ-тренер — 50 сообщений за 30 дней");
    expect(html).toContain("ИИ-тренер — 60 сообщений за 30 дней");
    // Старых цен и дневных лимитов нет.
    expect(html).not.toContain("в день");
    expect(html).not.toMatch(/(?:399|699)<span/);
    expect(html).toContain("Приоритетная обработка в очереди");
    // Поддержка ещё не сделана — только в блоке «Скоро».
    expect(html).toMatch(/Скоро<\/p><ul[^>]*><li[^>]*>.*Приоритетная поддержка/);
    expect(html).not.toContain("удержан");
    expect(html).toContain("/login?mode=signup");
    expect(html).toContain("/legal/privacy");
    // Витрина возможностей (полировка 01.12.2026): продюсер, профиль канала, контент-план, языки.
    for (const title of ["AI-продюсер", "Профиль канала", "Контент-план", "Три языка"]) {
      expect(html).toContain(title);
    }
    expect(html).toContain("Новое");
    // Переключатель языка — своё меню, а не системный список.
    expect(html).toContain('aria-haspopup="listbox"');
    expect(html).not.toContain("<select");
    // Без обещаний прогноза.
    expect(html.toLowerCase()).not.toContain("вирал");
    expect(html).not.toContain("учится");
  });

  it("старый ответ API без лимита тренера — без «undefined»", async () => {
    const { landingPlans } = await import("@/components/landing/landing");
    const { planFeatures } = await import("@/components/pricing/plan-cards");
    const old = JSON.parse(
      JSON.stringify(plans).replaceAll('"coach_messages"', '"coach_per_day"'),
    ) as PublicPlans;
    for (const numbers of landingPlans(old)) {
      const { available } = planFeatures(numbers);
      expect(available.join(" ")).not.toContain("undefined");
    }
  });

  it("без ответа API — без чисел, но страница открывается", async () => {
    const { Landing } = await import("@/components/landing/landing");
    const html = renderToStaticMarkup(withProviders(<Landing plans={null} />));
    expect(html).toContain("Бесплатный старт · без привязки карты");
    expect(html).not.toContain("599");
    expect(html).not.toContain('data-plan="creator"');
  });
});
