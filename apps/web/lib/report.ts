import type { AdviceItem, ReviewReport } from "@/lib/api-types";
import { currentLocale, type Locale } from "@/lib/i18n";
import { formatTimecode } from "@/lib/review-query";

/** Советов на виду в отчёте; остальные — под «Ещё замечания». */
export const VISIBLE_ADVICE = 3;

const MEASURED = "измерено";

/**
 * Порядок советов как у тренера (report_priorities на бэкенде): совет по главной слабости
 * первым, измеренная громкость последней, остальные — в порядке отчёта (по влиянию на балл).
 */
export function orderedAdvice(
  report: Pick<ReviewReport, "advice" | "main_weakness">,
): AdviceItem[] {
  const rank = (item: AdviceItem) =>
    item.source === MEASURED ? 2 : isMainWeakness(item, report.main_weakness) ? 0 : 1;
  return [...report.advice].sort((a, b) => rank(a) - rank(b));
}

export function isMainWeakness(
  item: AdviceItem,
  weakness: ReviewReport["main_weakness"] | undefined,
): boolean {
  return Boolean(weakness && item.source !== MEASURED && item.criterion === weakness.criterion);
}

export interface TimedTextParts {
  before: string;
  time: string;
  after: string;
}

/**
 * Секунда совета внутри его текста («На 0:53 — …»): она становится кнопкой, второй кнопки
 * рядом не нужно. null — в тексте этой секунды нет.
 */
export function splitTimecode(
  text: string,
  seconds: number | null | undefined,
): TimedTextParts | null {
  if (seconds === null || seconds === undefined) return null;
  const time = formatTimecode(seconds);
  const match = new RegExp(`(?<![\\d:])${time}(?![\\d:])`).exec(text);
  if (!match) return null;
  return {
    before: text.slice(0, match.index),
    time,
    after: text.slice(match.index + time.length),
  };
}

/**
 * Значение измерения или наблюдения из отчёта для показа: десятичная запятая, настоящий минус,
 * без служебных номеров кадров («внизу (кадры 1, 2)» → «внизу»; номера остаются в данных).
 * Отчёты неизменяемы, поэтому и старые показываются так же.
 */
export function formatReportValue(value: string, locale: Locale = currentLocale()): string {
  const shown = value
    .replace(/\s*\((?:кадры?|кадрлар|frames?)\s[^)]*\)/g, "")
    .replace(/(^|[^\p{L}\d])-(?=\d)/gu, "$1−");
  // Десятичная запятая — по-русски и по-кыргызски, точка — по-английски.
  return locale === "en" ? shown : shown.replace(/(\d)\.(\d)/g, "$1,$2");
}

export type SourceKind = "measured" | "estimate" | "ai" | "mixed";

const SOURCE_KINDS: Record<string, SourceKind> = {
  измерено: "measured",
  оценка: "estimate",
  "по оценке ИИ": "ai",
  "измерено + по оценке ИИ": "mixed",
};

/** Вид источника оценки; незнакомую подпись бэкенда показываем словами (null). */
export function sourceKind(source: string): SourceKind | null {
  return SOURCE_KINDS[source] ?? null;
}
