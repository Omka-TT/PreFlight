/**
 * Спринт 08.12.2026: смена языка без перезагрузки (файлы и формы не теряются), черновик
 * «Бренда», тексты ошибок по коду, окно на телефоне и календарь на телефоне.
 *
 * Окружение тестов — node: браузер (window, document, sessionStorage, matchMedia) заменяется
 * заглушками на время теста.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getMessages, setBrowserLocale, type Locale } from "@/lib/i18n";

const USER_ID = "11111111-1111-4111-8111-111111111111";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn(), push: vi.fn() }),
}));

type Browser = {
  reload: ReturnType<typeof vi.fn>;
  storage: Map<string, string>;
  document: { cookie: string; documentElement: { lang: string } };
};

/** Заглушка браузера: язык страницы, cookie, sessionStorage, ширина экрана. */
function stubBrowser({
  lang = "ru",
  narrow = false,
  storageFails = false,
}: { lang?: Locale; narrow?: boolean; storageFails?: boolean } = {}): Browser {
  const storage = new Map<string, string>();
  const reload = vi.fn();
  const document = { cookie: "", documentElement: { lang } };
  const sessionStorage = {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => {
      if (storageFails) throw new Error("QuotaExceededError");
      storage.set(key, value);
    },
    removeItem: (key: string) => void storage.delete(key),
    get length() {
      return storage.size;
    },
    key: (index: number) => [...storage.keys()][index] ?? null,
  };
  vi.stubGlobal("document", document);
  vi.stubGlobal("window", {
    location: { reload },
    sessionStorage,
    // framer-motion с window подписывается на изменение размера окна.
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    innerWidth: narrow ? 375 : 1440,
    innerHeight: 812,
    matchMedia: () => ({
      matches: narrow,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }),
  });
  setBrowserLocale(lang);
  return { reload, storage, document };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

function render(node: ReactNode, seed?: (client: QueryClient) => void): string {
  const client = new QueryClient();
  seed?.(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

describe("смена языка без перезагрузки", () => {
  it("cookie и язык страницы меняются, страница не перезагружается", async () => {
    const browser = stubBrowser({ lang: "ru" });
    const { chooseLocale } = await import("@/components/locale-switcher");

    await chooseLocale("en", false);

    expect(browser.reload).not.toHaveBeenCalled();
    expect(browser.document.cookie).toContain("locale=en");
    expect(browser.document.documentElement.lang).toBe("en");
    // Ленивый словарь сразу отдаёт строки нового языка.
    expect(getMessages().coach.retry).toBe(getMessages("en").coach.retry);

    await chooseLocale("ky", false);
    expect(getMessages().brandPage.save).toBe(getMessages("ky").brandPage.save);
  });

  it("запросы-записи и ссылка на видео не перезапрашиваются, остальные — да", async () => {
    stubBrowser();
    const { refetchOnLocaleChange } = await import("@/components/locale-switcher");
    expect(refetchOnLocaleChange({ meta: { keepOnLocaleChange: true } })).toBe(false);
    expect(refetchOnLocaleChange({ meta: undefined })).toBe(true);
    expect(refetchOnLocaleChange({ meta: {} })).toBe(true);
  });
});

describe("тексты ошибок по коду", () => {
  it.each(["ru", "en", "ky"] as const)(
    "тренер (%s): лимит, нет ответа, недоступен",
    async (locale) => {
      stubBrowser({ lang: locale });
      const { coachErrorText } = await import("@/lib/user-errors");
      const errors = getMessages(locale).coach.errors;
      const technical = "Модель gemini-3.6-flash: 503 UNAVAILABLE";
      expect(coachErrorText("rate_limited", technical)).toBe(errors.limit);
      expect(coachErrorText("quota_exceeded", technical)).toBe(errors.limit);
      expect(coachErrorText("invalid_response", technical)).toBe(errors.noAnswer);
      expect(coachErrorText("unavailable", technical)).toBe(errors.unavailable);
      expect(coachErrorText("configuration", technical)).toBe(errors.unavailable);
      expect(coachErrorText("interrupted", technical)).toBe(errors.interrupted);
      for (const text of Object.values(errors)) expect(text).not.toMatch(/gemini|claude|groq/i);
      // Срок ответа и внутренняя ошибка — свой (уже переведённый) текст сервера.
      expect(coachErrorText("timeout", "Тренер не успел")).toBe("Тренер не успел");
      expect(coachErrorText(undefined, "Сообщение сервера")).toBe("Сообщение сервера");
    },
  );

  it.each(["ru", "en", "ky"] as const)("проверка видео (%s): причины сбоя", async (locale) => {
    stubBrowser({ lang: locale });
    const { analysisFailure, isAnalysisFailReason } = await import("@/lib/user-errors");
    const reasons = getMessages(locale).review.failed.reasons;
    expect(isAnalysisFailReason("ai_unavailable")).toBe(true);
    expect(isAnalysisFailReason("overloaded")).toBe(false);
    expect(isAnalysisFailReason(null)).toBe(false);
    for (const reason of ["ai_unavailable", "ai_rate_limited", "analysis_failed"] as const) {
      expect(analysisFailure(reason)).toEqual(reasons[reason]);
      expect(reasons[reason].title).toBeTruthy();
      expect(reasons[reason].text).toBeTruthy();
    }
    // Тексты на разных языках разные — перевод есть.
    expect(getMessages("en").review.failed.reasons.ai_unavailable.title).not.toBe(
      getMessages("ru").review.failed.reasons.ai_unavailable.title,
    );
  });
});

describe("черновик формы", () => {
  it("сохраняется, читается и стирается; хранилище с ошибкой не ломает форму", async () => {
    const browser = stubBrowser();
    const { clearDraft, readDraft, writeDraft } = await import("@/lib/form-draft");
    const parse = (value: unknown) => (typeof value === "object" ? value : null);

    writeDraft("brand:u", { niche: "food" });
    expect(readDraft("brand:u", parse)).toEqual({ niche: "food" });
    clearDraft("brand:u");
    expect(readDraft("brand:u", parse)).toBeNull();

    browser.storage.set("preflight:draft:broken", "{not json");
    expect(readDraft("broken", parse)).toBeNull();

    stubBrowser({ storageFails: true });
    expect(() => writeDraft("brand:u", { niche: "food" })).not.toThrow();
  });

  it("выход и «Удалить все мои данные» стирают все черновики, чужие ключи не трогают", async () => {
    const browser = stubBrowser();
    const { clearAllDrafts, writeDraft } = await import("@/lib/form-draft");
    writeDraft("brand:a", { audience: "Студенты" });
    writeDraft("brand:b", { audience: "Школьники" });
    browser.storage.set("other-app", "keep");
    clearAllDrafts();
    expect([...browser.storage.keys()]).toEqual(["other-app"]);
  });

  it("черновик «Бренда» проверяется: чужие значения отбрасываются", async () => {
    const { parseBrandDraft, sameBrand } = await import("@/components/brand/brand-form");
    const draft = parseBrandDraft({
      niche: "food",
      niche_details: "x".repeat(500),
      audience: 42,
      tone: "hacker",
      tone_details: "просто",
      goal: "sales",
      platforms: ["tiktok", "myspace", "youtube_shorts"],
    });
    expect(draft).toEqual({
      niche: "food",
      niche_details: "x".repeat(200),
      audience: "",
      tone: null,
      tone_details: "просто",
      goal: "sales",
      platforms: ["tiktok", "youtube_shorts"],
    });
    expect(parseBrandDraft(null)).toBeNull();
    expect(parseBrandDraft("строка")).toBeNull();
    if (!draft) throw new Error("нет черновика");
    expect(sameBrand(draft, { ...draft, platforms: ["youtube_shorts", "tiktok"] })).toBe(true);
    expect(sameBrand(draft, { ...draft, goal: "reach" })).toBe(false);
  });

  it("«Бренд»: несохранённый черновик виден в форме и помечен", async () => {
    const browser = stubBrowser({ lang: "ru" });
    const { UserProvider } = await import("@/components/shell/user-context");
    const { BrandForm, BRAND_QUERY_KEY } = await import("@/components/brand/brand-form");
    const saved = {
      niche: "education",
      niche_details: "",
      audience: "Школьники",
      tone: null,
      tone_details: "",
      goal: null,
      platforms: [],
      filled: true,
    };
    const screen = () =>
      render(
        <UserProvider userId={USER_ID}>
          <BrandForm />
        </UserProvider>,
        (client) => client.setQueryData([BRAND_QUERY_KEY, USER_ID], saved),
      );

    const clean = screen();
    expect(clean).toContain("Все изменения сохранены");
    expect(clean).toContain("Школьники");

    browser.storage.set(
      `preflight:draft:brand:${USER_ID}`,
      JSON.stringify({ ...saved, audience: "Студенты 18-24", goal: "sales" }),
    );
    const dirty = screen();
    expect(dirty).toContain("Есть несохранённые изменения");
    expect(dirty).toContain("Студенты 18-24");
  });
});

describe("окно на телефоне", () => {
  function dialogTag(html: string): string {
    return html.match(/<div[^>]*role="dialog"[^>]*>/)?.[0] ?? "";
  }

  it("нижний лист на узком экране видим с первой отрисовки (не opacity:0)", async () => {
    stubBrowser({ narrow: true });
    const { Modal } = await import("@/components/ui/modal");
    const html = renderToStaticMarkup(
      <Modal sheet labelledBy="t" onClose={() => undefined}>
        <h2 id="t">Запланировать</h2>
      </Modal>,
    );
    const tag = dialogTag(html);
    expect(tag).toContain("translateY(100%)");
    expect(tag).not.toMatch(/opacity:\s*0[;"]/);
  });

  it("на широком экране окно проявляется из прозрачности", async () => {
    stubBrowser({ narrow: false });
    const { Modal } = await import("@/components/ui/modal");
    const html = renderToStaticMarkup(
      <Modal sheet labelledBy="t" onClose={() => undefined}>
        <h2 id="t">Запланировать</h2>
      </Modal>,
    );
    expect(dialogTag(html)).toMatch(/opacity:\s*0[;"]/);
    expect(dialogTag(html)).toContain('tabindex="-1"');
  });
});

describe("календарь на телефоне", () => {
  async function calendar(items: unknown[]): Promise<string> {
    const { UserProvider } = await import("@/components/shell/user-context");
    const { CalendarView } = await import("@/components/calendar/calendar-view");
    const { gridRange, isoDate, startOfMonth } = await import("@/lib/calendar");
    const range = gridRange(startOfMonth(new Date()));
    return render(
      <UserProvider userId={USER_ID}>
        <CalendarView />
      </UserProvider>,
      (client) => {
        client.setQueryData(["calendar", USER_ID, range.from, range.to], { items });
        client.setQueryData(["calendar", USER_ID, "week", isoDate(new Date())], []);
      },
    );
  }

  function mobile(html: string): string {
    const start = html.indexOf('data-testid="calendar-mobile"');
    expect(start).toBeGreaterThan(-1);
    return html.slice(start);
  }

  it("пустой месяц — всё равно сетка дней, сегодня выбрано, подсказка про день", async () => {
    const html = mobile(await calendar([]));
    const days = html.match(/aria-pressed="(true|false)"/g) ?? [];
    expect(days.length).toBeGreaterThanOrEqual(28);
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
    expect(html).toContain("В этот день ничего не запланировано");
    expect(html).toContain("Пн");
  });

  it("публикация на сегодня видна под сеткой", async () => {
    const { isoDate } = await import("@/lib/calendar");
    const html = mobile(
      await calendar([
        {
          id: "22222222-2222-4222-8222-222222222222",
          project_id: null,
          title: "Идея про хук",
          note: "",
          platform: "tiktok",
          planned_date: isoDate(new Date()),
          planned_time: "18:00:00",
          status: "planned",
          project: null,
        },
      ]),
    );
    expect(html).toContain("Идея про хук");
    expect(html).not.toContain("В этот день ничего не запланировано");
  });
});
