import { getMessages } from "@/lib/i18n";
import { numberFormat } from "@/lib/format";
import { queryOptions } from "@tanstack/react-query";

import type { ApiResult } from "@/lib/api-client";
import type {
  AdviceItem,
  JobStep,
  MainWeakness,
  Playback,
  ProjectStatus,
  ReportResponse,
} from "@/lib/api-types";

export const PROJECT_STATUS_QUERY_KEY = "project-status";
export const REPORT_QUERY_KEY = "report";
export const PLAYBACK_QUERY_KEY = "playback";

/**
 * Экран обработки опрашивает статус, пока задача в очереди или в работе: раз в 4 секунды, а в
 * фоновой вкладке раз в 15 (две открытые вкладки иначе опрашивают вдвое чаще).
 */
export const STATUS_POLL_INTERVAL_MS = 4_000;
export const STATUS_POLL_HIDDEN_MS = 15_000;

/** Шаги в порядке выполнения: по ним строится список на экране обработки. */
export const JOB_STEPS: readonly JobStep[] = [
  "download",
  "probe",
  "analyze",
  "transcribe",
  "ai_review",
  "report",
];

type Fetcher<T> = (token: string, projectId: string, videoId?: string) => Promise<ApiResult<T>>;

export interface ReviewQueryDeps {
  getAccessToken: () => Promise<string | null>;
  fetchStatus: Fetcher<ProjectStatus>;
  fetchReport: Fetcher<ReportResponse>;
  fetchPlayback: Fetcher<Playback>;
}

export function isJobActive(status: ProjectStatus | undefined): boolean {
  const job = status?.job;
  return job?.status === "queued" || job?.status === "running";
}

/** Интервал опроса для TanStack Query: false — опрос остановлен. */
export function statusPollInterval(
  status: ProjectStatus | undefined,
  hidden = typeof document !== "undefined" && document.visibilityState === "hidden",
): number | false {
  if (!isJobActive(status)) return false;
  return hidden ? STATUS_POLL_HIDDEN_MS : STATUS_POLL_INTERVAL_MS;
}

async function load<T>(
  deps: ReviewQueryDeps,
  fetcher: Fetcher<T>,
  projectId: string,
  videoId?: string,
): Promise<T> {
  const token = await deps.getAccessToken();
  if (!token) {
    throw new Error(getMessages().home.errors.sessionExpired);
  }
  // Без версии — прежний вызов (последняя версия), версия передаётся, только если выбрана.
  const result =
    videoId === undefined
      ? await fetcher(token, projectId)
      : await fetcher(token, projectId, videoId);
  if (!result.ok) {
    throw new ApiQueryError(result.message, result.status);
  }
  return result.data;
}

/** Ошибка запроса с кодом HTTP: 404 и 410 экран показывает по-своему. */
export class ApiQueryError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
    this.name = "ApiQueryError";
  }
}

export function projectStatusQueryOptions(projectId: string, deps: ReviewQueryDeps) {
  return queryOptions({
    queryKey: [PROJECT_STATUS_QUERY_KEY, projectId] as const,
    queryFn: () => load(deps, deps.fetchStatus, projectId),
    refetchInterval: (query) => statusPollInterval(query.state.data),
    // Опрос не останавливается, если вкладка в фоне: так отчёт готов к возвращению.
    refetchIntervalInBackground: true,
    retry: (count, error) => !(error instanceof ApiQueryError && error.status === 404) && count < 3,
  });
}

export function reportQueryOptions(
  projectId: string,
  reportId: string,
  deps: ReviewQueryDeps,
  videoId?: string,
) {
  return queryOptions({
    // reportId в ключе: новый отчёт после повторной проверки загрузится заново.
    queryKey: [REPORT_QUERY_KEY, projectId, reportId] as const,
    queryFn: () => load(deps, deps.fetchReport, projectId, videoId),
    staleTime: Infinity,
    retry: 2,
  });
}

export function playbackQueryOptions(projectId: string, deps: ReviewQueryDeps, videoId?: string) {
  return queryOptions({
    queryKey: [PLAYBACK_QUERY_KEY, projectId, videoId ?? "latest"] as const,
    queryFn: () => load(deps, deps.fetchPlayback, projectId, videoId),
    // Ссылка живёт час (config/processing.yaml); обновляем заранее.
    staleTime: 50 * 60_000,
    refetchInterval: 50 * 60_000,
    // Ссылка на видео не зависит от языка: при смене языка плеер не перезапускается.
    meta: { keepOnLocaleChange: true },
    retry: (count, error) => !(error instanceof ApiQueryError && error.status === 410) && count < 2,
  });
}

/** 75.4 → «1:15». */
export function formatTimecode(seconds: number): string {
  const total = Math.max(Math.round(seconds), 0);
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export interface TimelineMarker {
  id: string;
  seconds: number;
  /** Положение на шкале, 0-100 %. */
  percent: number;
  label: string;
  kind: "weakness" | "advice";
}

/**
 * Отметки на шкале ролика: главная слабость и советы с секундой, по времени. Совет по главной
 * слабости — одна отметка (вида «weakness»), а не две друг на друге.
 */
export function timelineMarkers(
  advice: readonly AdviceItem[],
  weakness: MainWeakness | null | undefined,
  durationSec: number | null | undefined,
): TimelineMarker[] {
  if (!durationSec || durationSec <= 0) {
    return [];
  }
  const toPercent = (seconds: number) => Math.min(Math.max((seconds / durationSec) * 100, 0), 100);
  const markers: TimelineMarker[] = [];
  const isWeakness = (item: AdviceItem) =>
    weakness?.criterion === item.criterion && item.evidence_sec === weakness.evidence_sec;
  if (
    weakness &&
    weakness.evidence_sec !== null &&
    weakness.evidence_sec !== undefined &&
    !advice.some(isWeakness)
  ) {
    markers.push({
      id: `weakness-${weakness.criterion}`,
      seconds: weakness.evidence_sec,
      percent: toPercent(weakness.evidence_sec),
      label: weakness.criterion_title,
      kind: "weakness",
    });
  }
  for (const item of advice) {
    if (item.evidence_sec === null || item.evidence_sec === undefined) {
      continue;
    }
    markers.push({
      id: item.id,
      seconds: item.evidence_sec,
      percent: toPercent(item.evidence_sec),
      label: item.title,
      kind: isWeakness(item) ? "weakness" : "advice",
    });
  }
  return markers.sort((a, b) => a.seconds - b.seconds);
}

const minutesFormatter = numberFormat({ maximumFractionDigits: 2 });

/** 0.9 → «0,9», 59.1 → «59,1». */
export function formatMinutes(value: number): string {
  return minutesFormatter.format(Math.max(value, 0));
}

const signedNumber = numberFormat({ signDisplay: "exceptZero" });

/** Разница баллов со знаком: «+5», «−3», «0». */
export function formatDelta(delta: number): string {
  return signedNumber.format(delta).replace("-", "−");
}

const viewsFormatter = numberFormat();

export function formatViews(value: number | null | undefined): string | null {
  return value === null || value === undefined ? null : viewsFormatter.format(value);
}
