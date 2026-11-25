import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import type { AdviceItem, Job, MainWeakness, ProjectStatus } from "@/lib/api-types";
import {
  ApiQueryError,
  formatDelta,
  formatMinutes,
  formatTimecode,
  formatViews,
  projectStatusQueryOptions,
  reportQueryOptions,
  STATUS_POLL_INTERVAL_MS,
  statusPollInterval,
  timelineMarkers,
  type ReviewQueryDeps,
} from "@/lib/review-query";

const PROJECT_ID = "22222222-2222-4222-8222-222222222222";

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: "33333333-3333-4333-8333-333333333333",
    status: "running",
    step: "transcribe",
    progress: 35,
    error: null,
    retryable: false,
    attempt: 1,
    created_at: "2026-11-19T10:00:00Z",
    finished_at: null,
    ...overrides,
  };
}

function status(jobValue: Job | null): ProjectStatus {
  return {
    project_id: PROJECT_ID,
    project_status: "processing",
    job: jobValue,
    report_id: null,
    can_start: false,
    source_available: true,
    source_delete_after: null,
    recheck: null,
    first_check_free: false,
    version_number: 1,
  };
}

function deps(fetchStatus: ReviewQueryDeps["fetchStatus"]): ReviewQueryDeps {
  return {
    getAccessToken: () => Promise.resolve("token"),
    fetchStatus,
    fetchReport: vi.fn(),
    fetchPlayback: vi.fn(),
  };
}

describe("опрос статуса проверки", () => {
  it("опрашивает раз в 4 секунды (в фоне реже), пока задача в очереди или в работе", () => {
    expect(STATUS_POLL_INTERVAL_MS).toBe(4000);
    expect(statusPollInterval(status(job()), true)).toBe(15000);
    expect(statusPollInterval(status(job({ status: "queued", step: "queued" })), false)).toBe(4000);
    expect(statusPollInterval(status(job()), false)).toBe(4000);
  });

  it("останавливает опрос, когда задача завершена или её нет", () => {
    expect(statusPollInterval(status(job({ status: "succeeded", step: "done" })))).toBe(false);
    expect(statusPollInterval(status(job({ status: "failed" })))).toBe(false);
    expect(statusPollInterval(status(null))).toBe(false);
    expect(statusPollInterval(undefined)).toBe(false);
  });

  it("передаёт код ошибки, чтобы экран отличил «проект не найден»", async () => {
    const fetchStatus = vi
      .fn<ReviewQueryDeps["fetchStatus"]>()
      .mockResolvedValue({ ok: false, status: 404, message: "Проект не найден" });
    const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } });

    await expect(
      client.fetchQuery(projectStatusQueryOptions(PROJECT_ID, deps(fetchStatus))),
    ).rejects.toMatchObject({ status: 404 });
    expect(fetchStatus).toHaveBeenCalledWith("token", PROJECT_ID);
    expect(new ApiQueryError("x", 410).status).toBe(410);
  });

  it("передаёт выбранную версию в запрос отчёта", async () => {
    const fetchReport = vi
      .fn<ReviewQueryDeps["fetchReport"]>()
      .mockResolvedValue({ ok: false, status: 404, message: "Отчёта пока нет" });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const deps: ReviewQueryDeps = {
      getAccessToken: () => Promise.resolve("token"),
      fetchStatus: vi.fn(),
      fetchReport,
      fetchPlayback: vi.fn(),
    };

    await expect(
      client.fetchQuery(reportQueryOptions(PROJECT_ID, "report-1", deps, "video-2")),
    ).rejects.toMatchObject({ status: 404 });
    expect(fetchReport).toHaveBeenCalledWith("token", PROJECT_ID, "video-2");
  });
});

describe("таймкоды и отметки на шкале", () => {
  it("форматирует секунды как м:сс", () => {
    expect(formatTimecode(0)).toBe("0:00");
    expect(formatTimecode(9.6)).toBe("0:10");
    expect(formatTimecode(75.4)).toBe("1:15");
    expect(formatTimecode(-3)).toBe("0:00");
  });

  it("ставит главную слабость и советы с секундой по времени", () => {
    const advice: AdviceItem[] = [
      {
        id: "ai-cta",
        criterion: "cta",
        title: "Призыв",
        text: "В конце ролика (около 0:51) — Добавь призыв",
        evidence_sec: 51,
        impact: 10,
        source: "по оценке ИИ",
      },
      {
        id: "measured-loudness",
        criterion: "sound",
        title: "Громкость",
        text: "Общая громкость ниже типичной",
        evidence_sec: null,
        impact: 0,
        source: "измерено",
      },
    ];
    const weakness: MainWeakness = {
      title: "Главная слабость",
      criterion: "hook",
      criterion_title: "Хук",
      score: 20,
      text: "Хук: 20 из 100.",
      evidence_sec: 1,
    };

    const markers = timelineMarkers(advice, weakness, 54);

    expect(markers.map((marker) => marker.id)).toEqual(["weakness-hook", "ai-cta"]);
    expect(markers[1]?.percent).toBeCloseTo((51 / 54) * 100);
    expect(timelineMarkers(advice, weakness, null)).toEqual([]);
  });
});

describe("минуты в окне подтверждения", () => {
  it("пишет дробные минуты по-русски", () => {
    expect(formatMinutes(0.9)).toBe("0,9");
    expect(formatMinutes(59.1)).toBe("59,1");
    expect(formatMinutes(60)).toBe("60");
    expect(formatMinutes(-1)).toBe("0");
  });
});

describe("сравнение и результаты", () => {
  it("пишет разницу со знаком и типографским минусом", () => {
    expect(formatDelta(5)).toBe("+5");
    expect(formatDelta(-3)).toBe("−3");
    expect(formatDelta(0)).toBe("0");
  });

  it("форматирует просмотры с пробелами, пустое — null", () => {
    expect(formatViews(1200)?.replace(/\s/g, " ")).toBe("1 200");
    expect(formatViews(null)).toBeNull();
  });
});
