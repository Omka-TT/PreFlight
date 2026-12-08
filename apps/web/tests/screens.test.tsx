/**
 * Экраны загружаются и рендерятся на тестовых данных (react-dom/server), а не только
 * проходят проверку типов. Так ловится ошибка, которую раньше видели только в браузере:
 * обращение к разделу словаря, которого нет (TypeError при загрузке модуля или рендере).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import * as calendarLib from "@/lib/calendar";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type {
  Accuracy,
  Compare,
  PublicReport as PublicReportData,
  ReportResponse,
  ResultList,
  ReviewReport,
  ShareList,
  Version,
} from "@/lib/api-types";
import { REPORT_QUERY_KEY } from "@/lib/review-query";

const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const VIDEO_1 = "22222222-2222-4222-8222-222222222222";
const VIDEO_2 = "33333333-3333-4333-8333-333333333333";
const REPORT_ID = "44444444-4444-4444-8444-444444444444";
const NOW = "2026-11-23T10:00:00Z";

const report: ReviewReport = {
  score: 58,
  verdict: "low",
  verdict_title: "Низкий потенциал",
  verdict_note: null,
  main_weakness: {
    title: "Главная слабость",
    criterion: "hook",
    criterion_title: "Хук",
    score: 25,
    text: "Хук: 25 из 100.",
    evidence_sec: 1,
  },
  disclaimer: "Диагностика на основе анализа видео. Не гарантирует результат",
  calibrated: false,
  calibration_note: "Не откалибровано: веса экспертные",
  subscores: [{ key: "hook", title: "Хук", score: 30, note: null }],
  criteria: [
    {
      key: "hook",
      title: "Хук",
      score: 25,
      source: "по оценке ИИ",
      measured_score: null,
      ai_score: 25,
      reason: "Первые секунды без действия",
      evidence_sec: 1,
      fix: "",
      labels: [],
    },
  ],
  advice: [
    {
      id: "ai-hook",
      criterion: "hook",
      title: "Хук",
      text: "На 0:01 — покажи результат",
      evidence_sec: 1,
      impact: 20,
      source: "по оценке ИИ",
    },
  ],
  observations: [{ key: "topic", title: "Тема", value: "Mazda", label: "по оценке ИИ" }],
  measured: [{ key: "lufs", title: "Громкость", value: "−24,6 LUFS", label: "измерено" }],
  model_versions: {},
  usage: null,
};

const versions: Version[] = [VIDEO_1, VIDEO_2].map((videoId, index) => ({
  video_id: videoId,
  version_number: index + 1,
  created_at: NOW,
  status: "reviewed",
  duration_sec: 54,
  report_id: REPORT_ID,
  score: 50 + index * 10,
  gemini_model: "gemini-3.6-flash",
  source_available: true,
}));

function render(node: ReactNode, seed: (client: QueryClient) => void = () => undefined): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  seed(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

function reportResponse(body: ReviewReport): ReportResponse {
  return {
    id: REPORT_ID,
    project_id: PROJECT_ID,
    video_id: VIDEO_2,
    version_number: 2,
    created_at: NOW,
    video_duration_sec: 54,
    from_cache: false,
    source_available: true,
    source_delete_after: null,
    report: body,
  };
}

/** Что видно без нажатий: всё, кроме содержимого закрытых <details>. */
function visible(html: string): string {
  return html.replace(/<details[^>]*>(.*?)<\/details>/gs, (_all, inner: string) =>
    inner.replace(/(<\/summary>).*/s, "$1"),
  );
}

describe("экраны этапа 7 загружаются и рендерятся", () => {
  it("страница проекта", async () => {
    const { ProjectView } = await import("@/components/review/project-view");
    expect(render(<ProjectView projectId={PROJECT_ID} />)).toContain("Все проекты");
  });

  it("отчёт с действиями, тренером и результатами", async () => {
    const { ReportView } = await import("@/components/review/report-view");
    const data = reportResponse(report);
    const html = render(
      <ReportView projectId={PROJECT_ID} reportId={REPORT_ID} versions={versions} />,
      (client) => client.setQueryData([REPORT_QUERY_KEY, PROJECT_ID, REPORT_ID], data),
    );
    expect(html).toContain("Итоговая оценка");
    expect(html).toContain(report.disclaimer);
    expect(html).toContain("Поделиться отчётом");
    expect(html).toContain("Сравнить версии");
    expect(html).toContain("Записать результат публикации");
    // Без дубля «Не откалибровано: Не откалибровано».
    expect(html).not.toContain("Не откалибровано: Не откалибровано");
  });

  it("отчёт: подписи на виду, не больше трёх советов, порядок, без повторов", async () => {
    const { ReportView } = await import("@/components/review/report-view");
    const item = report.advice[0];
    if (!item) throw new Error("нет совета");
    const body: ReviewReport = {
      ...report,
      verdict_note: "Вердикт не выше среднего",
      advice: [
        {
          ...item,
          id: "measured-loudness",
          criterion: "sound",
          title: "Громкость",
          text: "Тихо",
          evidence_sec: null,
          source: "измерено",
        },
        {
          ...item,
          id: "ai-pace",
          criterion: "pace",
          title: "Темп",
          text: "На 0:07 — ускорь",
          evidence_sec: 7,
        },
        {
          ...item,
          id: "ai-cta",
          criterion: "cta",
          title: "Призыв",
          text: "На 0:53 — добавь",
          evidence_sec: 53,
        },
        item,
      ],
    };
    const html = render(
      <ReportView projectId={PROJECT_ID} reportId={REPORT_ID} versions={versions} />,
      (client) =>
        client.setQueryData([REPORT_QUERY_KEY, PROJECT_ID, REPORT_ID], reportResponse(body)),
    );
    const open = visible(html);
    expect(open).toContain(body.disclaimer);
    expect(open).toContain("Не откалибровано: веса экспертные");
    // Главная слабость — только значком у своего совета, текст ИИ «Хук: 25 из 100. …» не дублируется.
    expect(open).not.toContain("Главная слабость: Хук");
    expect(open).toContain("ограничено слабым критерием");
    // Главная слабость первой, громкость — под «Ещё замечания».
    const ids = [...html.matchAll(/id="advice-([a-z-]+)"/g)].map((match) => match[1]);
    expect(ids).toEqual(["ai-hook", "ai-pace", "ai-cta", "measured-loudness"]);
    expect(open.match(/id="advice-/g)).toHaveLength(3);
    expect(open).toContain("Ещё замечания: 1");
    // Обоснования, расчёт балла и примечание к вердикту — по нажатию.
    expect(open).not.toContain("Первые секунды без действия");
    expect(open).not.toContain("Вердикт не выше среднего");
    expect(html).toContain("Вердикт не выше среднего");
    expect(html).toContain("Расчёт балла");
    // Секунда — кнопка внутри текста: отдельной «Перейти к 0:53» рядом с советом нет.
    expect(html).not.toContain(">Перейти к");
    expect(html).not.toContain("Хук: 25 из 100.");
    // Результат публикации свёрнут.
    expect(open).toContain("Записать результат публикации");
    expect(open).not.toContain("Просмотры за 48 часов");
  });

  it("отчёт без видео: секунды остаются текстом, а не мёртвыми кнопками", async () => {
    const { ReportView } = await import("@/components/review/report-view");
    const html = render(
      <ReportView projectId={PROJECT_ID} reportId={REPORT_ID} versions={versions} />,
      (client) =>
        client.setQueryData([REPORT_QUERY_KEY, PROJECT_ID, REPORT_ID], {
          ...reportResponse(report),
          source_available: false,
        }),
    );
    expect(html).not.toContain('aria-label="Перейти к');
    // Секунда, которой нет в тексте, — в скобках, а не висящим «0:01».
    expect(html).toContain("Первые секунды без действия (<span");
  });

  it("сравнение версий", async () => {
    const { CompareView } = await import("@/components/review/compare-view");
    const delta = { key: "total", title: "Итог", before: 50, after: 52, delta: 2, threshold: 6 };
    const data: Compare = {
      project_id: PROJECT_ID,
      before_video_id: VIDEO_1,
      after_video_id: VIDEO_2,
      before_version: 1,
      after_version: 2,
      total: { ...delta, change: "same" },
      subscores: [],
      criteria: [{ ...delta, key: "hook", title: "Хук", delta: 30, after: 80, change: "up" }],
      advice_gone: [
        {
          id: "ai-hook",
          title: "Хук",
          text: "…",
          before_sec: 1,
          after_sec: null,
          source: "по оценке ИИ",
        },
      ],
      advice_remaining: [],
      advice_new: [],
      approximate: true,
      approximate_reasons: ["Приблизительное сравнение: версии проверяли разные модели"],
      models: ["gemini-3.8-flash", "gemini-3.6-flash"],
      noise_note: "Разница меньше 6 баллов показана как «без изменений»",
      disclaimer: report.disclaimer,
    };
    const html = render(
      <CompareView projectId={PROJECT_ID} versions={versions} onAskCoach={() => undefined} />,
      (client) => client.setQueryData(["compare", PROJECT_ID, VIDEO_1, VIDEO_2], data),
    );
    expect(html).toContain("Ушли замечания");
    expect(html).toContain("без заметных изменений");
    expect(html).toContain("Приблизительное сравнение");
  });

  it("форма результатов", async () => {
    const { ResultsPanel, RESULTS_QUERY_KEY } = await import("@/components/review/results-panel");
    const data: ResultList = {
      items: [
        {
          id: "r1",
          video_id: VIDEO_2,
          version_number: 2,
          platform: "tiktok",
          views_48h: 1200,
          views_7d: null,
          published_at: null,
          report_id: REPORT_ID,
          score: 60,
          updated_at: NOW,
        },
      ],
    };
    const html = render(<ResultsPanel projectId={PROJECT_ID} videoId={VIDEO_2} />, (client) =>
      client.setQueryData([RESULTS_QUERY_KEY, PROJECT_ID], data),
    );
    expect(html).toContain("Записать результат публикации");
    expect(html).toContain("TikTok");
  });

  it("личная точность", async () => {
    const { AccuracyCard } = await import("@/components/projects/accuracy-card");
    const data: Accuracy = {
      videos: 3,
      matches: null,
      enough_data: false,
      min_videos: 10,
      by_platform: [{ platform: "tiktok", videos: 3, matches: null }],
      summary: "Данных пока мало",
      baseline_note: "наугад — примерно в половине случаев",
      method_note: "Только твои видео",
    };
    const html = render(<AccuracyCard />, (client) => client.setQueryData(["accuracy"], data));
    expect(html).toContain("Личная точность оценки");
    expect(html).toContain("Данных пока мало");
  });

  it("версии и окно ссылки", async () => {
    const { VersionPicker, VersionUploadButton } = await import("@/components/review/versions-bar");
    const { ShareDialog } = await import("@/components/review/share-dialog");
    const shares: ShareList = { items: [] };
    expect(
      render(
        <VersionPicker versions={versions} selectedVideoId={VIDEO_1} onSelect={() => undefined} />,
      ),
    ).toContain("Ты смотришь версию 1");
    expect(
      render(
        <VersionUploadButton
          upload={{ phase: { kind: "idle" }, busy: false, onFile: () => Promise.resolve() }}
        />,
      ),
    ).toContain("Загрузить исправленную версию");
    expect(
      render(
        <ShareDialog projectId={PROJECT_ID} videoId={VIDEO_2} onClose={() => undefined} />,
        (client) => client.setQueryData(["shares", PROJECT_ID], shares),
      ),
    ).toContain("Ссылка на отчёт");
  });

  it("карточки проектов: обложка, балл, подложка без обложки, меню «…»", async () => {
    const { ProjectCard } = await import("@/components/projects/project-card");
    const base = {
      mode: "review" as const,
      source_type: "upload" as const,
      source_url: null,
      status: "ready",
      duration: 54,
      created_at: NOW,
    };
    const withCover = render(
      <ProjectCard
        project={{
          ...base,
          id: PROJECT_ID,
          title: "Mazda",
          score: 81,
          verdict: "medium",
          checked_at: NOW,
          cover_url: "https://storage.test/covers/a.jpg?token=x",
        }}
      />,
    );
    expect(withCover).toContain('src="https://storage.test/covers/a.jpg?token=x"');
    expect(withCover).toContain("Оценка 81 из 100");
    expect(withCover).toContain("Открыть отчёт");
    expect(withCover).toContain("Действия с проектом «Mazda»");
    // Удаление — только через меню, кнопки «Удалить» на карточке нет.
    expect(withCover).not.toContain(">Удалить<");

    const plain = render(
      <ProjectCard
        project={{ ...base, id: VIDEO_1, title: "Новый", status: "uploaded", cover_url: null }}
      />,
    );
    expect(plain).not.toContain("<img");
    expect(plain).toContain("Ждёт проверки");
    expect(plain).toContain("Открыть проект");
  });

  it("«Бренд» — форма профиля канала с сохранёнными значениями", async () => {
    const { UserProvider } = await import("@/components/shell/user-context");
    const { BrandForm, BRAND_QUERY_KEY } = await import("@/components/brand/brand-form");
    const html = render(
      <UserProvider userId={PROJECT_ID}>
        <BrandForm />
      </UserProvider>,
      (client) =>
        client.setQueryData([BRAND_QUERY_KEY, PROJECT_ID], {
          niche: "education",
          niche_details: "физика",
          audience: "Школьники 14-17",
          tone: "calm_expert",
          tone_details: "",
          goal: "followers",
          platforms: ["tiktok"],
          filled: true,
        }),
    );
    expect(html).toContain("Целевая аудитория");
    expect(html).toContain("Школьники 14-17");
    expect(html).toContain('aria-checked="true"');
    expect(html).not.toContain("Скоро");
  });

  it("«Календарь» — кнопка «Запланировать» и балл ролика в неделе", async () => {
    const { UserProvider } = await import("@/components/shell/user-context");
    const { CalendarView } = await import("@/components/calendar/calendar-view");
    const html = render(
      <UserProvider userId={PROJECT_ID}>
        <CalendarView />
      </UserProvider>,
      (client) => {
        const { isoDate, startOfWeek } = calendarLib;
        const today = isoDate(new Date());
        client.setQueryData(
          ["calendar", PROJECT_ID, "week", today],
          [
            {
              id: VIDEO_1,
              project_id: PROJECT_ID,
              title: "",
              note: "",
              platform: "tiktok",
              planned_date: isoDate(startOfWeek(new Date())),
              planned_time: null,
              status: "planned",
              project: {
                id: PROJECT_ID,
                title: "Mazda",
                score: 82,
                verdict: "high",
                cover_url: null,
              },
            },
          ],
        );
      },
    );
    expect(html).toContain("Запланировать");
    expect(html).toContain("На этой неделе: 1 · лучший 82/100");
  });

  it("публичная страница отчёта", async () => {
    const { PublicReport } = await import("@/components/public/public-report");
    const data: PublicReportData = {
      title: "Обзор",
      version_number: 1,
      checked_at: NOW,
      expires_at: NOW,
      video_duration_sec: 54,
      markers_available: true,
      report,
    };
    const html = render(<PublicReport token="abc" />, (client) =>
      client.setQueryData(["public-report", "abc"], data),
    );
    expect(html).toContain("Обзор");
    expect(html).toContain("Скачать маркеры (CSV)");
    expect(visible(html)).toContain(report.disclaimer);
    expect(visible(html)).toContain("Не откалибровано: веса экспертные");
  });
});

describe("счётчик проверок в сайдбаре", () => {
  const USER = "55555555-5555-4555-8555-555555555555";
  const base = {
    id: USER,
    email: "a@example.com",
    plan: "free",
    onboarding_completed: true,
    terms_accepted: true,
    usage: { period: "2026-11-01", minutes_used: 1, minutes_limit: 60 },
    upload_limits: {
      review_max_file_mb: 50,
      clipping_max_file_mb: 50,
      allowed_content_types: ["video/mp4"],
    },
    limits_disabled: false,
  };
  const checks = {
    free_total: 3,
    free_left: 2,
    paid_active: false,
    paid_left: 0,
    paid_limit: 0,
    paid_ends_at: null,
    available: 2,
    free_max_video_sec: 90,
    paid_max_video_sec: 180,
  };

  it("бесплатно: проверки вместо минут", async () => {
    const { UsageMeter } = await import("@/components/shell/usage-meter");
    const html = render(<UsageMeter userId={USER} collapsed={false} />, (client) =>
      client.setQueryData(["me", USER], { ...base, checks }),
    );
    expect(html).toContain("Бесплатные проверки");
    expect(html).toContain("2 из 3");
    expect(html).toContain("Ролики до 90 с");
    expect(html).not.toContain("мин");
  });

  it("оплачено: срок доступа и остаток периода", async () => {
    const { UsageMeter } = await import("@/components/shell/usage-meter");
    const paid = {
      ...checks,
      free_left: 0,
      paid_active: true,
      paid_left: 29,
      paid_limit: 30,
      paid_ends_at: "2026-12-29T10:00:00Z",
    };
    const html = render(<UsageMeter userId={USER} collapsed={false} />, (client) =>
      client.setQueryData(["me", USER], { ...base, plan: "pro", checks: paid }),
    );
    expect(html).toContain("Доступ до");
    expect(html).toContain("29 / 30");
    expect(html).toContain("Ролики до 180 с");
  });

  it("проверки закончились", async () => {
    const { UsageMeter } = await import("@/components/shell/usage-meter");
    const html = render(<UsageMeter userId={USER} collapsed={false} />, (client) =>
      client.setQueryData(["me", USER], {
        ...base,
        checks: { ...checks, free_left: 0, available: 0 },
      }),
    );
    expect(html).toContain("Проверки закончились");
    expect(html).toContain("/billing");
  });
});

describe("платная стена и подсказки о тарифе", () => {
  it("подсказка «оценка выросла» с числом и кнопкой «Оплатить»", async () => {
    const { UpsellBanner } = await import("@/components/billing/upsell-banner");
    const html = render(<UpsellBanner />, (client) =>
      client.setQueryData(["upsell"], {
        id: "66666666-6666-4666-8666-666666666666",
        kind: "score_improved",
        delta: 7.4,
      }),
    );
    expect(html).toContain("Оценка выросла на 7");
    expect(html).toContain("/billing");
  });

  it("без подсказки блока нет", async () => {
    const { UpsellBanner } = await import("@/components/billing/upsell-banner");
    expect(render(<UpsellBanner />, (client) => client.setQueryData(["upsell"], null))).toBe("");
  });

  it("публичная страница без доступа автора — без маркеров", async () => {
    const { PublicReport } = await import("@/components/public/public-report");
    const html = render(<PublicReport token="abc" />, (client) =>
      client.setQueryData(["public-report", "abc"], {
        title: "Обзор",
        version_number: 1,
        checked_at: NOW,
        expires_at: NOW,
        video_duration_sec: 54,
        markers_available: false,
        report,
      }),
    );
    expect(html).not.toContain("Скачать маркеры (CSV)");
  });
});
